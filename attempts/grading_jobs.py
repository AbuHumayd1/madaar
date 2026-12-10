"""Recoverable grading backed by PostgreSQL; broker messages contain only job IDs."""
import logging
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from results.models import Result
from results.services import mark_attempt
from .locking import locked_get
from .models import Attempt, AttemptGradingJob

logger = logging.getLogger("madaar.grading")


class InvalidGradingState(Exception):
    """Fixed diagnostic code; never carry database data or exception messages."""


def eligible_jobs(now=None):
    now = now or timezone.now()
    return AttemptGradingJob.objects.filter(
        Q(state=AttemptGradingJob.State.PENDING)
        | Q(state=AttemptGradingJob.State.RETRY_PENDING, next_retry_at__lte=now)
        | (Q(state=AttemptGradingJob.State.PROCESSING) & (
            Q(lease_expires_at__lte=now) | Q(lease_expires_at__isnull=True))),
        attempt__status__in=(Attempt.Status.SUBMITTED, Attempt.Status.EXPIRED),
        attempt__submitted_at__isnull=False,
        attempt_count__lt=settings.GRADING_MAX_ATTEMPTS,
    )


def dispatch_grading_job(job_id, *, countdown=0):
    """Best-effort bounded publication. Failure cannot undo DB acceptance."""
    try:
        from .tasks import grade_attempt
        grade_attempt.apply_async(args=[job_id], countdown=countdown, retry=False)
        return True
    except Exception:
        # Do not log exceptions: broker errors may contain connection credentials.
        logger.warning("grading_dispatch_failed")
        return False


def dispatch_after_commit(job):
    if job and job.state != AttemptGradingJob.State.COMPLETED:
        transaction.on_commit(lambda job_id=job.pk: dispatch_grading_job(job_id), robust=True)


def _locked_job(job_id):
    attempt_id = AttemptGradingJob.objects.filter(pk=job_id).values_list("attempt_id", flat=True).first()
    if attempt_id is None:
        return None, None
    # Every grading/claim/recovery writer takes Attempt before Job, then Result.
    attempt = locked_get(Attempt.objects.select_related("assessment", "candidate", "institution"), pk=attempt_id)
    job = AttemptGradingJob.objects.select_for_update().filter(pk=job_id, attempt=attempt).first()
    return attempt, job


def _accepted_owner(attempt):
    return (
        attempt.status in (Attempt.Status.SUBMITTED, Attempt.Status.EXPIRED)
        and attempt.submitted_at is not None
        and attempt.institution_id == attempt.assessment.institution_id
        and attempt.institution_id == attempt.candidate.institution_id
    )


@transaction.atomic
def claim_job(job_id):
    attempt, job = _locked_job(job_id)
    if job is None or job.state == AttemptGradingJob.State.COMPLETED:
        return None
    now = timezone.now()
    if job.state == AttemptGradingJob.State.PROCESSING and job.lease_expires_at and job.lease_expires_at > now:
        return None
    if job.state == AttemptGradingJob.State.RETRY_PENDING and (
        job.next_retry_at is None or job.next_retry_at > now
    ):
        return None
    if not _accepted_owner(attempt) or job.attempt_count >= settings.GRADING_MAX_ATTEMPTS:
        job.state = AttemptGradingJob.State.RETRY_PENDING
        job.next_retry_at = None
        job.failure_code = (AttemptGradingJob.FailureCode.INVALID_STATE if not _accepted_owner(attempt)
                            else AttemptGradingJob.FailureCode.GRADING_FAILED)
        job.lease_token = None
        job.lease_expires_at = None
        job.save(update_fields=("state", "next_retry_at", "failure_code", "lease_token", "lease_expires_at", "updated_at"))
        return None
    job.state = AttemptGradingJob.State.PROCESSING
    job.attempt_count += 1
    job.lease_token = uuid.uuid4()
    job.lease_expires_at = now + timedelta(seconds=settings.GRADING_LEASE_SECONDS)
    job.next_retry_at = None
    job.failure_code = ""
    job.save(update_fields=("state", "attempt_count", "lease_token", "lease_expires_at",
                            "next_retry_at", "failure_code", "updated_at"))
    return job.lease_token


@transaction.atomic
def grade_claim(job_id, token):
    attempt, job = _locked_job(job_id)
    if job is None or job.state != AttemptGradingJob.State.PROCESSING or job.lease_token != token:
        return False
    if not _accepted_owner(attempt):
        raise InvalidGradingState()
    result = Result.objects.select_for_update().filter(attempt=attempt).first()
    if result is not None:
        if (
            (result.institution_id, result.assessment_id, result.candidate_id)
            != (attempt.institution_id, attempt.assessment_id, attempt.candidate_id)
            or result.questions.count() != attempt.attempt_questions.count()
            or result.questions.exclude(attempt_question__attempt=attempt).exists()
        ):
            raise InvalidGradingState()
        # A complete pre-existing result must not generate another grading audit.
    else:
        # Queue delay must not change scheduled publication eligibility.
        mark_attempt(attempt.pk, publication_at=attempt.submitted_at)
    job.state = AttemptGradingJob.State.COMPLETED
    job.completed_at = timezone.now()
    job.lease_token = None
    job.lease_expires_at = None
    job.next_retry_at = None
    job.failure_code = ""
    job.save(update_fields=("state", "completed_at", "lease_token", "lease_expires_at",
                            "next_retry_at", "failure_code", "updated_at"))
    return True


@transaction.atomic
def record_failure(job_id, token, *, invalid=False):
    _, job = _locked_job(job_id)
    if job is None or job.state != AttemptGradingJob.State.PROCESSING or job.lease_token != token:
        return None
    delay = None
    if not invalid and job.attempt_count < settings.GRADING_MAX_ATTEMPTS:
        delay = min(900, settings.GRADING_RETRY_BASE_SECONDS * (2 ** (job.attempt_count - 1)))
    job.state = AttemptGradingJob.State.RETRY_PENDING
    job.next_retry_at = timezone.now() + timedelta(seconds=delay) if delay is not None else None
    job.lease_token = None
    job.lease_expires_at = None
    job.failure_code = (AttemptGradingJob.FailureCode.INVALID_STATE if invalid
                        else AttemptGradingJob.FailureCode.GRADING_FAILED)
    job.save(update_fields=("state", "next_retry_at", "lease_token", "lease_expires_at", "failure_code", "updated_at"))
    return delay


def process_grading_job(job_id):
    """Return only a safe outcome and optional retry delay, never a raw error."""
    if type(job_id) is not int or job_id <= 0:
        return "ignored", None
    token = claim_job(job_id)
    if token is None:
        return "ignored", None
    try:
        return ("complete" if grade_claim(job_id, token) else "ignored"), None
    except InvalidGradingState:
        record_failure(job_id, token, invalid=True)
        logger.warning("grading_invalid_state")
        return "invalid_state", None
    except Exception:
        delay = record_failure(job_id, token)
        logger.warning("grading_retry_pending")
        return "retry_pending", delay


@transaction.atomic
def reset_exhausted_job(job_id):
    """Explicit operator retry; normal redispatch never resets attempt counts."""
    attempt, job = _locked_job(job_id)
    if job is None or not _accepted_owner(attempt):
        return False
    now = timezone.now()
    exhausted = (
        job.state == AttemptGradingJob.State.RETRY_PENDING
        and job.next_retry_at is None
        and job.failure_code == AttemptGradingJob.FailureCode.GRADING_FAILED
    ) or (
        job.state == AttemptGradingJob.State.PROCESSING
        and (job.lease_expires_at is None or job.lease_expires_at <= now)
        and job.attempt_count >= settings.GRADING_MAX_ATTEMPTS
    )
    if not exhausted:
        return False
    job.state = AttemptGradingJob.State.PENDING
    job.attempt_count = 0
    job.next_retry_at = None
    job.lease_token = None
    job.lease_expires_at = None
    job.failure_code = ""
    job.save(update_fields=("state", "attempt_count", "next_retry_at", "lease_token",
                            "lease_expires_at", "failure_code", "updated_at"))
    return True
