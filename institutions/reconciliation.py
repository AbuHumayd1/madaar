"""Paystack identity reconciliation. Customer/plan values never select a tenant."""
import hashlib
import hmac
import json
import re

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from . import paystack
from .models import InstitutionSubscription as Subscription, PaymentTransaction as Payment, SubscriptionInvoice as Invoice, SubscriptionEvent as Event

EVENTS = {'charge.success', 'subscription.create', 'subscription.disable', 'subscription.not_renew',
          'invoice.create', 'invoice.update', 'invoice.payment_failed'}


class AwaitingAssociation(Exception):
    pass


class AssociationConflict(Exception):
    pass


def identifier(value):
    if value is None:
        return None
    if type(value) is int and value > 0:
        value = str(value)
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}', value):
        raise ValidationError('Invalid provider identifier.')
    return value


def transaction_identifiers(value):
    if isinstance(value, dict):
        return {k: v for k, v in {'reference': identifier(value.get('reference')),
                'transaction_id': identifier(value.get('id'))}.items() if v is not None}
    if type(value) is int:
        return {'transaction_id': identifier(value)}
    return {}


def event_identifiers(name, data):
    if name == 'charge.success':
        result = transaction_identifiers(data)
        if not result.get('reference'):
            raise ValidationError('A charge reference is required.')
        return result
    obj = data.get('subscription') if name.startswith('invoice.') else data
    result = {'subscription_code': identifier(obj.get('subscription_code'))} if isinstance(obj, dict) else {}
    if name.startswith('invoice.'):
        result['invoice_code'] = identifier(data.get('invoice_code'))
        result.update(transaction_identifiers(data.get('transaction')))
    return {k: v for k, v in result.items() if v is not None}


def linked_records(ids, mode):
    """Every populated durable identifier must agree; never prefer one contradictory key."""
    payments, subscriptions = {}, {}
    for key, field in [('reference', 'provider_reference'), ('transaction_id', 'provider_transaction_id')]:
        if ids.get(key):
            payment = Payment.objects.select_related('subscription').filter(provider='paystack', mode=mode, **{field: ids[key]}).first()
            if payment:
                payments[payment.pk] = payment
                subscriptions[payment.subscription_id] = payment.subscription
    if ids.get('subscription_code'):
        sub = Subscription.objects.filter(provider='paystack', mode=mode, subscription_code=ids['subscription_code']).first()
        if sub:
            subscriptions[sub.pk] = sub
    invoice = Invoice.objects.select_related('subscription', 'payment').filter(
        provider='paystack', mode=mode, invoice_code=ids['invoice_code']).first() if ids.get('invoice_code') else None
    if invoice:
        subscriptions[invoice.subscription_id] = invoice.subscription
        if invoice.payment:
            payments[invoice.payment_id] = invoice.payment
    if len(subscriptions) > 1 or len(payments) > 1:
        raise AssociationConflict()
    payment = next(iter(payments.values()), None)
    if payment and ((ids.get('reference') and payment.provider_reference != ids['reference'])
                    or (ids.get('transaction_id') and payment.provider_transaction_id
                        and payment.provider_transaction_id != ids['transaction_id'])):
        raise AssociationConflict()
    return next(iter(subscriptions.values()), None), payment, invoice


def reference_for_id(ids, mode):
    """A documented provider transaction ID can be fetched to obtain its reference."""
    if not ids.get('reference') and ids.get('transaction_id'):
        remote = paystack.transaction_by_id(ids['transaction_id'], mode)
        if identifier(remote.get('id')) != ids['transaction_id'] or remote.get('domain') != mode:
            raise ValidationError('Provider transaction identity did not match.')
        reference = identifier(remote.get('reference'))
        if not reference:
            raise AwaitingAssociation()
        ids['reference'] = reference


def validate_remote(sub, code, remote):
    plan, customer = remote.get('plan'), remote.get('customer')
    if (remote.get('subscription_code') != code or remote.get('domain', sub.mode) != sub.mode
            or not isinstance(plan, dict) or plan.get('plan_code') != sub.config.get('plan_code')
            or not isinstance(customer, dict) or not sub.customer_code or customer.get('customer_code') != sub.customer_code):
        raise ValidationError('Provider subscription attributes did not match.')
    # These optional attributes validate a resolved identity; never use them to find one.
    for key in ['amount', 'currency', 'interval']:
        if key in plan and (plan[key] != sub.config.get(key) or (key == 'amount' and type(plan[key]) is not int)):
            raise ValidationError('Provider subscription commercial values did not match.')
    if 'amount' in remote and (type(remote['amount']) is not int or remote['amount'] != sub.config.get('amount')):
        raise ValidationError('Provider subscription amount did not match.')
    if 'currency' in remote and remote['currency'] != sub.config.get('currency'):
        raise ValidationError('Provider subscription currency did not match.')


@transaction.atomic
def process_event(event_id):
    from .subscriptions import verify_payment, sync_subscription, audit
    event = Event.objects.select_for_update().get(pk=event_id)
    if event.status != 'pending':
        return event.status
    ids, mode = dict(event.identifiers), event.mode
    sub, payment, invoice = linked_records(ids, mode)
    if payment and not ids.get('reference'):
        ids['reference'] = payment.provider_reference
    else:
        reference_for_id(ids, mode)
    sub, payment, invoice = linked_records(ids, mode)
    code = ids.get('subscription_code') or (sub.subscription_code if sub else None)
    remote = None
    if code:
        remote = paystack.subscription(code, mode)
        if remote.get('subscription_code') != code or remote.get('domain', mode) != mode:
            raise ValidationError('Provider subscription identity did not match.')
    if sub is None and remote:
        # Fetch Subscription may expose most_recent_invoice.transaction (numeric ID).
        # This is a provider-issued bridge, not a customer/plan lookup. Missing shapes stay pending.
        recent = remote.get('most_recent_invoice')
        bridge = transaction_identifiers(recent.get('transaction')) if isinstance(recent, dict) else {}
        if isinstance(recent, dict) and recent.get('invoice_code') is not None:
            bridge['invoice_code'] = identifier(recent['invoice_code'])
        if bridge:
            # Check durable invoice/transaction links before making any provider request.
            # An invoice code is authoritative only when it was already bound locally.
            linked_records(bridge, mode)
            reference_for_id(bridge, mode)
            candidate, known_payment, _ = linked_records(bridge, mode)
            if candidate and known_payment:
                # Keep the event's own invoice/transaction identifiers distinct from the latest invoice.
                sub = candidate
                verify_payment(known_payment, _reconcile=False)
                known_payment.refresh_from_db()
                if known_payment.status != 'success':
                    raise AwaitingAssociation()
                if not ids.get('reference') and not ids.get('transaction_id'):
                    payment = known_payment
    if sub is None:
        raise AwaitingAssociation()
    sub = Subscription.objects.select_for_update().get(pk=sub.pk)
    if sub.provider != 'paystack' or sub.mode != mode:
        raise AssociationConflict()
    if code and sub.subscription_code not in {None, code}:
        raise AssociationConflict()
    if payment and payment.subscription_id != sub.pk:
        raise AssociationConflict()
    if ids.get('reference'):
        if payment is None:
            if not sub.active_plan:
                raise AwaitingAssociation()
            payment = Payment.objects.create(subscription=sub, provider='paystack', mode=mode,
                provider_reference=ids['reference'], plan=sub.active_plan, expected_amount=sub.config['amount'],
                currency=sub.config['currency'], config=sub.config)
        verify_payment(payment, _reconcile=False)
        payment.refresh_from_db()
        if payment.status != 'success' and not (event.event == 'invoice.payment_failed'
                and sub.subscription_code and payment.status in {'failed', 'cancelled'}):
            raise AwaitingAssociation()
        if ids.get('transaction_id') and payment.provider_transaction_id != ids['transaction_id']:
            raise AssociationConflict()
        sub.refresh_from_db()
    elif code and sub.subscription_code is None:
        # A known invoice may link a previously verified payment without an event reference.
        if not payment or payment.status != 'success':
            raise AwaitingAssociation()
        verify_payment(payment, _reconcile=False)
        sub.refresh_from_db()
    if code:
        validate_remote(sub, code, remote)
        sub.subscription_code = code
        sync_subscription(sub, remote)
    if ids.get('invoice_code'):
        invoice, _ = Invoice.objects.select_for_update().get_or_create(provider='paystack', mode=mode,
            invoice_code=ids['invoice_code'], defaults={'subscription': sub})
        if invoice.subscription_id != sub.pk or (invoice.payment_id and payment and invoice.payment_id != payment.pk):
            raise AssociationConflict()
        if payment:
            if Invoice.objects.filter(payment=payment).exclude(pk=invoice.pk).exists():
                raise AssociationConflict()
            invoice.payment = payment
            invoice.save(update_fields=['payment'])
        if event.event == 'invoice.payment_failed' and (not payment or payment.status != 'failed'):
            Payment.objects.get_or_create(provider='paystack_invoice', mode=mode,
                provider_reference=invoice.invoice_code, defaults={'subscription': sub, 'plan': sub.active_plan,
                    'expected_amount': sub.config['amount'], 'currency': sub.config['currency'],
                    'config': sub.config, 'status': 'failed'})
    event.identifiers, event.status, event.reason, event.processed_at = ids, 'processed', '', timezone.now()
    event.save(update_fields=['identifiers', 'status', 'reason', 'processed_at'])
    if event.event != 'charge.success':
        audit(sub.institution, 'subscription_lifecycle', status=sub.status, event=event.event)
    return 'processed'


def record_problem(event_id, status, reason):
    """Runs after the failed processing savepoint rolled back, preserving diagnostics without grants."""
    from .subscriptions import audit
    with transaction.atomic():
        event = Event.objects.select_for_update().get(pk=event_id)
        if event.status != 'pending':
            return event.status
        event.status, event.reason = status, reason
        event.save(update_fields=['status', 'reason'])
        if status in {'conflict', 'rejected'}:
            ids = event.identifiers
            sub_ids = set(Payment.objects.filter(provider='paystack', mode=event.mode).filter(
                Q(provider_reference=ids.get('reference', '')) | Q(provider_transaction_id=ids.get('transaction_id', ''))
            ).values_list('subscription_id', flat=True))
            sub_ids.update(Subscription.objects.filter(provider='paystack', mode=event.mode,
                subscription_code=ids.get('subscription_code', '')).values_list('pk', flat=True))
            sub_ids.update(Invoice.objects.filter(provider='paystack', mode=event.mode,
                invoice_code=ids.get('invoice_code', '')).values_list('subscription_id', flat=True))
            for sub in Subscription.objects.filter(pk__in=sub_ids).select_related('institution'):
                audit(sub.institution, 'subscription_reconciliation_' + status, event_id=event.pk, reason=reason)
    return status


def attempt_event(event_id):
    try:
        return process_event(event_id)
    except AwaitingAssociation:
        return record_problem(event_id, 'pending', 'association_unresolved')
    except (AssociationConflict, IntegrityError):
        return record_problem(event_id, 'conflict', 'conflicting_identifiers')
    except ValidationError:
        return record_problem(event_id, 'rejected', 'provider_validation_failed')
    except paystack.PaymentUnavailable:
        return record_problem(event_id, 'pending', 'provider_unavailable')


def reconcile_pending(*, mode, limit=50):
    """Bounded replay; safe on callback, webhook, or explicit operator invocation."""
    processed = 0
    for _ in range(2):
        progress = False
        ids = list(Event.objects.filter(provider='paystack', mode=mode, status='pending').order_by('pk').values_list('pk', flat=True)[:limit])
        for event_id in ids:
            if attempt_event(event_id) == 'processed':
                processed += 1
                progress = True
        if not progress:
            break
    return processed


def receive_webhook(body, signature):
    mode = settings.MADAAR_PAYSTACK_MODE
    expected = hmac.new(paystack.secret_key(mode).encode(), body, hashlib.sha512).hexdigest()
    if not isinstance(signature, str) or not hmac.compare_digest(expected, signature):
        raise PermissionDenied('Invalid webhook signature.')
    try:
        payload = json.loads(body)
        name, data = payload['event'], payload['data']
        if not isinstance(name, str) or not isinstance(data, dict):
            raise ValueError()
    except (ValueError, KeyError, TypeError):
        raise ValidationError('Invalid event.')
    if data.get('domain', mode) != mode:
        raise ValidationError('Wrong payment environment.')
    if name not in EVENTS:
        return
    ids = event_identifiers(name, data)
    event, _ = Event.objects.get_or_create(provider='paystack', mode=mode, digest=hashlib.sha256(body).hexdigest(),
        defaults={'event': name, 'identifiers': ids})
    attempt_event(event.pk)
    reconcile_pending(mode=mode)
