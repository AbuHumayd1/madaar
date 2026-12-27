"""Moderation and regrading. Historical answers are never edited.

One person proposes a correction, a different person approves it. Applying it
re-marks the affected attempts through the normal marking service and records
each changed score.
"""
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from attempts.models import Attempt, AttemptQuestion
from audit.services import record_event
from questions.models import Question, QuestionOption
from results.models import Result, ResultQuestion
from .models import GradingAdjustment, ResultRevision

SCORABLE = (ResultQuestion.Status.CORRECT, ResultQuestion.Status.INCORRECT)


def regrade_limit():
    return getattr(settings, "INTELLIGENCE_REGRADE_LIMIT", 500)


def apply_adjustments(attempt, marks):
    """Overlay approved corrections on freshly computed (row, state, value, note)."""
    adjustments = list(GradingAdjustment.objects.filter(
        assessment_id=attempt.assessment_id, institution_id=attempt.institution_id,
        status=GradingAdjustment.Status.APPLIED,
    ).order_by("decided_at", "pk"))
    if not adjustments:
        return marks
    by_question, by_candidate = {}, {}
    for item in adjustments:          # the latest decision supersedes earlier ones
        if item.attempt_id is None:
            by_question[item.question_id] = item
        elif item.attempt_id == attempt.pk:
            by_candidate[item.question_id] = item
    output = []
    for row, state, value, note in marks:
        rule = by_candidate.get(row.question_id) or by_question.get(row.question_id)
        if rule is not None:
            state, value, note = _adjusted(attempt, row, rule, state, value, note)
        output.append((row, state, value, note))
    return output


def _adjusted(attempt, row, rule, state, value, note):
    available = Decimal(row.marks_available or 0)
    correct, incorrect = ResultQuestion.Status.CORRECT, ResultQuestion.Status.INCORRECT
    # A response outside this tenant/snapshot is never rewarded.
    if state == ResultQuestion.Status.INVALID and row.question.institution_id != attempt.institution_id:
        return state, value, note
    if rule.kind == GradingAdjustment.Kind.FULL_MARKS:
        return correct, available, "Full marks awarded after review."
    if rule.kind == GradingAdjustment.Kind.CANDIDATE_MARKS:
        awarded = min(max(rule.marks, Decimal("0.00")), available)
        return (correct if awarded == available else incorrect), awarded, "Mark moderated after review."
    if state not in SCORABLE:
        return state, value, note
    selected = set(attempt.answers.filter(question_id=row.question_id)
                   .values_list("selections__option_id", flat=True))
    wanted = set(rule.option_ids)
    if rule.kind == GradingAdjustment.Kind.ANSWER_KEY:
        matched = selected == wanted
    else:                              # single-answer questions only
        matched = state == correct or (len(selected) == 1 and selected <= wanted)
    return (correct if matched else incorrect), (available if matched else Decimal("0.00")), "Answer key corrected after review."


def affected_attempts(adjustment):
    queryset = Attempt.objects.filter(
        assessment_id=adjustment.assessment_id, institution_id=adjustment.institution_id,
        status__in=(Attempt.Status.SUBMITTED, Attempt.Status.EXPIRED),
        attempt_questions__question_id=adjustment.question_id,
    )
    if adjustment.attempt_id:
        queryset = queryset.filter(pk=adjustment.attempt_id)
    return queryset.order_by("pk")


@transaction.atomic
def propose(viewer, assessment, data):
    question_id, kind = data["question"], data["kind"]
    link = assessment.assessment_questions.filter(question_id=question_id).select_related("question").first()
    if link is None:
        raise ValidationError({"question": "Choose a question from this assessment."})
    question = link.question
    option_ids, marks, attempt = sorted(set(data.get("option_ids") or [])), data.get("marks"), None
    if kind in (GradingAdjustment.Kind.ANSWER_KEY, GradingAdjustment.Kind.ALSO_ACCEPT):
        valid = set(QuestionOption.objects.filter(question=question).values_list("pk", flat=True))
        if not option_ids or not set(option_ids) <= valid:
            raise ValidationError({"option_ids": "Choose options that belong to this question."})
        single = question.question_type != Question.Type.MULTIPLE_SELECT
        if kind == GradingAdjustment.Kind.ALSO_ACCEPT and not single:
            raise ValidationError({"kind": "For multiple-select questions, replace the correct answer instead."})
        if kind == GradingAdjustment.Kind.ANSWER_KEY and single and len(option_ids) != 1:
            raise ValidationError({"option_ids": "This question has exactly one correct answer."})
    else:
        option_ids = []
    if kind == GradingAdjustment.Kind.CANDIDATE_MARKS:
        row = AttemptQuestion.objects.filter(
            attempt_id=data.get("attempt"), question=question, attempt__assessment=assessment,
            attempt__institution=assessment.institution,
            attempt__status__in=(Attempt.Status.SUBMITTED, Attempt.Status.EXPIRED),
        ).select_related("attempt").first()
        if row is None:
            raise ValidationError({"attempt": "Choose a submitted attempt that received this question."})
        if marks is None or not Decimal("0") <= marks <= row.marks_available:
            raise ValidationError({"marks": f"Enter a mark from 0 to {row.marks_available}."})
        attempt = row.attempt
    else:
        marks = None
    if GradingAdjustment.objects.filter(assessment=assessment, question=question, attempt=attempt,
                                        status=GradingAdjustment.Status.PENDING).exists():
        raise ValidationError({"question": "A correction for this question is already awaiting approval."})
    adjustment = GradingAdjustment.objects.create(
        institution=assessment.institution, assessment=assessment, question=question, attempt=attempt,
        kind=kind, option_ids=option_ids, marks=marks, reason=data["reason"], proposed_by=viewer.user,
    )
    record_event(institution=assessment.institution, actor=viewer.user, event_type="grading_adjustment_proposed",
                 resource=adjustment, metadata={"assessment_id": assessment.pk, "kind": kind})
    return adjustment


def _locked(assessment, pk, expected):
    # Lock every correction of this exam so two decisions cannot re-mark at once.
    locked = list(GradingAdjustment.objects.select_for_update().filter(assessment=assessment).order_by("pk"))
    adjustment = next((item for item in locked if item.pk == int(pk)), None)
    if adjustment is None:
        raise NotFound()
    if adjustment.status != expected:
        raise ValidationError({"status": "This correction has already been decided."})
    return adjustment


def _remark(viewer, adjustment):
    from results.services import mark_attempt
    if Attempt.objects.filter(assessment_id=adjustment.assessment_id, status=Attempt.Status.IN_PROGRESS).exists():
        raise ValidationError({"assessment": "Wait until every attempt is finished before changing marks."})
    attempts = list(affected_attempts(adjustment).values_list("pk", flat=True))
    if len(attempts) > regrade_limit():
        raise ValidationError({"assessment": f"This would re-mark {len(attempts)} attempts; the limit is {regrade_limit()}."})
    fields = ("marks_obtained", "percentage", "grade", "passed")
    before = {row["attempt_id"]: row for row in Result.objects.filter(attempt_id__in=attempts).values("attempt_id", *fields)}
    changed = 0
    for attempt_id in attempts:
        result = mark_attempt(attempt_id, actor=viewer.user, allow_publish=False)
        old = before.get(attempt_id)
        if old and any(old[field] != getattr(result, field) for field in fields):
            changed += 1
            ResultRevision.objects.create(
                institution=adjustment.institution, result=result, adjustment=adjustment,
                before_marks=old["marks_obtained"], after_marks=result.marks_obtained,
                before_percentage=old["percentage"], after_percentage=result.percentage,
                before_grade=old["grade"], after_grade=result.grade,
                before_passed=old["passed"], after_passed=result.passed,
            )
    return len(attempts), changed


@transaction.atomic
def decide(viewer, assessment, pk, *, approve, note=""):
    adjustment = _locked(assessment, pk, GradingAdjustment.Status.PENDING)
    if approve and adjustment.proposed_by_id == viewer.user.pk:
        raise PermissionDenied("A different administrator must approve your correction.")
    adjustment.status = GradingAdjustment.Status.APPLIED if approve else GradingAdjustment.Status.REJECTED
    adjustment.decided_by, adjustment.decided_at, adjustment.decision_note = viewer.user, timezone.now(), note
    adjustment.save()
    remarked, changed = _remark(viewer, adjustment) if approve else (0, 0)
    record_event(institution=adjustment.institution, actor=viewer.user,
                 event_type="grading_adjustment_applied" if approve else "grading_adjustment_rejected",
                 resource=adjustment, metadata={"remarked": remarked, "changed": changed})
    return adjustment, remarked, changed


@transaction.atomic
def revert(viewer, assessment, pk, *, note):
    adjustment = _locked(assessment, pk, GradingAdjustment.Status.APPLIED)
    adjustment.status = GradingAdjustment.Status.REVERTED
    adjustment.reverted_by, adjustment.reverted_at, adjustment.decision_note = viewer.user, timezone.now(), note
    adjustment.save()
    remarked, changed = _remark(viewer, adjustment)
    record_event(institution=adjustment.institution, actor=viewer.user, event_type="grading_adjustment_reverted",
                 resource=adjustment, metadata={"remarked": remarked, "changed": changed})
    return adjustment, remarked, changed


def preview(viewer, assessment, adjustment):
    """Apply inside a rolled-back savepoint so the numbers come from real marking."""
    class Rollback(Exception):
        pass

    outcome = {}
    try:
        with transaction.atomic():
            item = _locked(assessment, adjustment.pk, GradingAdjustment.Status.PENDING)
            item.status, item.decided_at = GradingAdjustment.Status.APPLIED, timezone.now()
            item.save()
            remarked, changed = _remark(viewer, item)
            revisions = list(item.revisions.all())
            outcome = {
                "remarked": remarked, "changed": changed,
                "now_passing": sum(r.after_passed and not r.before_passed for r in revisions),
                "now_failing": sum(r.before_passed and not r.after_passed for r in revisions),
                "average_change": round(float(sum(r.after_percentage - r.before_percentage for r in revisions)) / changed, 1) if changed else 0,
            }
            raise Rollback()
    except Rollback:
        pass
    return outcome


def unmarked_attempts(assessment):
    return Attempt.objects.filter(
        assessment=assessment, institution=assessment.institution, result__isnull=True,
        status__in=(Attempt.Status.SUBMITTED, Attempt.Status.EXPIRED),
    )
