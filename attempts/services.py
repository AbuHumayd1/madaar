import secrets
from collections import defaultdict, namedtuple
from config.benchmark_observability import observe_service
from datetime import timedelta

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models import Count, Max, Prefetch
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, PermissionDenied, ValidationError

from assessments.models import Assessment, AssessmentQuestion
from audit.models import AuditEvent
from audit.services import record_event
from candidates.models import Candidate
from institutions.models import Institution
from questions.models import Question, QuestionOption
from .models import Attempt, AttemptGradingJob, AttemptQuestion, AttemptQuestionOption
from .access import ExamAccessContext, validate_quick_context, validate_quick_read_context
from .locking import candidate_execution_lock, locked_get, shared_row
from .tenancy import (
    active_group_ids_for_candidate, assessment_window_state, candidates_for_user,
)


class AttemptConflict(APIException):
    status_code = 409
    default_detail = "The attempt is no longer available for this operation."
    default_code = "attempt_conflict"


class CompletionReason:
    MANUAL = "manual"
    TIME_EXPIRED = "time_expired"
    INTEGRITY = "integrity"

    VALUES = {MANUAL, TIME_EXPIRED, INTEGRITY}


INTEGRITY_AUTO_SUBMITTED_EVENT = "integrity_auto_submitted"


def resolve_candidate(user, institution_id=None):
    qs = candidates_for_user(user)
    if institution_id is not None:
        qs = qs.filter(institution_id=institution_id)
    candidates = list(qs.select_related("institution")[:2])
    if not candidates:
        raise PermissionDenied("No candidate profile is linked to this account for the selected institution.")
    if len(candidates) > 1:
        raise ValidationError({"institution": "Select a candidate institution using X-Institution-ID."})
    return candidates[0]


AVAILABILITY_MESSAGES = {
    "upcoming": "Exam has not started yet.",
    "ended": "Exam has ended.",
    "not_open": "Exam is not open for candidates.",
    "not_eligible": "Candidate is not eligible.",
    "not_ready": "Exam is not ready for candidates.",
    "attempt_limit_reached": "No attempts remaining.",
    "resume_disabled": "This exam cannot be resumed.",
}


def assessment_unavailability_reason(error):
    """Expose only safe candidate reasons, never configuration/answer details."""
    code = "not_eligible" if isinstance(error, NotFound) else error.get_codes()
    return code if isinstance(code, str) and code in AVAILABILITY_MESSAGES else "not_ready"


AllocationOption = namedtuple("AllocationOption", ("pk", "is_correct", "order"))


def _allocation_options(row):
    # Quick start uses narrow immutable allocation facts; portal/preloaded
    # callers still use their existing model prefetch without extra queries.
    if hasattr(row, "_allocation_options"):
        return row._allocation_options
    return list(row.question.options.all())


def _validate_assessment_for_candidate(
    assessment, candidate, now, *, check_window=True, question_rows=None,
    eligible_group_ids=None, access_mode="portal",
):
    if assessment.institution_id != candidate.institution_id or not assessment.institution.is_active:
        raise NotFound()
    if candidate.status != Candidate.Status.ACTIVE:
        raise PermissionDenied(AVAILABILITY_MESSAGES["not_eligible"], code="not_eligible")
    if assessment.status not in {Assessment.Status.APPROVED, Assessment.Status.SCHEDULED}:
        raise PermissionDenied(AVAILABILITY_MESSAGES["not_open"], code="not_open")
    if check_window:
        window = assessment_window_state(assessment, now)
        if window == "upcoming":
            raise PermissionDenied(AVAILABILITY_MESSAGES["upcoming"], code="upcoming")
        if window == "ended":
            raise PermissionDenied(AVAILABILITY_MESSAGES["ended"], code="ended")
    if access_mode == "quick":
        if not assessment.uses_quick_delivery or not assessment.candidate_assignments.filter(candidate_id=candidate.pk).exists():
            raise PermissionDenied(AVAILABILITY_MESSAGES["not_eligible"], code="not_eligible")
    else:
        from assessments.eligibility import portal_candidate_is_assigned
        if not portal_candidate_is_assigned(assessment, candidate, eligible_group_ids):
            raise PermissionDenied(AVAILABILITY_MESSAGES["not_eligible"], code="not_eligible")

    rows = question_rows
    if rows is None:
        # Snapshot creation needs identifiers, ordering, marks and validation
        # fields only; do not repeatedly hydrate question text, explanations,
        # metadata or option text for every candidate in a start burst.
        queryset = assessment.assessment_questions.select_related("question").only(
            # Include the reverse-manager FK: deferring assessment_id causes
            # Django to fetch it separately for every AssessmentQuestion.
            "id", "assessment_id", "question_id", "order", "marks", "question__id",
            "question__institution_id", "question__subject_id",
            "question__question_type", "question__status", "question__content_locked",
        ).order_by("order", "id")
        if access_mode == "quick":
            rows = list(queryset)
            # Every start/recovery eligibility check rereads the actual
            # immutable options. Project exactly the validation and allocation
            # fields rather than constructing hundreds of option model objects
            # and reverse-manager QuerySets per candidate.
            grouped = defaultdict(list)
            for option_id, question_id, correct, order in QuestionOption.objects.filter(
                    question_id__in=[row.question_id for row in rows]).values_list(
                        "pk", "question_id", "is_correct", "order").order_by("question_id", "order", "pk"):
                grouped[question_id].append(AllocationOption(option_id, correct, order))
            for row in rows:
                row._allocation_options = grouped[row.question_id]
        else:
            rows = list(queryset.prefetch_related(Prefetch(
                "question__options",
                queryset=QuestionOption.objects.only("id", "question_id", "is_correct", "order"),
            )))
    specs = [{"question": row.question, "order": row.order, "marks": row.marks} for row in rows]
    try:
        assessment.validate_configuration(question_specs=specs, require_questions=True)
    except DjangoValidationError as exc:
        raise ValidationError(exc.message_dict if hasattr(exc, "message_dict") else exc.messages)
    if not rows:
        raise ValidationError({"questions": "The assessment has no configured questions."})
    for row in rows:
        question = row.question
        if not question.is_deliverable_revision:
            raise ValidationError({"questions": "Every delivered question must be an approved immutable revision."})
        options = _allocation_options(row)
        correct = sum(option.is_correct for option in options)
        if question.question_type == Question.Type.MULTIPLE_CHOICE and (len(options) < 2 or correct != 1):
            raise ValidationError({"questions": f"Question {question.pk} is not a valid multiple-choice question."})
        if question.question_type == Question.Type.MULTIPLE_SELECT and (len(options) < 2 or correct < 1):
            raise ValidationError({"questions": f"Question {question.pk} is not a valid multiple-select question."})
        if question.question_type == Question.Type.TRUE_FALSE and (len(options) != 2 or correct != 1):
            raise ValidationError({"questions": f"Question {question.pk} is not a valid true/false question."})
    return rows


def start_attempt(user, assessment_id, *, institution_id=None, now=None):
    candidate = resolve_candidate(user, institution_id)
    try:
        assessment = Assessment.objects.get(pk=assessment_id)
    except Assessment.DoesNotExist:
        raise NotFound()
    context = ExamAccessContext("portal", candidate, assessment, candidate.institution, user=user)
    return start_access_attempt(context, now=now)


@observe_service("attempt_start_ms")
def start_access_attempt(context, *, now=None):
    now = now or timezone.now()
    candidate, assessment_id, user = context.candidate, context.assessment.pk, context.user
    try:
        with transaction.atomic():
            if context.access_mode == "quick":
                context = validate_quick_context(context)
                candidate = context.candidate
                assessment_id, user = context.assessment.pk, context.user
            if context.access_mode == "quick":
                # Validation already owns the candidate mutex and shared lifecycle barriers.
                assessment = context.assessment
            else:
                # Legacy portal start retains its lifecycle locks, ordered before Candidate.
                Institution.objects.select_for_update().get(pk=candidate.institution_id)
                candidate = Candidate.objects.select_for_update().select_related("institution").get(pk=candidate.pk)
                try:
                    assessment = Assessment.objects.select_for_update(of=("self",)).select_related("institution", "group", "subject").get(pk=assessment_id)
                except Assessment.DoesNotExist:
                    raise NotFound()
            if assessment.institution_id != candidate.institution_id or not assessment.institution.is_active:
                raise NotFound()
            if candidate.status != Candidate.Status.ACTIVE:
                raise PermissionDenied(AVAILABILITY_MESSAGES["not_eligible"], code="not_eligible")
            if context.access_mode == "portal" and assessment.uses_quick_delivery:
                raise PermissionDenied(AVAILABILITY_MESSAGES["not_eligible"], code="not_eligible")
            active = Attempt.objects.select_for_update().filter(
                candidate=candidate, assessment=assessment, status=Attempt.Status.IN_PROGRESS,
            ).first()
            hall = False
            if context.access_mode == "quick":
                from assessments.hall import require_start, bind_attempt
                hall = require_start(context, active if active and now < active.expires_at else None)
            if active:
                if now >= active.expires_at:
                    expire_attempt(active, now, actor=user)
                else:
                    if not assessment.resume_allowed:
                        raise AttemptConflict("An active attempt already exists and resume is disabled.")
                    if hall:
                        bind_attempt(context, active)
                    return active, False
            rows = _validate_assessment_for_candidate(assessment, candidate, now, access_mode=context.access_mode)
            if context.access_mode != "quick":
                question_ids = [row.question_id for row in rows]
                list(Question.objects.select_for_update().filter(pk__in=question_ids).order_by("pk").values_list("pk", flat=True))
                rows = _validate_assessment_for_candidate(assessment, candidate, now, access_mode=context.access_mode)
            # Quick revisions/options are immutable once deliverable. The shared
            # Assessment barrier prevents configuration changes while copying them.
            history = Attempt.objects.filter(candidate=candidate, assessment=assessment).aggregate(
                used=Count("pk"), last=Max("attempt_number"),
            )
            if history["used"] >= assessment.attempt_limit:
                # Return normally so any expiry transition made above is committed.
                return None, False
            previous = history["last"] or 0
            attempt = Attempt.objects.create(
                institution=assessment.institution, assessment=assessment, candidate=candidate,
                attempt_number=previous + 1, status=Attempt.Status.IN_PROGRESS,
                started_at=now, expires_at=now + timedelta(minutes=assessment.duration_minutes), last_activity_at=now,
                pass_mark_snapshot=assessment.pass_mark,
            )
            if hall:
                bind_attempt(context, attempt)
            order_rows = list(rows)
            rng = secrets.SystemRandom()
            if assessment.randomize_questions:
                rng.shuffle(order_rows)
            # These snapshot models have no custom save hooks. Bulk insert on
            # backends that return generated PKs, retaining the portable fallback.
            question_snapshots = [
                AttemptQuestion(attempt_id=attempt.pk, question_id=row.question_id, order=position,
                                marks_available=row.marks)
                for position, row in enumerate(order_rows, start=1)
            ]
            from django.db import connections
            if connections[attempt._state.db].features.can_return_rows_from_bulk_insert:
                AttemptQuestion.objects.bulk_create(question_snapshots)
            else:
                for snapshot in question_snapshots:
                    snapshot.save(force_insert=True)
            option_snapshots = []
            for attempt_question, assessment_question in zip(question_snapshots, order_rows):
                options = sorted(_allocation_options(assessment_question), key=lambda option: (option.order, option.pk))
                if assessment.randomize_options:
                    rng.shuffle(options)
                option_snapshots.extend([
                    AttemptQuestionOption(attempt_question_id=attempt_question.pk, option_id=option.pk, order=position)
                    for position, option in enumerate(options, start=1)
                ])
            AttemptQuestionOption.objects.bulk_create(option_snapshots)
            attempt._created_question_count = len(question_snapshots)
            record_event(institution=assessment.institution, actor=user, event_type=AuditEvent.Type.ATTEMPT_STARTED, resource=attempt,
                         metadata={"assessment_id": assessment.pk})
            return attempt, True
    except IntegrityError:
        # A concurrent start may win the unique attempt-number race; return that active session.
        existing = Attempt.objects.filter(candidate=candidate, assessment_id=assessment_id, status=Attempt.Status.IN_PROGRESS).first()
        if existing and existing.expires_at > now and existing.assessment.resume_allowed:
            return existing, False
        raise AttemptConflict("A concurrent request changed the attempt state. Refresh and retry.")


def _accept_locked_attempt(locked, *, reason, now, actor=None, metadata=None):
    """Caller holds the Attempt mutex inside the authoritative transaction."""
    newly_finalized = False

    if locked.status == Attempt.Status.IN_PROGRESS:
        if reason == CompletionReason.TIME_EXPIRED and now < locked.expires_at:
            return locked, False, None
        actual_reason = CompletionReason.TIME_EXPIRED if now >= locked.expires_at else reason
        locked.status = (Attempt.Status.EXPIRED if actual_reason == CompletionReason.TIME_EXPIRED
                         else Attempt.Status.SUBMITTED)
        locked.submitted_at = now
        locked.last_activity_at = now
        locked.save(update_fields=("status", "submitted_at", "last_activity_at", "updated_at"))
        newly_finalized = True

        if actual_reason == CompletionReason.TIME_EXPIRED:
            record_event(
                institution=locked.institution, actor=actor, event_type=AuditEvent.Type.ATTEMPT_EXPIRED,
                resource=locked, metadata={"reason": actual_reason},
            )
        else:
            record_event(
                institution=locked.institution, actor=actor, event_type=AuditEvent.Type.ATTEMPT_SUBMITTED,
                resource=locked,
                metadata={"reason": "integrity_interruption_limit" if actual_reason == CompletionReason.INTEGRITY else actual_reason},
            )
            if actual_reason == CompletionReason.INTEGRITY:
                record_event(
                    institution=locked.institution, actor=actor, event_type=INTEGRITY_AUTO_SUBMITTED_EVENT,
                    resource=locked, metadata=metadata or {},
                )
    elif locked.status not in (Attempt.Status.SUBMITTED, Attempt.Status.EXPIRED):
        raise AttemptConflict("Only an in-progress attempt can be finalized.")
    elif locked.status == Attempt.Status.EXPIRED and locked.submitted_at is None:
        # Repair legacy lazy-expiry rows using their authoritative deadline.
        locked.submitted_at = locked.expires_at
        locked.save(update_fields=("submitted_at", "updated_at"))

    # Attempt serialization plus the OneToOne constraint protects duplicate calls.
    job, _ = AttemptGradingJob.objects.get_or_create(attempt=locked)
    return locked, newly_finalized, job


@transaction.atomic
def accept_attempt(attempt_or_id, *, reason, now=None, actor=None, metadata=None, context=None):
    """Close an attempt and record grading work, without creating a Result.

    With no outer transaction, successful return commits acceptance and the job.
    Inside an existing transaction this is a savepoint, not an independent commit.
    Candidate callers must supply a server-resolved context or use the existing
    authorized locking path. Context-free calls are trusted engine operations,
    matching finalize_attempt (including server-side expiry).
    """
    if reason not in CompletionReason.VALUES:
        raise ValueError(f"Unsupported attempt completion reason: {reason}")
    attempt_id = getattr(attempt_or_id, "pk", attempt_or_id)
    if context is not None:
        locked = lock_access_attempt(context, attempt_id)
        actor = context.user
    else:
        locked = locked_get(Attempt.objects.select_related("institution", "assessment", "candidate"), pk=attempt_id)
    # Evaluate the deadline after authorization and the Attempt mutex are acquired.
    return _accept_locked_attempt(locked, reason=reason, now=now or timezone.now(), actor=actor, metadata=metadata)


@observe_service("attempt_finalization_ms")
@transaction.atomic
def finalize_attempt(attempt_or_id, *, reason, now=None, actor=None, metadata=None):
    """CAP-6A compatibility wrapper: acceptance and marking still commit together."""
    if reason not in CompletionReason.VALUES:
        raise ValueError(f"Unsupported attempt completion reason: {reason}")
    attempt_id = getattr(attempt_or_id, "pk", attempt_or_id)
    locked = locked_get(Attempt.objects.select_related("institution", "assessment", "candidate"), pk=attempt_id)
    now = now or timezone.now()
    locked, newly_finalized, job = _accept_locked_attempt(
        locked, reason=reason, now=now, actor=actor, metadata=metadata,
    )
    if job is None:
        # A not-yet-due expiry check has no acceptance, job or grading side effects.
        return locked, False

    # Keep marking inside this outer transaction: failure rolls back acceptance,
    # audit and the job too. No HTTP caller stops at acceptance in CAP-6A.
    from results.models import Result
    did_grade = not Result.objects.filter(attempt_id=locked.pk).exists()
    if did_grade:
        from results.services import mark_attempt
        mark_attempt(locked.pk, now=now)
    if did_grade or job.state != AttemptGradingJob.State.COMPLETED:
        job.state = AttemptGradingJob.State.COMPLETED
        job.attempt_count += int(did_grade)
        job.completed_at = timezone.now()
        job.next_retry_at = None
        job.lease_token = None
        job.lease_expires_at = None
        job.failure_code = ""
        job.save(update_fields=(
            "state", "attempt_count", "completed_at", "next_retry_at",
            "lease_token", "lease_expires_at", "failure_code", "updated_at",
        ))
    return locked, newly_finalized


@observe_service("attempt_finalization_ms")
@transaction.atomic
def defer_attempt(attempt_or_id, *, reason, now=None, actor=None, metadata=None, context=None):
    """Accept atomically; HTTP never performs marking for a durable async job."""
    closed, changed, job = accept_attempt(
        attempt_or_id, reason=reason, now=now, actor=actor, metadata=metadata, context=context,
    )
    from .grading_jobs import dispatch_after_commit
    dispatch_after_commit(job)
    return closed, changed


def expire_attempt(attempt, now=None, *, actor=None):
    now = now or timezone.now()
    if attempt.status == Attempt.Status.IN_PROGRESS and now < attempt.expires_at:
        # The normal answer/review path holds the attempt lock already.
        # No database access or savepoint is needed for an unexpired row.
        return False
    return _expire_or_repair_attempt(attempt, now, actor=actor)


@transaction.atomic
def _expire_or_repair_attempt(attempt, now, *, actor=None):
    if attempt.status == Attempt.Status.IN_PROGRESS:
        locked, newly_expired = defer_attempt(
            attempt, reason=CompletionReason.TIME_EXPIRED, now=now, actor=actor,
        )
    elif AttemptGradingJob.objects.filter(attempt_id=attempt.pk).exists():
        # Accepted jobs are processed only by the worker, including on rejected
        # answer/review mutations. Ordinary status traffic must not grade them.
        return False
    else:
        # Deliberate legacy repair: a historical terminal row has no durable job.
        locked, newly_expired = finalize_attempt(
            attempt, reason=CompletionReason.TIME_EXPIRED, now=now, actor=actor,
        )
    attempt.status = locked.status
    attempt.submitted_at = locked.submitted_at
    attempt.last_activity_at = locked.last_activity_at
    attempt.updated_at = locked.updated_at
    return newly_expired


def lock_candidate_attempt(user, attempt_id):
    try:
        owned = Attempt.objects.select_related("candidate__institution", "assessment").get(
            pk=attempt_id, candidate__user=user, candidate__status=Candidate.Status.ACTIVE,
            institution__is_active=True,
        )
    except Attempt.DoesNotExist:
        raise NotFound()
    context = ExamAccessContext("portal", owned.candidate, owned.assessment, owned.candidate.institution, user=user)
    return lock_access_attempt(context, attempt_id)


def lock_access_attempt(context, attempt_id):
    if context.access_mode == "quick":
        context = validate_quick_context(context)
    else:
        # Portal access also keeps live authorization stable after narrowing joins.
        shared_row(Institution, context.institution.pk)
        candidate_execution_lock(Candidate.objects.all()).get(pk=context.candidate.pk)
        shared_row(Assessment, context.assessment.pk)
    filters = dict(pk=attempt_id, candidate_id=context.candidate.pk, assessment_id=context.assessment.pk,
                   institution_id=context.institution.pk, candidate__status=Candidate.Status.ACTIVE,
                   institution__is_active=True)
    if context.access_mode == "portal":
        filters["candidate__user"] = context.user
        filters["assessment__candidate_access__in"] = (Assessment.CandidateAccess.ASSIGNED_GROUP, Assessment.CandidateAccess.SPECIFIC_CANDIDATES)
        filters["assessment__quick_configuration__isnull"] = True
    try:
        if context.access_mode == "quick":
            # Lifecycle locks above already resolved the live graph. Avoid
            # hydrating the identical assessment/candidate/institution again.
            attempt = locked_get(Attempt.objects.all(), **filters)
            attempt.assessment, attempt.candidate, attempt.institution = context.assessment, context.candidate, context.institution
            return attempt
        return locked_get(Attempt.objects.select_related("assessment", "candidate", "institution"), **filters)
    except Attempt.DoesNotExist:
        raise NotFound()


def _quick_owned_attempt(context, attempt_id):
    try:
        # The immediately preceding committed session read already fetched
        # the related objects. Keep the ownership/active predicates on this
        # statement, but do not hydrate the same graph for a fourth time.
        attempt = Attempt.objects.get(
            pk=attempt_id, candidate_id=context.candidate.pk,
            assessment_id=context.assessment.pk, institution_id=context.institution.pk,
            candidate__status=Candidate.Status.ACTIVE, institution__is_active=True,
        )
        attempt.assessment, attempt.candidate, attempt.institution = context.assessment, context.candidate, context.institution
        return attempt
    except Attempt.DoesNotExist:
        raise NotFound()


def read_access_attempt(context, attempt_id):
    """Committed Quick reads; genuine repairs retain the writer protocol."""
    if connection.vendor == "postgresql":
        context = validate_quick_read_context(context, attempt_id=attempt_id, include_attempt=True)
        snapshot = context.quick_session._attempt_snapshot
        fields = Attempt._meta.concrete_fields
        # This model is used only for preparing the response. The legacy
        # expiry/terminal repair below still obtains a real locked fresh row.
        attempt = Attempt.from_db(connection.alias, [field.attname for field in fields],
                                   [field.to_python(snapshot[field.attname]) for field in fields])
        attempt.assessment, attempt.candidate, attempt.institution = context.assessment, context.candidate, context.institution
    else:
        context = validate_quick_read_context(context)
        attempt = _quick_owned_attempt(context, attempt_id)
    if attempt.status not in (Attempt.Status.IN_PROGRESS, Attempt.Status.SUBMITTED, Attempt.Status.EXPIRED):
        raise AttemptConflict("Only an in-progress attempt can be finalized.")
    terminal = attempt.status in (Attempt.Status.SUBMITTED, Attempt.Status.EXPIRED)
    from results.models import Result
    needs_finalization = (
        attempt.status == Attempt.Status.IN_PROGRESS and timezone.now() >= attempt.expires_at
    ) or (terminal and (
        (attempt.status == Attempt.Status.EXPIRED and attempt.submitted_at is None
         and not AttemptGradingJob.objects.filter(attempt_id=attempt.pk).exists())
        or (not Result.objects.filter(attempt_id=attempt.pk).exists()
            and not AttemptGradingJob.objects.filter(attempt_id=attempt.pk).exists())
    ))
    if needs_finalization:
        with transaction.atomic():
            # Revalidate and re-read under unchanged CAP-3 mutation locks.
            attempt = lock_access_attempt(context, attempt_id)
            expire_attempt(attempt, actor=context.user)
    return attempt


def recheck_access_attempt(context, attempt_id, *, question_id=None):
    """Authorization linearizes here, after eager response preparation.

    One statement rechecks the session, candidate eligibility, exact attempt
    tenant/ownership and optional question membership. No request-time trust,
    cross-request cache, or application-level lock is substituted.
    """
    return validate_quick_read_context(context, attempt_id=attempt_id, question_id=question_id)


def mark_question_for_review(attempt, question, marked, now=None):
    row = AttemptQuestion.objects.select_for_update().get(attempt=attempt, question=question)
    row.marked_for_review = marked
    row.save(update_fields=("marked_for_review", "updated_at"))
    attempt.last_activity_at = now or timezone.now()
    attempt.save(update_fields=("last_activity_at", "updated_at"))
    return row
