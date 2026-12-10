import uuid
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('institutions', '0006_institution_requested_plan')]
    operations = [
        migrations.CreateModel(name='InstitutionSubscription', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('selected_plan', models.CharField(blank=True, max_length=20)),
            ('active_plan', models.CharField(blank=True, max_length=20)),
            ('provider', models.CharField(default='paystack', max_length=16)),
            ('mode', models.CharField(default='test', max_length=8)),
            ('customer_code', models.CharField(blank=True, max_length=100)),
            ('subscription_code', models.CharField(blank=True, max_length=100, null=True, unique=True)),
            ('status', models.CharField(choices=[('pending_checkout', 'Pending checkout'), ('payment_pending', 'Payment pending'), ('active', 'Active'), ('past_due', 'Past due'), ('cancelled', 'Cancelled'), ('expired', 'Expired')], default='pending_checkout', max_length=20)),
            ('config', models.JSONField(default=dict)),
            ('current_period_start', models.DateTimeField(blank=True, null=True)),
            ('current_period_end', models.DateTimeField(blank=True, null=True)),
            ('activated_at', models.DateTimeField(blank=True, null=True)),
            ('cancelled_at', models.DateTimeField(blank=True, null=True)),
            ('last_paid_at', models.DateTimeField(blank=True, null=True)),
            ('simulated', models.BooleanField(default=False)),
            ('created_at', models.DateTimeField(auto_now_add=True)),
            ('updated_at', models.DateTimeField(auto_now=True)),
            ('institution', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name='subscription', to='institutions.institution')),
        ], options={'constraints': [
            models.CheckConstraint(condition=models.Q(status__in=['pending_checkout', 'payment_pending', 'active', 'past_due', 'cancelled', 'expired']), name='subscription_valid_status'),
            models.CheckConstraint(condition=models.Q(selected_plan__in=['', 'starter', 'growth', 'professional', 'enterprise']), name='subscription_valid_selection'),
            models.CheckConstraint(condition=models.Q(active_plan__in=['', 'starter', 'growth', 'professional', 'enterprise']), name='subscription_valid_plan'),
            models.CheckConstraint(condition=~models.Q(status='active') | ~models.Q(active_plan=''), name='subscription_active_has_plan'),
        ]}),
        migrations.CreateModel(name='PaymentTransaction', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('reference', models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
            ('provider', models.CharField(default='paystack', max_length=16)),
            ('provider_reference', models.CharField(max_length=100, unique=True)),
            ('provider_transaction_id', models.CharField(blank=True, max_length=100, null=True, unique=True)),
            ('authorization_url', models.URLField(blank=True, max_length=500)),
            ('plan', models.CharField(max_length=20)),
            ('expected_amount', models.PositiveBigIntegerField()),
            ('currency', models.CharField(max_length=3)),
            ('config', models.JSONField(default=dict)),
            ('status', models.CharField(choices=[('pending', 'pending'), ('success', 'success'), ('failed', 'failed'), ('cancelled', 'cancelled')], default='pending', max_length=16)),
            ('verified_amount', models.PositiveBigIntegerField(null=True)),
            ('verified_currency', models.CharField(blank=True, max_length=3)),
            ('paid_at', models.DateTimeField(null=True)),
            ('simulated', models.BooleanField(default=False)),
            ('created_at', models.DateTimeField(auto_now_add=True)),
            ('updated_at', models.DateTimeField(auto_now=True)),
            ('subscription', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='payments', to='institutions.institutionsubscription')),
        ], options={'constraints': [
            models.CheckConstraint(condition=models.Q(plan__in=['starter', 'growth', 'professional', 'enterprise']), name='payment_valid_plan'),
            models.CheckConstraint(condition=models.Q(status__in=['pending', 'success', 'failed', 'cancelled']), name='payment_valid_status'),
        ]}),
        migrations.CreateModel(name='SubscriptionEvent', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('digest', models.CharField(max_length=64, unique=True)),
            ('event', models.CharField(max_length=64)),
            ('processed_at', models.DateTimeField(auto_now_add=True)),
        ]),
    ]
