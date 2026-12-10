"""Trusted checkout, verification and lifecycle services for workspace subscriptions."""
import re
import uuid
from urllib.parse import urlparse

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import ValidationError

from audit.models import AuditEvent
from audit.services import record_event
from .models import Institution, InstitutionSubscription as Subscription, PaymentTransaction as Payment
from . import paystack


def bypass_available():
    # Both environment and runtime must explicitly be non-production. DEBUG alone is insufficient.
    return (settings.MADAAR_ALLOW_TEST_SUBSCRIPTION_BYPASS is True and settings.DEBUG is True
            and settings.MADAAR_ENVIRONMENT in {'local', 'test'} and settings.MADAAR_PAYSTACK_MODE == 'test'
            and settings.SETTINGS_MODULE in {'config.settings.development', 'institutions.test_settings'})


def commercial_config(plan):
    if not isinstance(plan, str) or plan not in Institution.Plan.values:
        raise ValidationError({'plan': 'Choose a valid workspace plan.'})
    prices = settings.MADAAR_WORKSPACE_PRICES
    mode_prices = prices.get(settings.MADAAR_PAYSTACK_MODE, {}) if isinstance(prices, dict) else {}
    config = mode_prices.get(plan, {}) if isinstance(mode_prices, dict) else {}
    if not isinstance(config, dict) or config.get('self_service') is not True:
        raise paystack.PaymentUnavailable('Checkout for this plan is not configured. Contact Madaar for availability.')
    amount, currency, interval, code = (config.get(k) for k in ['amount', 'currency', 'interval', 'plan_code'])
    if (type(amount) is not int or amount <= 0 or not isinstance(currency, str) or not re.fullmatch('[A-Z]{3}', currency)
            or interval not in {'hourly', 'daily', 'weekly', 'monthly', 'quarterly', 'biannually', 'annually'}
            or not isinstance(code, str) or not re.fullmatch(r'PLN_[A-Za-z0-9]+', code)):
        raise paystack.PaymentUnavailable('Checkout configuration is unavailable. Contact Madaar.')
    if any(other != plan and isinstance(value, dict) and value.get('plan_code') == code for other, value in mode_prices.items()):
        raise paystack.PaymentUnavailable('Checkout configuration is unavailable. Contact Madaar.')
    return {k: config[k] for k in ['amount', 'currency', 'interval', 'plan_code']}


def audit(institution, action, actor=None, **metadata):
    record_event(institution=institution, actor=actor, event_type=AuditEvent.Type.INSTITUTION_PROFILE_UPDATED,
                 resource=institution, metadata={'action': action, **metadata})


def snapshot(institution):
    sub = Subscription.objects.filter(institution=institution).first()
    plan = sub.selected_plan if sub else institution.requested_plan
    config, available = None, False
    try:
        config = commercial_config(plan)
        paystack.secret_key()
        return_url()
        available = True
    except (ValidationError, paystack.PaymentUnavailable):
        pass
    latest = sub.payments.order_by('-created_at').first() if sub else None
    return {'institution': {'id': institution.pk, 'name': institution.name}, 'selected_plan': plan,
            'active_plan': sub.active_plan if sub else institution.plan,
            'status': ('expired' if sub.status == 'active' and not subscription_allows_access(sub) else sub.status) if sub else 'pending_checkout', 'provider': sub.provider if sub else 'paystack',
            'simulated': sub.simulated if sub else False,
            'billing': {k: config[k] for k in ['amount', 'currency', 'interval']} if config else None,
            'current_period_start': sub.current_period_start if sub else None,
            'current_period_end': sub.current_period_end if sub else None,
            'checkout_available': available and (not sub or not sub.active_plan),
            'test_bypass_available': bypass_available() and (not sub or not sub.active_plan),
            'payment_status': latest.status if latest else None,
            'reference': latest.provider_reference if latest and latest.status == 'pending' else None}


def return_url():
    value = settings.MADAAR_PAYMENT_RETURN_URL
    parsed = urlparse(value)
    if (parsed.scheme not in {'http', 'https'} or not parsed.netloc or parsed.username or parsed.password
            or parsed.query or parsed.fragment
            or (parsed.scheme != 'https' and not (settings.MADAAR_ENVIRONMENT in {'local', 'test'}
                and parsed.hostname in {'localhost', '127.0.0.1'}))):
        raise paystack.PaymentUnavailable()
    return value


@transaction.atomic
def select_plan(institution, plan, actor):
    if not isinstance(plan, str) or plan not in Institution.Plan.values:
        raise ValidationError({'plan': 'Choose a valid workspace plan.'})
    institution = Institution.objects.select_for_update().get(pk=institution.pk)
    sub, _ = Subscription.objects.get_or_create(institution=institution)
    if sub.active_plan or institution.plan or sub.payments.exists():
        raise ValidationError('Plan changes after payment starts require assistance. Contact Madaar.')
    sub.selected_plan = plan
    sub.save()
    institution.requested_plan = plan
    institution.save(update_fields=['requested_plan', 'updated_at'])
    audit(institution, 'subscription_plan_requested', actor, plan=plan)
    return sub


def initialize(institution, actor):
    if institution.workspace_mode != Institution.WorkspaceMode.FULL_WORKSPACE:
        raise ValidationError('Managed Examination is a separate service.')
    selected_plan = institution.requested_plan
    config = commercial_config(selected_plan)
    mode = settings.MADAAR_PAYSTACK_MODE
    paystack.secret_key(mode)
    callback = return_url()
    # Confirm the provider plan's actual commercial values: Paystack overrides amount when a plan is supplied.
    remote = paystack.request('plan/' + config['plan_code'], mode=mode)
    if any(remote.get(k) != config[k] for k in ['amount', 'currency', 'interval', 'plan_code']):
        raise paystack.PaymentUnavailable('Plan configuration could not be confirmed. Contact Madaar.')
    with transaction.atomic():
        institution = Institution.objects.select_for_update().get(pk=institution.pk)
        if institution.requested_plan != selected_plan:
            raise ValidationError('Your plan selection changed. Review it before continuing.')
        sub, _ = Subscription.objects.get_or_create(institution=institution)
        if sub.active_plan or institution.plan or sub.selected_plan not in {'', institution.requested_plan}:
            raise ValidationError('Contact Madaar to manage an existing subscription or plan change.')
        # Repeated clicks resume the same pending reference; never create parallel subscriptions.
        payment = sub.payments.filter(status='pending', provider='paystack', mode=mode).first()
        if payment is None:
            ref = uuid.uuid4()
            payment = Payment.objects.create(subscription=sub, reference=ref, provider_reference=str(ref),
                plan=institution.requested_plan, mode=mode, expected_amount=config['amount'], currency=config['currency'], config=config)
        elif payment.config != config or sub.mode != mode:
            raise ValidationError('A payment is already pending. Verify it before starting another checkout.')
        sub.selected_plan, sub.config, sub.mode = payment.plan, config, mode
        sub.status = Subscription.Status.PAYMENT_PENDING
        sub.save()
    if payment.authorization_url:
        return {'authorization_url': paystack.authorization_url(payment.authorization_url), 'reference': payment.provider_reference}
    data = paystack.request('transaction/initialize', {'email': actor.email, 'amount': payment.expected_amount,
        'currency': payment.currency, 'plan': config['plan_code'], 'reference': payment.provider_reference,
        'callback_url': f'{callback}?institution={institution.pk}', 'metadata': {'institution_id': institution.pk, 'subscription_id': sub.pk,
                                               'workspace_plan': payment.plan}}, mode=mode)
    if data.get('reference') != payment.provider_reference:
        raise paystack.PaymentUnavailable()
    url = paystack.authorization_url(data.get('authorization_url'))
    Payment.objects.filter(pk=payment.pk).update(authorization_url=url)
    return {'authorization_url': url, 'reference': payment.provider_reference}


def date(value):
    if not isinstance(value, str):
        return None
    try:
        result = parse_datetime(value)
        return result if result and timezone.is_aware(result) else None
    except (ValueError, TypeError):
        return None


@transaction.atomic
def activate(payment, *, paid_at, customer='', provider_id=None, actor=None, simulated=False):
    """Only callers that established trusted payment (or guarded simulation) may call this service."""
    institution = Institution.objects.select_for_update().get(pk=payment.subscription.institution_id)
    sub = Subscription.objects.select_for_update().get(pk=payment.subscription_id)
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    if payment.status == 'success':
        return sub
    if institution.workspace_mode != Institution.WorkspaceMode.FULL_WORKSPACE:
        raise ValidationError('Managed Examination is a separate service.')
    if sub.active_plan and sub.active_plan != payment.plan:
        raise ValidationError('A different subscription plan is already active.')
    payment.status, payment.verified_amount, payment.verified_currency = 'success', payment.expected_amount, payment.currency
    payment.paid_at, payment.simulated, payment.provider_transaction_id = paid_at, simulated, provider_id
    payment.save()
    # A delayed historical payment cannot reopen a cancelled/expired subscription.
    if sub.last_paid_at and paid_at <= sub.last_paid_at:
        return sub
    if sub.status in {'cancelled', 'expired'} and sub.activated_at:
        return sub
    sub.active_plan, sub.selected_plan, sub.status = payment.plan, payment.plan, 'active'
    sub.provider, sub.simulated = payment.provider, simulated
    sub.customer_code = customer or sub.customer_code
    sub.activated_at = sub.activated_at or timezone.now()
    sub.last_paid_at, sub.config = paid_at, payment.config
    sub.current_period_start = paid_at
    sub.save()
    # Respect an operator's suspension and a disabled institution; payment is not an administrative override.
    if institution.access_state != 'suspended' and institution.is_active:
        institution.plan, institution.access_state = sub.active_plan, 'active'
        institution.save(update_fields=['plan', 'access_state', 'updated_at'])
    audit(institution, 'subscription_activated', actor, plan=payment.plan, reference=str(payment.reference), simulated=simulated)
    return sub


def verify_payment(payment, actor=None, *, _reconcile=True):
    if payment.subscription.provider != 'paystack' or payment.provider != 'paystack' or payment.mode != payment.subscription.mode:
        raise ValidationError('This subscription requires assisted reconciliation.')
    data = paystack.verify(payment.provider_reference, payment.subscription.mode)
    if data.get('reference') != payment.provider_reference or data.get('domain') != payment.subscription.mode:
        raise ValidationError('Payment verification did not match this checkout.')
    if data.get('status') != 'success':
        # Failed invoices can still carry reconciliation identifiers. Validate supplied
        # attributes before recording an unsuccessful transaction against this tenant.
        failed_customer = data.get('customer')
        failed_plan = data.get('plan_object') or data.get('plan')
        failed_code = failed_plan.get('plan_code') if isinstance(failed_plan, dict) else failed_plan
        failed_metadata = data.get('metadata')
        if (('amount' in data and (type(data['amount']) is not int or data['amount'] != payment.expected_amount))
                or ('currency' in data and data['currency'] != payment.currency)
                or (failed_code and failed_code != payment.config.get('plan_code'))
                or (isinstance(failed_customer, dict) and failed_customer.get('customer_code') and payment.subscription.customer_code
                    and failed_customer['customer_code'] != payment.subscription.customer_code)
                or (isinstance(failed_metadata, dict) and (
                    ('institution_id' in failed_metadata and str(failed_metadata['institution_id']) != str(payment.subscription.institution_id))
                    or ('subscription_id' in failed_metadata and str(failed_metadata['subscription_id']) != str(payment.subscription_id))))):
            raise ValidationError('Payment verification did not match this checkout.')
        status = {'failed': 'failed', 'abandoned': 'cancelled'}.get(data.get('status'), 'pending')
        Payment.objects.filter(pk=payment.pk).exclude(status='success').update(status=status)
        return
    metadata = data.get('metadata') or {}
    plan = data.get('plan_object') or data.get('plan') or {}
    code = plan.get('plan_code') if isinstance(plan, dict) else plan
    customer = (data.get('customer') or {}).get('customer_code')
    initial = payment.subscription.payments.filter(status='success', simulated=False).exists() is False
    if (type(data.get('amount')) is not int or data['amount'] != payment.expected_amount
            or data.get('currency') != payment.currency or code != payment.config.get('plan_code')
            or not customer or (payment.subscription.customer_code and customer != payment.subscription.customer_code)
            or (isinstance(metadata, dict) and (
                ('institution_id' in metadata and str(metadata['institution_id']) != str(payment.subscription.institution_id))
                or ('subscription_id' in metadata and str(metadata['subscription_id']) != str(payment.subscription_id))
                or ('workspace_plan' in metadata and metadata['workspace_plan'] != payment.plan)))
            or (initial and (not isinstance(metadata, dict)
                or str(metadata.get('institution_id')) != str(payment.subscription.institution_id)
                or str(metadata.get('subscription_id')) != str(payment.subscription_id)
                or metadata.get('workspace_plan') != payment.plan))):
        raise ValidationError('Payment verification did not match this checkout.')
    paid_at = date(data.get('paid_at') or data.get('paidAt'))
    from .reconciliation import identifier
    provider_id = identifier(data.get('id'))
    if not paid_at or not provider_id:
        raise ValidationError('Payment confirmation is incomplete.')
    if payment.provider_transaction_id and payment.provider_transaction_id != str(provider_id):
        raise ValidationError('Provider transaction identity did not match.')
    with transaction.atomic():
        sub = activate(payment, paid_at=paid_at, customer=customer, provider_id=str(provider_id), actor=actor)
        if sub.subscription_code:
            remote = paystack.subscription(sub.subscription_code, sub.mode)
            locked = Subscription.objects.select_for_update().get(pk=sub.pk)
            sync_subscription(locked, remote)
    if _reconcile:
        from .reconciliation import reconcile_pending
        reconcile_pending(mode=payment.mode)


def sync_subscription(sub, remote):
    from .reconciliation import validate_remote
    validate_remote(sub, sub.subscription_code, remote)
    if remote.get('status') not in {'active', 'non-renewing', 'attention', 'cancelled', 'complete'}:
        raise ValidationError('Subscription status could not be confirmed.')
    sub.current_period_end = date(remote.get('next_payment_date')) or sub.current_period_end
    state = remote.get('status')
    invoice = remote.get('most_recent_invoice')
    invoice = invoice if isinstance(invoice, dict) else {}
    if state in {'cancelled', 'complete'}:
        sub.status = 'expired' if state == 'complete' else 'cancelled'
        sub.cancelled_at = sub.cancelled_at or timezone.now()
    elif state == 'attention' or (invoice.get('status') == 'failed' and not invoice.get('paid')):
        sub.status = 'past_due'
    elif state in {'active', 'non-renewing'} and sub.active_plan and sub.payments.filter(status='success').exists():
        sub.status = 'active'
    sub.save()


@transaction.atomic
def simulate(institution, actor):
    if not bypass_available():
        from rest_framework.exceptions import PermissionDenied
        raise PermissionDenied('Test activation is unavailable.')
    institution = Institution.objects.select_for_update().get(pk=institution.pk)
    sub, _ = Subscription.objects.get_or_create(institution=institution)
    if institution.requested_plan not in Institution.Plan.values or sub.active_plan or institution.plan:
        raise ValidationError('Select a plan before test activation; existing subscriptions cannot be switched.')
    sub.selected_plan, sub.mode, sub.provider = institution.requested_plan, 'test', 'simulated'
    sub.save()
    ref = uuid.uuid4()
    payment = Payment.objects.create(subscription=sub, reference=ref, provider_reference=str(ref), provider='simulated',
        plan=sub.selected_plan, mode='test', expected_amount=0, currency='XXX', config={'simulated': True}, simulated=True)
    return activate(payment, paid_at=timezone.now(), actor=actor, simulated=True)


def subscription_allows_access(sub):
    # Central policy, no invented grace period. Existing data is never removed.
    return sub.status == 'active' and bool(sub.active_plan) and (
        sub.current_period_end is None or sub.current_period_end > timezone.now())


def receive_webhook(body, signature):
    from .reconciliation import receive_webhook as receive
    return receive(body, signature)
