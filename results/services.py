from decimal import Decimal, ROUND_HALF_UP
from collections import defaultdict

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from attempts.models import Answer, Attempt, AttemptQuestion, AttemptQuestionOption
from attempts.locking import locked_get
from audit.models import AuditEvent
from audit.services import record_event
from questions.models import Question
from institutions.workspace_access import require_result_release
from .grading import grade_for_percentage
from .models import Result, ResultQuestion


def _authorize_actor(actor, institution_id, roles):
    if actor is None:
        return
    if actor.is_superuser or actor.institution_memberships.filter(
        is_active=True, institution__is_active=True, role="platform_admin",
    ).exists():
        return
    if not actor.institution_memberships.filter(
        institution_id=institution_id, is_active=True, institution__is_active=True, role__in=roles,
    ).exists():
        raise PermissionDenied("You do not have permission to perform this result action.")


def _question_mark(attempt, row):
    # mark_attempt prepares all inputs under the same Attempt lock. The
    # per-question validation remains identical; avoid 5 queries per row.
    answer = row._grading_answer
    available = Decimal(row.marks_available or 0)
    if row.question.institution_id != attempt.institution_id or row.question.subject_id != attempt.assessment.subject_id:
        return ResultQuestion.Status.INVALID, Decimal("0.00"), "Attempt question does not match the assessment tenant and subject."
    if not row._grading_in_assessment:
        return ResultQuestion.Status.INVALID, Decimal("0.00"), "Attempt question is not part of the assessment configuration."
    if answer is None:
        return ResultQuestion.Status.UNANSWERED, Decimal("0.00"), ""
    if answer.attempt_id != attempt.pk or answer.question_id != row.question_id:
        return ResultQuestion.Status.INVALID, Decimal("0.00"), "Stored answer does not match this attempt question."
    selections = list(answer.selections.all())
    selected = {selection.option_id for selection in selections}
    offered = row._grading_offered
    if len(selected) != len(selections) or not selected.issubset(offered) or any(s.option.question_id != row.question_id for s in selections):
        return ResultQuestion.Status.INVALID, Decimal("0.00"), "Stored selection is not valid for this attempt question."
    if not selected:
        return ResultQuestion.Status.UNANSWERED, Decimal("0.00"), ""
    question = row.question
    options = list(question.options.all())
    correct = {option.pk for option in options if option.is_correct}
    if question.question_type in (Question.Type.MULTIPLE_CHOICE, Question.Type.TRUE_FALSE):
        structurally_valid = len(correct) == 1 and len(options) >= 2
        structurally_valid = structurally_valid and (question.question_type != Question.Type.TRUE_FALSE or len(options) == 2)
        structurally_valid = structurally_valid and len(selected) == 1
    elif question.question_type == Question.Type.MULTIPLE_SELECT:
        structurally_valid = bool(correct) and len(options) >= 2
    else:
        structurally_valid = False
    if not structurally_valid or not correct.issubset(offered):
        return ResultQuestion.Status.INVALID, Decimal("0.00"), "Question answer key or option snapshot is invalid."
    is_correct = selected == correct
    return (ResultQuestion.Status.CORRECT if is_correct else ResultQuestion.Status.INCORRECT,
            available if is_correct else Decimal("0.00"), "")


def _eligible_for_immediate_publish(attempt, now):
    assessment = attempt.assessment
    if assessment.result_visibility == assessment.ResultVisibility.HIDDEN:
        return False
    if assessment.result_visibility == assessment.ResultVisibility.SCHEDULED_RELEASE:
        return bool(assessment.end_at and now >= assessment.end_at)
    return assessment.result_visibility == assessment.ResultVisibility.AFTER_SUBMISSION


@transaction.atomic
def mark_attempt(attempt_id, *, now=None, actor=None, publication_at=None, allow_auto_publish=True):
    now = now or timezone.now()
    try:
        attempt = locked_get(Attempt.objects.select_related("assessment", "candidate", "institution"), pk=attempt_id)
    except Attempt.DoesNotExist:
        from rest_framework.exceptions import NotFound
        raise NotFound()
    if attempt.status not in (Attempt.Status.SUBMITTED, Attempt.Status.EXPIRED):
        raise ValidationError({"attempt": "Only submitted or expired attempts can be marked."})
    _authorize_actor(actor, attempt.institution_id, {"platform_admin", "institution_admin", "examiner"})
    rows = list(AttemptQuestion.objects.filter(attempt=attempt).select_related("question").prefetch_related("question__options").order_by("order", "id"))
    # A terminal attempt is locked above, so answer/review writers cannot
    # mutate these snapshots. All collections are bounded to this attempt and
    # its exact assessment; nothing is shared across users or cached.
    answers = {answer.question_id: answer for answer in Answer.objects.filter(attempt_id=attempt.pk)
               .prefetch_related("selections__option")}
    offered = defaultdict(set)
    for row_id, option_id in AttemptQuestionOption.objects.filter(attempt_question__attempt_id=attempt.pk).values_list(
            "attempt_question_id", "option_id").order_by():
        offered[row_id].add(option_id)
    assessment_questions = set(attempt.assessment.assessment_questions.values_list("question_id", flat=True))
    for row in rows:
        row._grading_answer = answers.get(row.question_id)
        row._grading_in_assessment = row.question_id in assessment_questions
        row._grading_offered = offered[row.pk]
    total = sum((Decimal(row.marks_available or 0) for row in rows), Decimal("0.00"))
    obtained = Decimal("0.00")
    marks = []
    for row in rows:
        state, value, note = _question_mark(attempt, row)
        obtained += value
        marks.append((row, state, value, note))
    percentage = ((obtained * Decimal("100")) / total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if total > 0 else Decimal("0.00")
    passed = total > 0 and obtained >= Decimal(attempt.pass_mark_snapshot or 0)
    result, _ = Result.objects.select_for_update().get_or_create(
        attempt=attempt,
        defaults={"institution": attempt.institution, "candidate": attempt.candidate, "assessment": attempt.assessment,
                  "total_marks": total, "marks_obtained": obtained, "pass_mark": attempt.pass_mark_snapshot,
                  "percentage": percentage, "grade": grade_for_percentage(percentage), "passed": passed,
                  "status": Result.Status.PROVISIONAL, "marked_at": now},
    )
    # Re-marking reflects the unchanged historical evidence and remains idempotent.
    result.institution = attempt.institution
    result.candidate = attempt.candidate
    result.assessment = attempt.assessment
    result.total_marks = total
    result.marks_obtained = obtained
    result.pass_mark = attempt.pass_mark_snapshot
    result.percentage = percentage
    result.grade = grade_for_percentage(percentage)
    result.passed = passed
    was_published = result.status == Result.Status.PUBLISHED
    if result.status not in (Result.Status.PUBLISHED, Result.Status.WITHHELD):
        if (allow_auto_publish and attempt.assessment.result_release_mode == attempt.assessment.ResultReleaseMode.IMMEDIATE
                and _eligible_for_immediate_publish(attempt, publication_at or now)):
            result.status = Result.Status.PUBLISHED
            result.published_at = now
        else:
            result.status = Result.Status.PROVISIONAL
            result.published_at = None
    result.save()
    record_event(institution=result.institution, actor=actor, event_type=AuditEvent.Type.RESULT_MARKED,
                 resource=result, metadata={"attempt_id": attempt.pk, "result_status": result.status})
    if result.status == Result.Status.PUBLISHED and not was_published:
        record_event(institution=result.institution, actor=actor, event_type=AuditEvent.Type.RESULT_PUBLISHED,
                     resource=result, metadata={"release_mode": attempt.assessment.result_release_mode})
    # The Result and Attempt locks serialize marking, and the same unique
    # constraint governs the upsert. These detail models have no save hooks.
    # One batched statement preserves existing row IDs on re-marking, exact
    # detail values, and atomic rollback of the result/job/audit transaction.
    details = [ResultQuestion(result=result, attempt_question=row, marks_available=row.marks_available,
                              marks_obtained=value, status=state, validation_note=note)
               for row, state, value, note in marks]
    if details:
        ResultQuestion.objects.bulk_create(details, update_conflicts=True,
            unique_fields=("result", "attempt_question"),
            update_fields=("marks_available", "marks_obtained", "status", "validation_note"))
    result.questions.exclude(attempt_question_id__in=[row.pk for row, _, _, _ in marks]).delete()
    return result


@transaction.atomic
def publish_result(result_id, *, now=None, actor=None):
    now = now or timezone.now()
    try:
        institution_id = Result.objects.values_list("institution_id", flat=True).get(pk=result_id)
        require_result_release(actor, institution_id)
        result = Result.objects.select_for_update().select_related("assessment").get(pk=result_id)
    except Result.DoesNotExist:
        from rest_framework.exceptions import NotFound
        raise NotFound()
    if not result.marked_at:
        raise ValidationError({"result": "The result must be marked before publication."})
    assessment = result.assessment
    if assessment.result_visibility == assessment.ResultVisibility.HIDDEN:
        raise ValidationError({"result_visibility": "This assessment is configured to keep results hidden."})
    if assessment.result_visibility == assessment.ResultVisibility.SCHEDULED_RELEASE and (not assessment.end_at or now < assessment.end_at):
        raise ValidationError({"result_visibility": "The scheduled result release time has not arrived."})
    result.status = Result.Status.PUBLISHED
    result.published_at = result.published_at or now
    result.save(update_fields=("status", "published_at", "updated_at"))
    record_event(institution=result.institution, actor=actor, event_type=AuditEvent.Type.RESULT_PUBLISHED, resource=result)
    return result


@transaction.atomic
def withhold_result(result_id, *, actor=None):
    try:
        result = Result.objects.select_for_update().get(pk=result_id)
    except Result.DoesNotExist:
        from rest_framework.exceptions import NotFound
        raise NotFound()
    _authorize_actor(actor, result.institution_id, {"platform_admin", "institution_admin"})
    result.status = Result.Status.WITHHELD
    result.save(update_fields=("status", "updated_at"))
    record_event(institution=result.institution, actor=actor, event_type=AuditEvent.Type.RESULT_WITHHELD, resource=result)
    return result
