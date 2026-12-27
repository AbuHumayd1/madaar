"""Human-reviewed decisions, never client-supplied marks or automated penalties."""
from django.db import transaction
from django.db.models import Count, F
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from attempts.integrity import SUPPORTED_SIGNALS
from attempts.models import Attempt
from audit.models import AuditEvent
from audit.services import record_event
from institutions.entitlements import require_access
from institutions.models import Institution
from results.models import Result
from results.services import mark_attempt, withhold_result

from .models import IncidentReview, RegradeRequest

STAFF = {"institution_admin", "examiner"}


def scoped_attempts(institution):
    return Attempt.objects.filter(institution=institution, assessment__institution=institution,
                                  candidate__institution=institution)


def scoped_results(institution):
    return Result.objects.filter(institution=institution, assessment__institution=institution,
                                 candidate__institution=institution, attempt__institution=institution,
                                 attempt__assessment_id=F("assessment_id"), attempt__candidate_id=F("candidate_id"))


def result_snapshot(result):
    return {
        "score": str(result.marks_obtained), "maximum": str(result.total_marks),
        "pass_mark": str(result.pass_mark), "percentage": str(result.percentage),
        "grade": result.grade, "passed": result.passed, "status": result.status,
        "updated_at": result.updated_at.isoformat(),
    }


def audit(institution, actor, resource, action):
    record_event(institution=institution, actor=actor, event_type=AuditEvent.Type.INSTITUTION_CORE_CHANGED,
                 resource=resource, metadata={"action": action})


def lock_scope(institution, actor, capability, roles):
    institution = get_object_or_404(Institution.objects.select_for_update(), pk=institution.pk, is_active=True)
    require_access(actor, institution, capability, roles)
    return institution


def locked_result(institution, result_id):
    result = get_object_or_404(scoped_results(institution), pk=result_id)
    get_object_or_404(scoped_attempts(institution).select_for_update(of=("self",)), pk=result.attempt_id,
                      status__in=(Attempt.Status.SUBMITTED, Attempt.Status.EXPIRED))
    return get_object_or_404(scoped_results(institution).select_for_update(of=("self",)), pk=result_id)


@transaction.atomic
def request_regrade(institution, actor, result_id, reason):
    institution = lock_scope(institution, actor, "advanced_assessment", STAFF)
    result = locked_result(institution, result_id)
    if RegradeRequest.objects.filter(result=result, state="pending").exists():
        raise ValidationError("A regrade request is already pending.")
    case = RegradeRequest.objects.create(result=result, requested_by=actor, reason=reason,
                                        before=result_snapshot(result))
    audit(institution, actor, case, "regrade_requested")
    return case


@transaction.atomic
def decide_regrade(institution, actor, case_id, decision, note):
    institution = lock_scope(institution, actor, "advanced_assessment", {"institution_admin"})
    case = get_object_or_404(RegradeRequest.objects.select_for_update(of=("self",)),
                             pk=case_id, result__in=scoped_results(institution))
    if case.state != RegradeRequest.State.PENDING:
        raise ValidationError("This request has already been decided.")
    if case.requested_by_id == actor.pk:
        raise PermissionDenied("A different administrator must review this request.")
    result = locked_result(institution, case.result_id)
    if decision == "applied":
        if case.before != result_snapshot(result):
            raise ValidationError("The result changed. Reject this request and create a new one.")
        marked = mark_attempt(result.attempt_id, actor=actor, allow_auto_publish=False)
        current = result_snapshot(marked)
        # Changed published outcomes must pass the existing release workflow again.
        fields = ("score", "maximum", "pass_mark", "percentage", "grade", "passed")
        if result.status == Result.Status.PUBLISHED and any(case.before[k] != current[k] for k in fields):
            marked = withhold_result(marked.pk, actor=actor)
        case.after = result_snapshot(marked)
    case.state = decision
    case.decision_note = note
    case.reviewed_by = actor
    case.reviewed_at = timezone.now()
    case.save(update_fields=("state", "decision_note", "reviewed_by", "reviewed_at", "after"))
    audit(institution, actor, case, "regrade_" + decision)
    return case


def signal_events(institution):
    return AuditEvent.objects.filter(institution=institution, resource_type=Attempt._meta.label_lower,
                                     event_type__in=SUPPORTED_SIGNALS)


def signal_counts(institution, attempt_id):
    return {row["event_type"]: row["count"] for row in signal_events(institution).filter(
        resource_id=str(attempt_id)).order_by().values("event_type").annotate(count=Count("pk"))}


@transaction.atomic
def review_incident(institution, actor, attempt_id, state, note):
    institution = lock_scope(institution, actor, "advanced_integrity", STAFF)
    attempt = get_object_or_404(scoped_attempts(institution).select_for_update(of=("self",)), pk=attempt_id)
    if attempt.status == Attempt.Status.IN_PROGRESS:
        raise ValidationError("Wait until the attempt closes before reviewing signals.")
    if IncidentReview.objects.filter(attempt=attempt).exists():
        raise ValidationError("This incident has already been reviewed.")
    counts = signal_counts(institution, attempt.pk)
    if not counts:
        raise ValidationError("No recorded integrity signals.")
    incident = IncidentReview.objects.create(attempt=attempt, reviewed_by=actor, state=state,
                                             note=note, signals=counts)
    audit(institution, actor, incident, "incident_" + state)
    return incident
