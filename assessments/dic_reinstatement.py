"""Owner-authorised continuation of an early DIC submission.

Keep the original attempt, question/answer records and result as history.
A continuation is the same candidate and paper, not a fresh unrestricted retake.
"""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from attempts.models import Attempt, AttemptGradingJob, AttemptQuestion, AttemptQuestionOption, Answer, AnswerSelection
from audit.services import record_event
from results.models import Result, ResultQuestion
from results.services import withhold_result
from .models import QuickExamSession, PortalRegistration
from .quick_services import _credential_valid
from .quick_sessions import _locked_credential

REASONS = ("accidental_submit", "accidental_exit", "device_failure")


def remaining_seconds(attempt, exam):
    if (not exam.dic_results_held or not exam.resume_allowed or exam.status == "archived"
            or not attempt or attempt.status != Attempt.Status.SUBMITTED or not attempt.submitted_at
            or attempt.submitted_at < attempt.started_at):
        return 0
    return max(0, min(exam.duration_minutes * 60,
                      int((attempt.expires_at - attempt.submitted_at).total_seconds())))


def reinstatement_offer(attempt, exam, attempt_count, grade, job):
    seconds = remaining_seconds(attempt, exam)
    if (attempt_count != 1 or seconds <= 0 or not grade
            or grade.status == Result.Status.WITHHELD
            or (job and job.state != AttemptGradingJob.State.COMPLETED)):
        return None
    return {"attempt": attempt.pk, "remaining_seconds": seconds}


@transaction.atomic
def reinstate(partner, exam, actor, *, entry, expected_attempt, officer, reason, confirmed):
    from .portal import registrations, portal_only

    if partner != "dic" or not officer or not confirmed or reason not in REASONS:
        raise PermissionDenied()
    initial = registrations(partner, exam).filter(pk=entry).first()
    if not initial:
        raise PermissionDenied()
    # Canonical Quick lock order: Institution -> Candidate -> Assessment/
    # configuration -> credential -> Attempt -> Job -> Result.
    credential = _locked_credential(initial.credential_id)
    if not credential or credential.configuration.assessment_id != exam.pk:
        raise PermissionDenied()
    exam = credential.configuration.assessment
    now = timezone.now()
    if not _credential_valid(credential, now) or not portal_only(partner, exam):
        raise PermissionDenied()
    registration = registrations(partner, exam).filter(pk=entry, credential=credential).first()
    if not registration:
        raise PermissionDenied()
    attempts = list(Attempt.objects.select_for_update().filter(
        candidate_id=credential.candidate_id, assessment=exam, institution=exam.institution
    ).order_by("attempt_number"))
    if len(attempts) != 1 or attempts[0].pk != expected_attempt:
        raise ValidationError("This camper already has a continuation or the roster changed. Refresh before retrying.")
    original = attempts[0]
    job = AttemptGradingJob.objects.select_for_update().filter(attempt=original).first()
    grade = Result.objects.select_for_update().filter(
        attempt=original, assessment=exam, institution=exam.institution,
        candidate_id=credential.candidate_id).first()
    offer = reinstatement_offer(original, exam, len(attempts), grade, job)
    if not offer or ResultQuestion.objects.filter(result=grade, status=ResultQuestion.Status.INVALID).exists():
        raise ValidationError("Only an early, validly graded submission with results held can be reinstated once.")
    # Copy the actual immutable question and option ordering and saved answers.
    # Never regenerate from the current question bank or accept answer data from staff.
    source_questions = list(original.attempt_questions.prefetch_related("ordered_options").order_by("order"))
    if not source_questions:
        raise ValidationError("The original examination has no saved question allocation.")
    source_answers = list(original.answers.prefetch_related("selections"))
    available = {q.question_id: {o.option_id for o in q.ordered_options.all()} for q in source_questions}
    if any(a.question_id not in available or any(
            o.option_id not in available[a.question_id] for o in a.selections.all())
            for a in source_answers):
        raise ValidationError("The original answers require review; no continuation was created.")

    continuation = Attempt.objects.create(
        institution=original.institution, assessment=exam, candidate_id=original.candidate_id,
        attempt_number=original.attempt_number + 1, status=Attempt.Status.IN_PROGRESS,
        started_at=now, expires_at=now + timedelta(seconds=offer["remaining_seconds"]),
        last_activity_at=now, pass_mark_snapshot=original.pass_mark_snapshot)
    questions = AttemptQuestion.objects.bulk_create([
        AttemptQuestion(attempt=continuation, question_id=q.question_id, order=q.order,
                        marked_for_review=q.marked_for_review, marks_available=q.marks_available)
        for q in source_questions])
    AttemptQuestionOption.objects.bulk_create([
        AttemptQuestionOption(attempt_question=new, option_id=o.option_id, order=o.order)
        for old, new in zip(source_questions, questions) for o in old.ordered_options.all()])
    answers = Answer.objects.bulk_create([
        Answer(attempt=continuation, question_id=a.question_id, answered_at=a.answered_at)
        for a in source_answers])
    AnswerSelection.objects.bulk_create([
        AnswerSelection(answer=new, option_id=o.option_id)
        for old, new in zip(source_answers, answers) for o in old.selections.all()])

    # Preserve the former score and grading rows, but withhold it from release
    # and use the newest attempt for the linked DIC roster.
    withhold_result(grade.pk, actor=actor)
    QuickExamSession.objects.filter(credential=credential, revoked_at__isnull=True).update(revoked_at=now)
    PortalRegistration.objects.filter(pk=registration.pk).update(
        ticket_hash=None, expires=None, ticket_shared_hall=False)
    record_event(institution=exam.institution, actor=actor, event_type="dic_exam_reinstated",
                 resource=original, metadata={"assessment_id": exam.pk, "candidate_id": original.candidate_id,
                     "continuation_id": continuation.pk, "officer": officer, "reason": reason,
                     "remaining_seconds": offer["remaining_seconds"], "saved_answers": len(answers),
                     "original_result_status": grade.status})
    return {"attempt": continuation.pk, "remaining_seconds": offer["remaining_seconds"],
            "expires_at": continuation.expires_at}
