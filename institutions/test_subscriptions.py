"""Mocked provider contracts; fixture amounts are test data, never commercial prices."""
import hashlib
import hmac
import json
from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from audit.models import AuditEvent
from tenants.models import InstitutionMembership
from .models import Institution, InstitutionSubscription as Subscription, PaymentTransaction as Payment, SubscriptionEvent
from .entitlements import CORE, PORTAL, capability_decision, configure_access, require_access
from . import subscriptions as billing
from .paystack import PaymentUnavailable

CONFIG = {'amount': 12300, 'currency': 'NGN', 'interval': 'monthly', 'plan_code': 'PLN_fixture'}
KEY = 'sk_test_fixture_not_a_real_credential'
ROOT = '/api/v1/workspace-billing/subscription/'


@override_settings(MADAAR_PAYSTACK_MODE='test', MADAAR_PAYSTACK_TEST_SECRET_KEY=KEY,
    MADAAR_WORKSPACE_PRICES={'test': {'starter': {**CONFIG, 'self_service': True}}},
    MADAAR_ENVIRONMENT='test', MADAAR_PAYMENT_RETURN_URL='http://localhost:5173/checkout/return')
class SubscriptionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = User.objects.create_user('billing-owner@example.test', 'Distinct-test-password-938!')
        self.teacher = User.objects.create_user('billing-teacher@example.test', 'Distinct-test-password-938!')
        self.institution = Institution.objects.create(name='Subscription fixture', access_state='pending', requested_plan='starter')
        for user, role in [(self.owner, 'institution_admin'), (self.teacher, 'teacher')]:
            InstitutionMembership.objects.create(user=user, institution=self.institution, role=role)
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

    def post(self, action, data=None, **kwargs):
        return self.client.post(ROOT + action + '/', data or {}, format='json',
            HTTP_X_INSTITUTION_ID=str(self.institution.pk), **kwargs)

    def payment(self):
        sub, _ = Subscription.objects.get_or_create(institution=self.institution,
            defaults={'selected_plan': 'starter', 'status': 'payment_pending', 'config': CONFIG})
        return Payment.objects.create(subscription=sub, provider_reference='fixture-' + str(Payment.objects.count()),
            plan='starter', expected_amount=CONFIG['amount'], currency='NGN', config=CONFIG)

    def verified(self, payment, **overrides):
        return {'id': 441 + payment.pk, 'reference': payment.provider_reference, 'status': 'success', 'domain': 'test',
            'amount': CONFIG['amount'], 'currency': 'NGN', 'plan_object': {'plan_code': CONFIG['plan_code']},
            'metadata': {'institution_id': self.institution.pk, 'subscription_id': payment.subscription_id, 'workspace_plan': 'starter'},
            'customer': {'customer_code': 'CUS_fixture'}, 'paid_at': timezone.now().isoformat(), **overrides}

    def remote(self, status='active', **overrides):
        return {'subscription_code': 'SUB_fixture', 'customer': {'customer_code': 'CUS_fixture'},
                'plan': {'plan_code': CONFIG['plan_code']}, 'status': status,
                'next_payment_date': (timezone.now() + timedelta(days=1)).isoformat(), **overrides}

    def webhook(self, name, data):
        body = json.dumps({'event': name, 'data': data}).encode()
        signature = hmac.new(KEY.encode(), body, hashlib.sha512).hexdigest()
        return self.client.post('/api/v1/workspace-billing/paystack/webhook/', body,
            content_type='application/json', HTTP_X_PAYSTACK_SIGNATURE=signature)

    def activate(self):
        payment = self.payment()
        with patch('institutions.paystack.verify', return_value=self.verified(payment)):
            billing.verify_payment(payment)
        self.institution.refresh_from_db()
        # Existing lifecycle tests start with a durable, explicitly established provider binding.
        Subscription.objects.filter(pk=payment.subscription_id).update(subscription_code='SUB_fixture')
        return payment

    def test_requested_plan_alone_grants_no_access(self):
        self.assertFalse(capability_decision(self.institution, CORE)['allowed'])
        self.assertFalse(Payment.objects.exists())

    @patch('institutions.paystack.request')
    def test_initialization_uses_config_not_browser_and_is_resumable(self, provider):
        def response(path, payload=None, **kwargs):
            if path.startswith('plan/'):
                return CONFIG
            self.assertEqual(payload['amount'], CONFIG['amount'])
            self.assertEqual(payload['plan'], CONFIG['plan_code'])
            self.assertEqual(payload['metadata']['institution_id'], self.institution.pk)
            self.assertTrue(payload['callback_url'].endswith(f'?institution={self.institution.pk}'))
            return {'reference': payload['reference'], 'authorization_url': 'https://checkout.paystack.com/fixture'}
        provider.side_effect = response
        first = self.post('initialize')
        self.assertEqual(first.status_code, 200, first.data)
        second = self.post('initialize')
        self.assertEqual(second.data, first.data)
        self.assertEqual(Payment.objects.count(), 1)
        self.assertEqual(provider.call_count, 3)  # plan checked twice, payment initialized once
        self.institution.refresh_from_db()
        self.assertEqual(self.institution.plan, '')

    def test_browser_amount_and_plan_code_are_rejected(self):
        for data in [{'amount': 1}, {'plan_code': 'PLN_other'}, {'plan': 'enterprise'}, {'access_state': 'active'}]:
            self.assertEqual(self.post('initialize', data).status_code, 400)
        self.assertFalse(Payment.objects.exists())

    def test_invalid_plan_selection_is_rejected(self):
        for value in ['free', 'managed_exam', ['starter'], None]:
            response = self.client.patch(ROOT, {'plan': value}, format='json')
            self.assertEqual(response.status_code, 400, response.data)

    def test_unconfigured_plan_fails_safely(self):
        self.institution.requested_plan = 'growth'
        self.institution.save()
        response = self.post('initialize')
        self.assertEqual(response.status_code, 503)
        self.assertNotIn(KEY, str(response.data))
        self.assertFalse(Payment.objects.exists())

    @patch('institutions.paystack.request', return_value={**CONFIG, 'amount': 1})
    def test_provider_plan_override_mismatch_blocks_checkout(self, provider):
        self.assertEqual(self.post('initialize').status_code, 503)
        self.assertFalse(Payment.objects.exists())

    def test_authentication_role_and_tenant_visibility_are_required(self):
        self.client.force_authenticate(None)
        self.assertIn(self.post('initialize').status_code, [401, 403])
        self.client.force_authenticate(self.teacher)
        self.assertEqual(self.post('initialize').status_code, 404)
        self.client.force_authenticate(self.owner)
        foreign = Institution.objects.create(name='Foreign billing institution')
        self.assertEqual(self.client.get(ROOT, HTTP_X_INSTITUTION_ID=str(foreign.pk)).status_code, 404)

    def test_multi_tenant_context_must_be_explicit(self):
        other = Institution.objects.create(name='Other owned institution')
        InstitutionMembership.objects.create(institution=other, user=self.owner, role='institution_admin')
        self.assertEqual(self.client.get(ROOT).status_code, 400)

    def test_forged_callback_query_does_not_activate(self):
        payment = self.payment()
        self.assertEqual(self.client.get(ROOT, {'success': 'true', 'reference': payment.provider_reference}).status_code, 200)
        self.institution.refresh_from_db()
        self.assertEqual(self.institution.plan, '')

    def test_verified_payment_activates_without_human_approval(self):
        payment = self.activate()
        self.assertEqual(self.institution.plan, 'starter')
        self.assertEqual(self.institution.access_state, 'active')
        self.assertTrue(capability_decision(self.institution, CORE)['allowed'])
        for capability in [PORTAL, 'automation', 'ai_agent', 'unknown']:
            self.assertFalse(capability_decision(self.institution, capability)['allowed'])
        self.assertEqual(payment.subscription.institution_id, self.institution.pk)

    def test_wrong_amount_currency_reference_plan_mode_or_association_never_activates(self):
        payment = self.payment()
        for wrong in [{'amount': 1}, {'amount': True}, {'currency': 'USD'}, {'reference': 'foreign'}, {'domain': 'live'},
                      {'plan_object': {'plan_code': 'PLN_other'}}, {'metadata': {}}, {'customer': {}}, {'paid_at': None}]:
            with self.subTest(wrong=wrong), patch('institutions.paystack.verify', return_value=self.verified(payment, **wrong)):
                self.assertEqual(self.post('verify', {'reference': payment.provider_reference}).status_code, 400)
            self.institution.refresh_from_db()
            self.assertEqual(self.institution.plan, '')

    def test_foreign_payment_reference_is_hidden(self):
        payment = self.payment()
        other = Institution.objects.create(name='Other owned institution')
        InstitutionMembership.objects.create(institution=other, user=self.owner, role='institution_admin')
        response = self.client.post(ROOT + 'verify/', {'reference': payment.provider_reference}, format='json', HTTP_X_INSTITUTION_ID=str(other.pk))
        self.assertEqual(response.status_code, 404)

    def test_pending_and_failed_provider_status_does_not_activate(self):
        payment = self.payment()
        for status in ['pending', 'failed', 'abandoned']:
            with patch('institutions.paystack.verify', return_value=self.verified(payment, status=status)):
                self.assertEqual(self.post('verify', {'reference': payment.provider_reference}).status_code, 200)
            self.institution.refresh_from_db()
            self.assertEqual(self.institution.plan, '')

    def test_unsigned_and_forged_webhooks_rejected(self):
        for signature in ['', 'forged']:
            response = self.client.post('/api/v1/workspace-billing/paystack/webhook/', b'{}', content_type='application/json', HTTP_X_PAYSTACK_SIGNATURE=signature)
            self.assertEqual(response.status_code, 403)
        self.assertFalse(SubscriptionEvent.objects.exists())

    def test_duplicate_delivery_and_verification_are_idempotent(self):
        payment = self.payment()
        with patch('institutions.paystack.verify', return_value=self.verified(payment)):
            for _ in range(2):
                response = self.webhook('charge.success', {'reference': payment.provider_reference, 'domain': 'test'})
                self.assertEqual(response.status_code, 200, response.data)
            self.post('verify', {'reference': payment.provider_reference})
        self.assertEqual(Payment.objects.count(), 1)
        self.assertEqual(SubscriptionEvent.objects.count(), 1)
        self.assertEqual(AuditEvent.objects.filter(metadata__action='subscription_activated').count(), 1)

    def test_recurring_payment_records_new_verified_transaction(self):
        payment = self.activate()
        reference = 'renewal-fixture'
        with patch('institutions.paystack.verify', return_value=self.verified(payment, reference=reference, id=999)), patch('institutions.paystack.subscription', return_value=self.remote()):
            response = self.webhook('charge.success', {'reference': reference, 'domain': 'test'})
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(Payment.objects.filter(status='success').count(), 1)
            self.assertTrue(SubscriptionEvent.objects.filter(event='charge.success', status='pending').exists())
            response = self.webhook('invoice.update', {'subscription': {'subscription_code': 'SUB_fixture'},
                'invoice_code': 'INV_renewal', 'paid': True, 'transaction': {'reference': reference}})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(Payment.objects.filter(status='success').count(), 2)
        self.assertEqual(Subscription.objects.get().status, 'active')

    def test_failed_renewal_records_failure_and_restricts_access_without_deleting_data(self):
        self.activate()
        with patch('institutions.paystack.subscription', return_value=self.remote('attention')):
            response = self.webhook('invoice.payment_failed', {'subscription': {'subscription_code': 'SUB_fixture'}, 'invoice_code': 'INV_fixture'})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(Subscription.objects.get().status, 'past_due')
        self.assertEqual(Payment.objects.filter(status='failed').count(), 1)
        self.assertFalse(capability_decision(self.institution, CORE)['allowed'])
        self.assertTrue(Institution.objects.filter(pk=self.institution.pk).exists())

    def test_cancellation_and_completion_follow_canonical_state(self):
        self.activate()
        for state, expected in [('cancelled', 'cancelled'), ('complete', 'expired')]:
            with patch('institutions.paystack.subscription', return_value=self.remote(state)):
                response = self.webhook('subscription.disable', {'subscription_code': 'SUB_fixture', 'status': state})
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(Subscription.objects.get().status, expected)
        self.assertFalse(capability_decision(self.institution, CORE)['allowed'])

    def test_out_of_order_failure_does_not_undo_current_provider_active_state(self):
        self.activate()
        with patch('institutions.paystack.subscription', return_value=self.remote('active')):
            self.assertEqual(self.webhook('invoice.payment_failed', {'subscription': {'subscription_code': 'SUB_fixture'}, 'invoice_code': 'INV_old'}).status_code, 200)
        self.assertEqual(Subscription.objects.get().status, 'active')

    def test_subscription_event_before_initial_payment_is_durable_pending_not_an_entitlement_grant(self):
        self.payment()
        with patch('institutions.paystack.subscription', return_value=self.remote()):
            self.assertEqual(self.webhook('subscription.create', {'subscription_code': 'SUB_fixture'}).status_code, 200)
        self.assertTrue(SubscriptionEvent.objects.filter(status='pending', identifiers={'subscription_code': 'SUB_fixture'}).exists())
        self.assertFalse(capability_decision(self.institution, CORE)['allowed'])

    def test_verified_payment_does_not_override_operator_suspension(self):
        self.institution.access_state = 'suspended'
        self.institution.save()
        self.activate()
        self.assertEqual(self.institution.access_state, 'suspended')
        self.assertFalse(capability_decision(self.institution, CORE)['allowed'])

    @patch('institutions.paystack.request', return_value=CONFIG)
    def test_existing_plan_cannot_be_instantly_switched(self, provider):
        self.activate()
        self.assertEqual(self.client.patch(ROOT, {'plan': 'enterprise'}, format='json').status_code, 400)
        self.assertEqual(self.post('initialize').status_code, 400)

    @override_settings(MADAAR_ALLOW_TEST_SUBSCRIPTION_BYPASS=True, MADAAR_ENVIRONMENT='test', DEBUG=True, SETTINGS_MODULE='institutions.test_settings')
    def test_test_bypass_uses_real_activation_service_and_is_audited(self):
        self.assertTrue(self.client.get(ROOT).data['test_bypass_available'])
        with patch('institutions.subscriptions.activate', wraps=billing.activate) as activate:
            response = self.post('test-activate')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(activate.call_count, 1)
        self.assertTrue(Payment.objects.get().simulated)
        self.institution.refresh_from_db()
        self.assertTrue(capability_decision(self.institution, CORE)['allowed'])
        self.assertTrue(AuditEvent.objects.filter(metadata__simulated=True).exists())

    def test_bypass_disabled_by_default_and_query_cannot_enable_it(self):
        with override_settings(MADAAR_ALLOW_TEST_SUBSCRIPTION_BYPASS=False):
            self.assertEqual(self.client.post(ROOT + 'test-activate/?enabled=true', {}, format='json').status_code, 403)
            self.assertEqual(self.post('test-activate').status_code, 403)

    @override_settings(MADAAR_ALLOW_TEST_SUBSCRIPTION_BYPASS=True, DEBUG=True)
    def test_production_and_live_mode_fail_closed_even_with_flag(self):
        for values in [{'MADAAR_ENVIRONMENT': 'production'}, {'MADAAR_PAYSTACK_MODE': 'live'}, {'SETTINGS_MODULE': 'config.settings.production', 'MADAAR_ENVIRONMENT': 'test'}]:
            with self.subTest(values=values), override_settings(**values):
                self.assertFalse(billing.bypass_available())
                self.assertEqual(self.post('test-activate').status_code, 403)
        self.assertFalse(Payment.objects.exists())

    @override_settings(MADAAR_ALLOW_TEST_SUBSCRIPTION_BYPASS=True, MADAAR_ENVIRONMENT='test', DEBUG=True, SETTINGS_MODULE='institutions.test_settings')
    def test_bypass_requires_administrative_authority(self):
        self.client.force_authenticate(self.teacher)
        self.assertEqual(self.post('test-activate').status_code, 404)
        self.assertFalse(Payment.objects.exists())

    def test_role_permission_is_not_granted_by_payment(self):
        from rest_framework.exceptions import PermissionDenied
        self.activate()
        with self.assertRaises(PermissionDenied):
            require_access(self.teacher, self.institution, CORE, {'institution_admin'})

    def test_database_rejects_invalid_subscription_state_and_duplicate_provider_reference(self):
        payment = self.payment()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Subscription.objects.filter(pk=payment.subscription_id).update(status='free_trial')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Payment.objects.create(subscription=payment.subscription, provider_reference=payment.provider_reference,
                plan='starter', expected_amount=1, currency='NGN')

    def test_missing_key_and_bad_redirect_fail_without_secret_leakage(self):
        for values in [{'MADAAR_PAYSTACK_TEST_SECRET_KEY': ''}, {'MADAAR_PAYMENT_RETURN_URL': 'https://user:secret@example.test/return'}]:
            with override_settings(**values):
                self.assertEqual(self.post('initialize').status_code, 503)
        self.assertFalse(Payment.objects.exists())

    def test_managed_examination_cannot_enter_workspace_billing(self):
        self.institution.workspace_mode = 'managed_exam'
        self.institution.save()
        self.assertEqual(self.post('initialize').status_code, 404)
        self.assertFalse(Payment.objects.exists())
