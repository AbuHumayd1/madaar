from attempts.access import ExamAccessContext
from attempts.models import Attempt
from .models import Result, ResultQuestion



def grading_status(attempt):
    if attempt.status not in (Attempt.Status.SUBMITTED, Attempt.Status.EXPIRED):
        return None
    if not hasattr(attempt, "_grading_status"):
        from attempts.models import AttemptGradingJob
        state = AttemptGradingJob.objects.filter(attempt_id=attempt.pk).values_list("state", flat=True).first()
        if state == AttemptGradingJob.State.COMPLETED:
            attempt._grading_status = "complete"
        elif state is not None:
            attempt._grading_status = state
        else:
            attempt._grading_status = "complete" if Result.objects.filter(attempt=attempt).exists() else "pending"
    return attempt._grading_status


def immediate_score(attempt, request):
    """A candidate-only allowlist, independent of result publication."""
    if (request is None or attempt.assessment.dic_results_held
            or not attempt.assessment.show_score_immediately):
        return None
    context = request.auth
    if isinstance(context, ExamAccessContext):
        owns = (context.access_mode == "quick" and context.candidate.pk == attempt.candidate_id
                and context.assessment.pk == attempt.assessment_id
                and context.institution.pk == attempt.institution_id)
    else:
        owns = (request.user.is_authenticated and attempt.candidate.user_id == request.user.pk
                and not attempt.assessment.uses_quick_delivery)
    if not owns or attempt.status not in (Attempt.Status.SUBMITTED, Attempt.Status.EXPIRED) or not attempt.submitted_at:
        return None
    if grading_status(attempt) != "complete":
        return None
    result = Result.objects.filter(attempt=attempt, candidate_id=attempt.candidate_id,
        assessment_id=attempt.assessment_id, institution_id=attempt.institution_id, marked_at__isnull=False).first()
    if result is None or result.total_marks <= 0:
        return None
    rows = result.questions.all()
    if (rows.count() != attempt.attempt_questions.count() or not rows.exists()
            or rows.filter(status=ResultQuestion.Status.INVALID).exists()):
        return None
    return {"marks_obtained": str(result.marks_obtained), "total_marks": str(result.total_marks)}
