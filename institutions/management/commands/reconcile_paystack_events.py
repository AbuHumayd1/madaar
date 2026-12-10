from django.core.management.base import BaseCommand, CommandError
from institutions.reconciliation import reconcile_pending
from institutions.models import SubscriptionEvent


class Command(BaseCommand):
    help = 'Replay sanitized pending Paystack identifiers without guessing tenant associations.'

    def add_arguments(self, parser):
        parser.add_argument('--mode', choices=['test', 'live'], required=True)
        parser.add_argument('--limit', type=int, default=50)

    def handle(self, *args, **options):
        if not 1 <= options['limit'] <= 1000:
            raise CommandError('Limit must be between 1 and 1000.')
        processed = reconcile_pending(mode=options['mode'], limit=options['limit'])
        pending = SubscriptionEvent.objects.filter(provider='paystack', mode=options['mode'], status='pending').count()
        self.stdout.write(f'Processed: {processed}; pending: {pending}')
