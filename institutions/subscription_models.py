"""Workspace billing records. No payment instruments or provider secrets belong here."""
import uuid

from django.db import models
from django.db.models import Q


class InstitutionSubscription(models.Model):
    class Status(models.TextChoices):
        PENDING_CHECKOUT = 'pending_checkout', 'Pending checkout'
        PAYMENT_PENDING = 'payment_pending', 'Payment pending'
        ACTIVE = 'active', 'Active'
        PAST_DUE = 'past_due', 'Past due'
        CANCELLED = 'cancelled', 'Cancelled'
        EXPIRED = 'expired', 'Expired'

    institution = models.OneToOneField('institutions.Institution', on_delete=models.PROTECT, related_name='subscription')
    selected_plan = models.CharField(max_length=20, blank=True)
    active_plan = models.CharField(max_length=20, blank=True)
    provider = models.CharField(max_length=16, default='paystack')
    mode = models.CharField(max_length=8, default='test')
    customer_code = models.CharField(max_length=100, blank=True)
    subscription_code = models.CharField(max_length=100, null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING_CHECKOUT)
    config = models.JSONField(default=dict)
    current_period_start = models.DateTimeField(null=True, blank=True)
    current_period_end = models.DateTimeField(null=True, blank=True)
    activated_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    last_paid_at = models.DateTimeField(null=True, blank=True)
    simulated = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['provider', 'mode', 'subscription_code'], name='subscription_provider_code_unique'),
            models.CheckConstraint(condition=Q(subscription_code__isnull=True) | ~Q(subscription_code=''), name='subscription_code_not_empty'),
            models.CheckConstraint(condition=Q(status__in=['pending_checkout', 'payment_pending', 'active', 'past_due', 'cancelled', 'expired']), name='subscription_valid_status'),
            models.CheckConstraint(condition=Q(selected_plan__in=['', 'starter', 'growth', 'professional', 'enterprise']), name='subscription_valid_selection'),
            models.CheckConstraint(condition=Q(active_plan__in=['', 'starter', 'growth', 'professional', 'enterprise']), name='subscription_valid_plan'),
            models.CheckConstraint(condition=~Q(status='active') | ~Q(active_plan=''), name='subscription_active_has_plan'),
        ]


class PaymentTransaction(models.Model):
    subscription = models.ForeignKey(InstitutionSubscription, on_delete=models.PROTECT, related_name='payments')
    reference = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    provider = models.CharField(max_length=16, default='paystack')
    mode = models.CharField(max_length=8, default='test')
    provider_reference = models.CharField(max_length=100)
    provider_transaction_id = models.CharField(max_length=100, null=True, blank=True)
    authorization_url = models.URLField(max_length=500, blank=True)
    plan = models.CharField(max_length=20)
    expected_amount = models.PositiveBigIntegerField()
    currency = models.CharField(max_length=3)
    config = models.JSONField(default=dict)
    status = models.CharField(max_length=16, default='pending', choices=[(v, v) for v in ['pending', 'success', 'failed', 'cancelled']])
    verified_amount = models.PositiveBigIntegerField(null=True)
    verified_currency = models.CharField(max_length=3, blank=True)
    paid_at = models.DateTimeField(null=True)
    simulated = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['provider', 'mode', 'provider_reference'], name='payment_provider_reference_unique'),
            models.UniqueConstraint(fields=['provider', 'mode', 'provider_transaction_id'], name='payment_provider_id_unique'),
            models.CheckConstraint(condition=~Q(provider_reference=''), name='payment_reference_not_empty'),
            models.CheckConstraint(condition=Q(provider_transaction_id__isnull=True) | ~Q(provider_transaction_id=''), name='payment_provider_id_not_empty'),
            models.CheckConstraint(condition=Q(plan__in=['starter', 'growth', 'professional', 'enterprise']), name='payment_valid_plan'),
            models.CheckConstraint(condition=Q(status__in=['pending', 'success', 'failed', 'cancelled']), name='payment_valid_status'),
        ]


class SubscriptionInvoice(models.Model):
    """Only the durable identifiers needed to associate a provider billing occurrence."""
    subscription = models.ForeignKey(InstitutionSubscription, on_delete=models.PROTECT, related_name='invoices')
    provider = models.CharField(max_length=16, default='paystack')
    mode = models.CharField(max_length=8, default='test')
    invoice_code = models.CharField(max_length=100)
    payment = models.OneToOneField(PaymentTransaction, null=True, blank=True, on_delete=models.PROTECT, related_name='invoice')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['provider', 'mode', 'invoice_code'], name='invoice_provider_code_unique'),
            models.CheckConstraint(condition=~Q(invoice_code=''), name='invoice_code_not_empty'),
        ]


class SubscriptionEvent(models.Model):
    """Sanitized reconciliation inbox. Never stores the raw webhook body or credentials."""
    provider = models.CharField(max_length=16, default='paystack')
    mode = models.CharField(max_length=8, default='test')
    digest = models.CharField(max_length=64)
    event = models.CharField(max_length=64)
    identifiers = models.JSONField(default=dict)
    status = models.CharField(max_length=16, default='pending', choices=[(v, v) for v in ['pending', 'processed', 'conflict', 'rejected']])
    reason = models.CharField(max_length=64, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['provider', 'mode', 'digest'], name='event_provider_digest_unique'),
            models.CheckConstraint(condition=Q(status__in=['pending', 'processed', 'conflict', 'rejected']), name='subscription_event_valid_status'),
        ]
