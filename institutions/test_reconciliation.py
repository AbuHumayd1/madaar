"""Deterministic identity contracts; provider responses are mocked, not live payload claims."""
from unittest.mock import patch
from io import StringIO

from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.core.management import call_command
from rest_framework.exceptions import ValidationError
from audit.models import AuditEvent

from . import test_subscriptions as fixtures
from .models import Institution, InstitutionSubscription as Subscription, PaymentTransaction as Payment, SubscriptionInvoice as Invoice, SubscriptionEvent as Event
from .reconciliation import reconcile_pending
from .entitlements import CORE, capability_decision
from .paystack import PaymentUnavailable


@override_settings(MADAAR_PAYSTACK_MODE='test', MADAAR_PAYSTACK_TEST_SECRET_KEY=fixtures.KEY,
    MADAAR_WORKSPACE_PRICES={'test': {'starter': {**fixtures.CONFIG, 'self_service': True}}},
    MADAAR_ENVIRONMENT='test', MADAAR_PAYMENT_RETURN_URL='http://localhost:5173/checkout/return')
class ReconciliationTests(TestCase):
    setUp = fixtures.SubscriptionTests.setUp
    payment = fixtures.SubscriptionTests.payment
    verified = fixtures.SubscriptionTests.verified
    remote = fixtures.SubscriptionTests.remote
    webhook = fixtures.SubscriptionTests.webhook
    post = fixtures.SubscriptionTests.post

    def paid(self):
        payment = self.payment()
        with patch('institutions.paystack.verify', return_value=self.verified(payment)):
            from .subscriptions import verify_payment
            verify_payment(payment)
        payment.refresh_from_db()
        return payment

    def other_subscription(self, *, bound=False):
        institution = Institution.objects.create(name='Same customer, different tenant', access_state='pending', requested_plan='starter')
        sub = Subscription.objects.create(institution=institution, selected_plan='starter', active_plan='starter',
            customer_code='CUS_fixture', config=fixtures.CONFIG, status='active',
            subscription_code='SUB_other' if bound else None)
        return sub

    def invoice_event(self, reference, *, code='SUB_fixture', invoice='INV_fixture', name='invoice.update'):
        return self.webhook(name, {'domain': 'test', 'invoice_code': invoice,
            'subscription': {'subscription_code': code}, 'paid': True, 'transaction': {'reference': reference}})

    def test_initial_reference_is_authoritative_even_when_customer_and_plan_are_shared(self):
        payment = self.payment()
        other = self.other_subscription()
        with patch('institutions.paystack.verify', return_value=self.verified(payment)):
            self.assertEqual(self.webhook('charge.success', {'reference': payment.provider_reference}).status_code, 200)
        self.institution.refresh_from_db()
        other.institution.refresh_from_db()
        self.assertEqual(self.institution.plan, 'starter')
        self.assertEqual(other.institution.plan, '')
        self.assertEqual(Payment.objects.get(status='success').subscription_id, payment.subscription_id)

    def test_subscription_binds_only_through_known_payment_reference(self):
        payment = self.payment()
        self.other_subscription()
        with patch('institutions.paystack.verify', return_value=self.verified(payment)), patch('institutions.paystack.subscription', return_value=self.remote()):
            self.assertEqual(self.invoice_event(payment.provider_reference).status_code, 200)
        self.assertEqual(Subscription.objects.get(subscription_code='SUB_fixture').pk, payment.subscription_id)
        self.assertEqual(Invoice.objects.get().payment_id, payment.pk)
        self.assertEqual(Event.objects.get().status, 'processed')

    def test_existing_subscription_code_resolves_without_customer_lookup(self):
        payment = self.paid()
        Subscription.objects.filter(pk=payment.subscription_id).update(subscription_code='SUB_fixture')
        other = self.other_subscription(bound=True)
        with patch('institutions.paystack.subscription', return_value=self.remote('cancelled')):
            self.webhook('subscription.disable', {'subscription_code': 'SUB_fixture'})
        self.assertEqual(Subscription.objects.get(pk=payment.subscription_id).status, 'cancelled')
        other.refresh_from_db()
        self.assertEqual(other.status, 'active')

    def test_invoice_create_binds_occurrence_to_known_subscription(self):
        payment = self.paid()
        Subscription.objects.filter(pk=payment.subscription_id).update(subscription_code='SUB_fixture')
        with patch('institutions.paystack.subscription', return_value=self.remote()):
            self.webhook('invoice.create', {'subscription': {'subscription_code': 'SUB_fixture'}, 'invoice_code': 'INV_next'})
        self.assertEqual(Invoice.objects.get(invoice_code='INV_next').subscription_id, payment.subscription_id)
        self.assertEqual(Payment.objects.count(), 1)

    def test_invoice_only_identifier_resolves_recurring_reference(self):
        payment = self.paid()
        Subscription.objects.filter(pk=payment.subscription_id).update(subscription_code='SUB_fixture')
        Invoice.objects.create(subscription=payment.subscription, invoice_code='INV_next')
        self.other_subscription(bound=True)
        with patch('institutions.paystack.subscription', return_value=self.remote()), patch('institutions.paystack.verify', return_value=self.verified(payment, reference='next-charge', id=999)):
            self.webhook('invoice.update', {'invoice_code': 'INV_next', 'paid': True, 'transaction': {'reference': 'next-charge'}})
        recurring = Payment.objects.get(provider_reference='next-charge')
        self.assertEqual(recurring.subscription_id, payment.subscription_id)
        self.assertEqual(recurring.status, 'success')
        self.assertEqual(Invoice.objects.get(invoice_code='INV_next').payment_id, recurring.pk)

    def test_customer_plan_alone_never_bootstraps_even_a_single_candidate(self):
        payment = self.paid()
        with patch('institutions.paystack.subscription', return_value=self.remote()):
            self.webhook('subscription.create', {'subscription_code': 'SUB_fixture'})
        payment.subscription.refresh_from_db()
        self.assertIsNone(payment.subscription.subscription_code)
        self.assertEqual(Event.objects.get().status, 'pending')

    def test_two_same_customer_plan_candidates_stay_pending_without_guessing(self):
        payment = self.paid()
        self.other_subscription()
        with patch('institutions.paystack.subscription', return_value=self.remote()):
            self.webhook('subscription.create', {'subscription_code': 'SUB_fixture'})
        self.assertFalse(Subscription.objects.filter(subscription_code='SUB_fixture').exists())
        self.assertEqual(Event.objects.get().status, 'pending')
        self.assertEqual(Payment.objects.count(), 1)

    def test_unknown_charge_does_not_use_customer_plan_metadata_to_grant_access(self):
        self.payment()
        with patch('institutions.paystack.verify') as verify:
            self.webhook('charge.success', {'reference': 'unknown-reference', 'customer': {'customer_code': 'CUS_fixture'},
                'plan': {'plan_code': fixtures.CONFIG['plan_code']}, 'metadata': {'subscription_id': Subscription.objects.get().pk}})
        verify.assert_not_called()
        self.assertFalse(capability_decision(self.institution, CORE)['allowed'])
        self.assertEqual(Event.objects.get().identifiers, {'reference': 'unknown-reference'})
        self.assertEqual(Event.objects.get().status, 'pending')

    def test_later_invoice_reconciles_earlier_subscription_event(self):
        payment = self.payment()
        with patch('institutions.paystack.subscription', return_value=self.remote()), patch('institutions.paystack.verify', return_value=self.verified(payment)):
            self.webhook('subscription.create', {'subscription_code': 'SUB_fixture'})
            self.assertEqual(Event.objects.get().status, 'pending')
            self.invoice_event(payment.provider_reference)
        self.assertEqual(Event.objects.filter(status='processed').count(), 2)
        self.assertEqual(Subscription.objects.get().subscription_code, 'SUB_fixture')
        self.assertEqual(Payment.objects.count(), 1)

    def test_later_invoice_reconciles_unknown_charge_without_duplicate_payment(self):
        payment = self.paid()
        Subscription.objects.filter(pk=payment.subscription_id).update(subscription_code='SUB_fixture')
        with patch('institutions.paystack.subscription', return_value=self.remote()), patch('institutions.paystack.verify', return_value=self.verified(payment, reference='renewal', id=998)):
            self.webhook('charge.success', {'reference': 'renewal', 'id': 998})
            self.assertEqual(Event.objects.get().status, 'pending')
            self.invoice_event('renewal', invoice='INV_next')
        self.assertEqual(Payment.objects.filter(provider_reference='renewal').count(), 1)
        self.assertEqual(Event.objects.filter(status='pending').count(), 0)

    def test_initial_provider_verification_can_reconcile_a_pending_invoice(self):
        payment = self.payment()
        from .subscriptions import verify_payment
        with patch('institutions.paystack.subscription', side_effect=PaymentUnavailable()):
            self.invoice_event(payment.provider_reference)
        self.assertEqual(Event.objects.get().reason, 'provider_unavailable')
        with patch('institutions.paystack.subscription', return_value=self.remote()), patch('institutions.paystack.verify', return_value=self.verified(payment)):
            verify_payment(payment)
        self.assertEqual(Event.objects.get().status, 'processed')
        self.assertEqual(Subscription.objects.get().subscription_code, 'SUB_fixture')

    def test_duplicate_invoice_and_charge_do_not_duplicate_activation(self):
        payment = self.payment()
        with patch('institutions.paystack.subscription', return_value=self.remote()), patch('institutions.paystack.verify', return_value=self.verified(payment)):
            for _ in range(2):
                self.invoice_event(payment.provider_reference)
                self.webhook('charge.success', {'reference': payment.provider_reference})
        self.assertEqual(Invoice.objects.count(), 1)
        self.assertEqual(Payment.objects.count(), 1)
        self.assertEqual(Event.objects.count(), 2)
        self.assertEqual(AuditEvent.objects.filter(metadata__action='subscription_activated').count(), 1)

    def test_conflicting_subscription_binding_rolls_back_payment_and_is_auditable(self):
        payment = self.payment()
        other = self.other_subscription()
        other.subscription_code = 'SUB_fixture'
        other.save()
        self.invoice_event(payment.provider_reference)
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'pending')
        self.assertEqual(Event.objects.get().status, 'conflict')
        self.assertEqual(Subscription.objects.get(subscription_code='SUB_fixture').pk, other.pk)
        self.assertTrue(AuditEvent.objects.filter(metadata__action='subscription_reconciliation_conflict').exists())

    def test_subscription_cannot_replace_its_existing_provider_code(self):
        payment = self.paid()
        Subscription.objects.filter(pk=payment.subscription_id).update(subscription_code='SUB_original')
        with patch('institutions.paystack.subscription', return_value=self.remote()):
            self.invoice_event(payment.provider_reference)
        self.assertEqual(Subscription.objects.get().subscription_code, 'SUB_original')
        self.assertEqual(Event.objects.get().status, 'conflict')

    def test_conflicting_invoice_binding_cannot_move_tenants(self):
        payment = self.payment()
        other = self.other_subscription()
        Invoice.objects.create(subscription=other, invoice_code='INV_fixture')
        self.invoice_event(payment.provider_reference)
        self.assertEqual(Invoice.objects.get().subscription_id, other.pk)
        self.assertEqual(Event.objects.get().status, 'conflict')
        self.institution.refresh_from_db()
        self.assertEqual(self.institution.plan, '')

    def test_customer_plan_amount_currency_environment_mismatches_fail_after_resolution(self):
        payment = self.payment()
        for index, changes in enumerate([
            {'customer': {'customer_code': 'CUS_wrong'}}, {'plan': {'plan_code': 'PLN_wrong'}},
            {'plan': {**fixtures.CONFIG, 'currency': 'USD'}}, {'amount': 1}, {'domain': 'live'},
        ]):
            with self.subTest(changes=changes), patch('institutions.paystack.subscription', return_value=self.remote(**changes)), patch('institutions.paystack.verify', return_value=self.verified(payment)):
                self.invoice_event(payment.provider_reference, invoice=f'INV_bad{index}')
            self.institution.refresh_from_db()
            self.assertEqual(self.institution.plan, '')
        self.assertEqual(Event.objects.filter(status='rejected').count(), 5)
        self.assertFalse(Invoice.objects.exists())

    def test_transaction_verification_amount_currency_and_metadata_mismatches_fail_closed(self):
        payment = self.payment()
        for index, changes in enumerate([{'amount': 1}, {'currency': 'USD'}, {'metadata': {'institution_id': 999}}, {'reference': 'other'}]):
            with self.subTest(changes=changes), patch('institutions.paystack.subscription', return_value=self.remote()), patch('institutions.paystack.verify', return_value=self.verified(payment, **changes)):
                self.invoice_event(payment.provider_reference, invoice=f'INV_bad{index}')
            self.institution.refresh_from_db()
            self.assertEqual(self.institution.plan, '')
        self.assertEqual(Event.objects.filter(status='rejected').count(), 4)

    def test_cross_tenant_metadata_cannot_override_known_transaction_reference(self):
        payment = self.payment()
        other = self.other_subscription()
        with patch('institutions.paystack.verify', return_value=self.verified(payment,
            metadata={'institution_id': other.institution_id, 'subscription_id': other.pk, 'workspace_plan': 'starter'})):
            self.webhook('charge.success', {'reference': payment.provider_reference})
        self.assertEqual(Event.objects.get().status, 'rejected')
        self.institution.refresh_from_db()
        other.institution.refresh_from_db()
        self.assertEqual(self.institution.plan, '')
        self.assertEqual(other.institution.plan, '')

    def test_known_provider_transaction_id_can_bootstrap_without_customer_matching(self):
        payment = self.paid()
        self.other_subscription()
        with patch('institutions.paystack.subscription', return_value=self.remote()), patch('institutions.paystack.verify', return_value=self.verified(payment, id=int(payment.provider_transaction_id))):
            self.webhook('invoice.update', {'invoice_code': 'INV_byid', 'subscription': {'subscription_code': 'SUB_fixture'},
                'transaction': int(payment.provider_transaction_id), 'paid': True})
        self.assertEqual(Subscription.objects.get(subscription_code='SUB_fixture').pk, payment.subscription_id)
        self.assertEqual(Invoice.objects.get().payment_id, payment.pk)

    def test_provider_snapshot_can_bridge_subscription_code_to_known_transaction(self):
        payment = self.paid()
        remote = self.remote(most_recent_invoice={'transaction': int(payment.provider_transaction_id)})
        with patch('institutions.paystack.subscription', return_value=remote), patch('institutions.paystack.verify', return_value=self.verified(payment, id=int(payment.provider_transaction_id))), patch('institutions.paystack.transaction_by_id', return_value=self.verified(payment, id=int(payment.provider_transaction_id))):
            self.webhook('subscription.create', {'subscription_code': 'SUB_fixture'})
        self.assertEqual(Subscription.objects.get().subscription_code, 'SUB_fixture')
        self.assertEqual(Event.objects.get().status, 'processed')

    def test_missing_provider_bridge_fields_stay_pending_and_store_no_sensitive_payload(self):
        self.payment()
        with patch('institutions.paystack.subscription', return_value=self.remote(invoices=[])):
            self.webhook('subscription.create', {'subscription_code': 'SUB_fixture', 'authorization': {'authorization_code': 'DO_NOT_STORE'}, 'email_token': 'DO_NOT_STORE'})
        event = Event.objects.get()
        self.assertEqual(event.status, 'pending')
        self.assertEqual(event.identifiers, {'subscription_code': 'SUB_fixture'})
        self.assertNotIn('DO_NOT_STORE', str(event.__dict__))

    def test_provider_snapshot_can_bridge_through_already_bound_paid_invoice(self):
        payment = self.paid()
        Invoice.objects.create(subscription=payment.subscription, payment=payment, invoice_code='INV_known')
        remote = self.remote(most_recent_invoice={'invoice_code': 'INV_known', 'transaction': None})
        with patch('institutions.paystack.subscription', return_value=remote), patch('institutions.paystack.verify', return_value=self.verified(payment)):
            self.webhook('subscription.create', {'subscription_code': 'SUB_fixture'})
        self.assertEqual(Subscription.objects.get().subscription_code, 'SUB_fixture')
        self.assertEqual(Event.objects.get().status, 'processed')
        self.assertEqual(Invoice.objects.get().payment_id, payment.pk)

    def test_provider_snapshot_invoice_and_transaction_cannot_identify_different_tenants(self):
        payment = self.paid()
        other = self.other_subscription()
        Invoice.objects.create(subscription=other, invoice_code='INV_other')
        remote = self.remote(most_recent_invoice={
            'invoice_code': 'INV_other', 'transaction': {'reference': payment.provider_reference}})
        with patch('institutions.paystack.subscription', return_value=remote), patch('institutions.paystack.verify') as verify:
            self.webhook('subscription.create', {'subscription_code': 'SUB_fixture'})
        verify.assert_not_called()
        self.assertEqual(Event.objects.get().status, 'conflict')
        self.assertFalse(Subscription.objects.filter(subscription_code='SUB_fixture').exists())
        self.assertEqual(Invoice.objects.get().subscription_id, other.pk)

    def test_provider_snapshot_unpaid_invoice_cannot_bootstrap_subscription_binding(self):
        payment = self.payment()
        Invoice.objects.create(subscription=payment.subscription, invoice_code='INV_unpaid')
        remote = self.remote(most_recent_invoice={'invoice_code': 'INV_unpaid', 'transaction': None})
        with patch('institutions.paystack.subscription', return_value=remote), patch('institutions.paystack.verify') as verify:
            self.webhook('subscription.create', {'subscription_code': 'SUB_fixture'})
        verify.assert_not_called()
        self.assertEqual(Event.objects.get().status, 'pending')
        self.assertIsNone(Subscription.objects.get().subscription_code)
        self.institution.refresh_from_db()
        self.assertEqual(self.institution.plan, '')

    def test_provider_subscription_currency_mismatch_rolls_back_initial_activation(self):
        payment = self.payment()
        with patch('institutions.paystack.subscription', return_value=self.remote(currency='USD')), patch('institutions.paystack.verify', return_value=self.verified(payment)):
            self.invoice_event(payment.provider_reference)
        self.assertEqual(Event.objects.get().status, 'rejected')
        payment.refresh_from_db()
        self.institution.refresh_from_db()
        self.assertEqual(payment.status, 'pending')
        self.assertEqual(self.institution.plan, '')
        self.assertFalse(Invoice.objects.exists())

    def test_conflicting_transaction_id_and_reference_never_activate(self):
        first = self.paid()
        other = self.other_subscription()
        second = Payment.objects.create(subscription=other, provider_reference='other-ref', provider_transaction_id='991',
            plan='starter', expected_amount=fixtures.CONFIG['amount'], currency='NGN', config=fixtures.CONFIG)
        self.webhook('charge.success', {'reference': first.provider_reference, 'id': int(second.provider_transaction_id)})
        self.assertEqual(Event.objects.get().status, 'conflict')
        self.assertEqual(Payment.objects.filter(status='success').count(), 1)

    def test_uniqueness_is_scoped_by_provider_and_mode_with_optional_null_codes(self):
        payment = self.payment()
        payment.provider_transaction_id = '998'
        payment.save()
        sub = payment.subscription
        sub.subscription_code = 'SUB_fixture'
        sub.save()
        other = self.other_subscription()
        with self.assertRaises(IntegrityError), transaction.atomic():
            other.subscription_code = 'SUB_fixture'
            other.save()
        other.refresh_from_db()
        other.mode, other.subscription_code = 'live', 'SUB_fixture'
        other.save()
        Invoice.objects.create(subscription=sub, invoice_code='INV_fixture')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Invoice.objects.create(subscription=sub, invoice_code='INV_fixture')
        Invoice.objects.create(subscription=other, mode='live', invoice_code='INV_fixture')
        Payment.objects.create(subscription=other, mode='live', provider_reference=payment.provider_reference,
            provider_transaction_id='998', plan='starter', expected_amount=1, currency='NGN')
        Payment.objects.create(subscription=sub, provider='another', provider_reference=payment.provider_reference,
            provider_transaction_id='998', plan='starter', expected_amount=1, currency='NGN')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Payment.objects.create(subscription=sub, provider_reference='different-reference',
                provider_transaction_id='998', plan='starter', expected_amount=1, currency='NGN')
        self.assertEqual(Payment.objects.count(), 3)

    def test_replay_remains_pending_until_a_deterministic_link_exists(self):
        self.payment()
        self.webhook('charge.success', {'reference': 'unknown'})
        self.assertEqual(reconcile_pending(mode='test'), 0)
        self.assertEqual(Event.objects.get().status, 'pending')
        self.assertEqual(Payment.objects.count(), 1)

    def test_callback_validation_failure_rolls_back_activation_and_audit(self):
        from .subscriptions import verify_payment
        payment = self.payment()
        Subscription.objects.filter(pk=payment.subscription_id).update(subscription_code='SUB_fixture', customer_code='CUS_fixture')
        payment = Payment.objects.select_related('subscription').get(pk=payment.pk)
        with patch('institutions.paystack.verify', return_value=self.verified(payment)), patch('institutions.paystack.subscription', return_value=self.remote(customer={'customer_code': 'CUS_wrong'})), self.assertRaises(ValidationError):
            verify_payment(payment)
        payment.refresh_from_db()
        self.institution.refresh_from_db()
        self.assertEqual(payment.status, 'pending')
        self.assertEqual(self.institution.plan, '')
        self.assertFalse(AuditEvent.objects.filter(metadata__action='subscription_activated').exists())

    def test_operator_replay_discovers_command_and_preserves_unresolved_event(self):
        self.payment()
        self.webhook('charge.success', {'reference': 'unknown'})
        output = StringIO()
        call_command('reconcile_paystack_events', mode='test', limit=10, stdout=output)
        self.assertIn('Processed: 0; pending: 1', output.getvalue())
        self.assertEqual(Event.objects.get().status, 'pending')

    def test_failed_invoice_with_transaction_reference_still_records_failure(self):
        payment = self.paid()
        Subscription.objects.filter(pk=payment.subscription_id).update(subscription_code='SUB_fixture')
        with patch('institutions.paystack.subscription', return_value=self.remote('attention')), patch('institutions.paystack.verify', return_value=self.verified(payment, reference='failed-renewal', status='failed', id=999)):
            self.invoice_event('failed-renewal', invoice='INV_failed', name='invoice.payment_failed')
        self.assertEqual(Event.objects.get().status, 'processed')
        self.assertEqual(Subscription.objects.get().status, 'past_due')
        self.assertEqual(Payment.objects.filter(status='failed').count(), 1)
        self.assertEqual(Invoice.objects.get().payment.provider_reference, 'failed-renewal')
