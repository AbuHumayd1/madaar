import django.db.models.deletion
from django.db import migrations, models
from django.utils import timezone


def backfill_payment_modes(apps, schema_editor):
    Subscription = apps.get_model('institutions', 'InstitutionSubscription')
    Payment = apps.get_model('institutions', 'PaymentTransaction')
    alias = schema_editor.connection.alias
    for sub in Subscription.objects.using(alias).all().iterator():
        Payment.objects.using(alias).filter(subscription_id=sub.pk).update(mode=sub.mode)
    Subscription.objects.using(alias).filter(subscription_code='').update(subscription_code=None)
    Payment.objects.using(alias).filter(provider_transaction_id='').update(provider_transaction_id=None)


class Migration(migrations.Migration):
    dependencies = [('institutions', '0007_workspace_subscriptions')]
    operations = [
        migrations.AlterField(model_name='institutionsubscription', name='subscription_code', field=models.CharField(blank=True, max_length=100, null=True)),
        migrations.AlterField(model_name='paymenttransaction', name='provider_reference', field=models.CharField(max_length=100)),
        migrations.AlterField(model_name='paymenttransaction', name='provider_transaction_id', field=models.CharField(blank=True, max_length=100, null=True)),
        migrations.AddField(model_name='paymenttransaction', name='mode', field=models.CharField(default='test', max_length=8)),
        migrations.RunPython(backfill_payment_modes, migrations.RunPython.noop),
        migrations.AddConstraint(model_name='institutionsubscription', constraint=models.UniqueConstraint(fields=('provider', 'mode', 'subscription_code'), name='subscription_provider_code_unique')),
        migrations.AddConstraint(model_name='institutionsubscription', constraint=models.CheckConstraint(condition=models.Q(subscription_code__isnull=True) | ~models.Q(subscription_code=''), name='subscription_code_not_empty')),
        migrations.AddConstraint(model_name='paymenttransaction', constraint=models.UniqueConstraint(fields=('provider', 'mode', 'provider_reference'), name='payment_provider_reference_unique')),
        migrations.AddConstraint(model_name='paymenttransaction', constraint=models.UniqueConstraint(fields=('provider', 'mode', 'provider_transaction_id'), name='payment_provider_id_unique')),
        migrations.AddConstraint(model_name='paymenttransaction', constraint=models.CheckConstraint(condition=~models.Q(provider_reference=''), name='payment_reference_not_empty')),
        migrations.AddConstraint(model_name='paymenttransaction', constraint=models.CheckConstraint(condition=models.Q(provider_transaction_id__isnull=True) | ~models.Q(provider_transaction_id=''), name='payment_provider_id_not_empty')),
        migrations.CreateModel(name='SubscriptionInvoice', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('provider', models.CharField(default='paystack', max_length=16)),
            ('mode', models.CharField(default='test', max_length=8)),
            ('invoice_code', models.CharField(max_length=100)),
            ('created_at', models.DateTimeField(auto_now_add=True)),
            ('payment', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='invoice', to='institutions.paymenttransaction')),
            ('subscription', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='invoices', to='institutions.institutionsubscription')),
        ], options={'constraints': [
            models.UniqueConstraint(fields=('provider', 'mode', 'invoice_code'), name='invoice_provider_code_unique'),
            models.CheckConstraint(condition=~models.Q(invoice_code=''), name='invoice_code_not_empty'),
        ]}),
        migrations.AlterField(model_name='subscriptionevent', name='digest', field=models.CharField(max_length=64)),
        migrations.AddField(model_name='subscriptionevent', name='provider', field=models.CharField(default='paystack', max_length=16)),
        # Historical hash-only receipts have no trustworthy environment information.
        migrations.AddField(model_name='subscriptionevent', name='mode', field=models.CharField(default='legacy', max_length=8)),
        migrations.AlterField(model_name='subscriptionevent', name='mode', field=models.CharField(default='test', max_length=8)),
        migrations.AddField(model_name='subscriptionevent', name='identifiers', field=models.JSONField(default=dict)),
        migrations.AddField(model_name='subscriptionevent', name='status', field=models.CharField(default='processed', max_length=16, choices=[(v, v) for v in ['pending', 'processed', 'conflict', 'rejected']])),
        migrations.AlterField(model_name='subscriptionevent', name='status', field=models.CharField(default='pending', max_length=16, choices=[(v, v) for v in ['pending', 'processed', 'conflict', 'rejected']])),
        migrations.AddField(model_name='subscriptionevent', name='reason', field=models.CharField(blank=True, max_length=64)),
        migrations.AddField(model_name='subscriptionevent', name='received_at', field=models.DateTimeField(auto_now_add=True, default=timezone.now), preserve_default=False),
        migrations.AlterField(model_name='subscriptionevent', name='processed_at', field=models.DateTimeField(blank=True, null=True)),
        migrations.AddConstraint(model_name='subscriptionevent', constraint=models.UniqueConstraint(fields=('provider', 'mode', 'digest'), name='event_provider_digest_unique')),
        migrations.AddConstraint(model_name='subscriptionevent', constraint=models.CheckConstraint(condition=models.Q(status__in=['pending', 'processed', 'conflict', 'rejected']), name='subscription_event_valid_status')),
    ]
