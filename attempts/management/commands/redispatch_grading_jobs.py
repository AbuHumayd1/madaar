from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone

from attempts.grading_jobs import dispatch_grading_job, eligible_jobs, reset_exhausted_job
from attempts.models import AttemptGradingJob


class Command(BaseCommand):
    help = "Redispatch one bounded batch of durable grading jobs; never grade inline."

    def add_arguments(self, parser):
        parser.add_argument("--batch-size", type=int, default=100)
        parser.add_argument("--once", action="store_true", help="Explicit one-shot operation (the default).")
        parser.add_argument("--retry-exhausted", action="store_true",
                            help="Explicitly restart a bounded batch of exhausted grading failures.")

    def handle(self, *args, **options):
        limit = options["batch_size"]
        if not 1 <= limit <= 1000:
            raise CommandError("--batch-size must be between 1 and 1000.")
        if options["retry_exhausted"]:
            now = timezone.now()
            candidates = AttemptGradingJob.objects.filter(
                Q(state=AttemptGradingJob.State.RETRY_PENDING, next_retry_at__isnull=True,
                  failure_code=AttemptGradingJob.FailureCode.GRADING_FAILED)
                | Q(state=AttemptGradingJob.State.PROCESSING, lease_expires_at__lte=now),
            ).order_by("pk").values_list("pk", flat=True)[:limit]
            for job_id in list(candidates):
                reset_exhausted_job(job_id)
        ids = list(eligible_jobs().order_by("pk").values_list("pk", flat=True)[:limit])
        dispatched = sum(dispatch_grading_job(job_id) for job_id in ids)
        self.stdout.write(f"Selected {len(ids)}; dispatched {dispatched}; publication failures {len(ids) - dispatched}.")
