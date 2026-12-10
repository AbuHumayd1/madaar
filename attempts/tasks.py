from celery import shared_task
from django.conf import settings

from .grading_jobs import process_grading_job


@shared_task(bind=True, name="attempts.grade_attempt", ignore_result=True, acks_late=True, reject_on_worker_lost=True)
def grade_attempt(self, grading_job_id):
    try:
        outcome, delay = process_grading_job(grading_job_id)
    except Exception:
        # DB unavailability may prevent recording a claim/failure. Keep the
        # original durable job recoverable; never serialize the actual exception.
        outcome = "retry_pending"
        delay = min(900, settings.GRADING_RETRY_BASE_SECONDS * (2 ** min(self.request.retries, 10)))
    if delay is not None:
        raise self.retry(countdown=delay, max_retries=settings.GRADING_MAX_ATTEMPTS)
    return outcome
