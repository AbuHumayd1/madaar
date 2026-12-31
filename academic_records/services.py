from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import transaction
from django.db.models import Count, F, Max, Q
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from academic_operations.models import AttendanceRecord
from audit.models import AuditEvent
from audit.services import record_event
from institutions.academic_models import AcademicPeriod, Enrolment
from institutions.entitlements import require_capability
from institutions.models import Institution
from institutions.workspace_access import require_result_release
from results.models import Result
from results.views import _candidate_visible
from tenants.querysets import can_manage_institution

from .models import ReportCard


def enrolments_for_period(institution, period):
    return Enrolment.objects.filter(institution=institution, candidate__institution=institution,
        group__institution=institution, session=period.session, start_date__lte=period.end_date,
    ).filter(Q(period__isnull=True) | Q(period=period)).filter(Q(end_date__isnull=True) | Q(end_date__gte=period.start_date))


def date_range(enrolment, period):
    return max(enrolment.start_date, period.start_date), min(enrolment.end_date or period.end_date, period.end_date)


def available_results(institution, enrolment, period):
    first, last = date_range(enrolment, period)
    try:
        zone = ZoneInfo(institution.timezone)
    except (ValueError, ZoneInfoNotFoundError):
        zone = timezone.get_default_timezone()
    return Result.objects.filter(
        institution=institution, candidate=enrolment.candidate, assessment__institution=institution,
        assessment__subject__institution=institution, assessment__group=enrolment.group,
        attempt__institution=institution, attempt__candidate=enrolment.candidate,
        attempt__assessment_id=F("assessment_id"), attempt__status__in=("submitted", "expired"),
        attempt__started_at__gte=datetime.combine(first, time.min, tzinfo=zone),
        attempt__started_at__lt=datetime.combine(last + timedelta(days=1), time.min, tzinfo=zone),
        status=Result.Status.PUBLISHED, published_at__isnull=False, total_marks__gt=0,
        assessment__dic_results_held=False,
    ).filter(
        Q(assessment__result_visibility="after_submission")
        | Q(assessment__result_visibility="scheduled_release", assessment__end_at__lte=timezone.now())
    ).select_related("assessment__subject", "institution", "attempt").order_by("assessment__subject__name", "assessment_id", "-attempt__attempt_number")


def result_row(result):
    return {
        "result_id": result.pk, "assessment_id": result.assessment_id,
        "subject": result.assessment.subject.name, "assessment": result.assessment.title,
        "attempt": result.attempt.attempt_number, "score": str(result.marks_obtained),
        "maximum": str(result.total_marks), "percentage": str(result.percentage),
        "grade": result.grade,
    }


def snapshot_for(institution, enrolment, period, result_ids, remark, *, lock=False):
    queryset = available_results(institution, enrolment, period).filter(pk__in=result_ids)
    if lock:
        queryset = queryset.select_for_update(of=("self",))
    results = list(queryset)
    if len(results) != len(result_ids) or len({result.assessment_id for result in results}) != len(result_ids):
        raise ValidationError({"result_ids": "Select one released result per assessment within this enrolment and period."})
    start, end = date_range(enrolment, period)
    counts = {state: 0 for state in AttendanceRecord.Status.values}
    for row in AttendanceRecord.objects.filter(
        institution=institution, candidate=enrolment.candidate, group=enrolment.group,
        session=period.session, attendance_date__range=(start, end),
    ).filter(Q(period=period) | Q(period__isnull=True)).order_by().values("status").annotate(total=Count("pk")):
        counts[row["status"]] = row["total"]
    return {
        "institution": institution.name,
        "learner": f"{enrolment.candidate.first_name} {enrolment.candidate.last_name}",
        "candidate_id": enrolment.candidate.candidate_id, "group": enrolment.group.name,
        "session": period.session.name, "period": period.name,
        "starts_on": start.isoformat(), "ends_on": end.isoformat(),
        "results": [result_row(result) for result in results],
        "attendance": counts, "remark": remark,
    }


def audit(card, actor, action):
    record_event(institution=card.institution, actor=actor, event_type=AuditEvent.Type.INSTITUTION_CORE_CHANGED,
        resource=card, metadata={"action": action, "revision": card.revision})


@transaction.atomic
def create_card(institution, enrolment, period, result_ids, remark, actor):
    institution = Institution.objects.select_for_update().get(pk=institution.pk)
    if not can_manage_institution(actor, institution.pk, {"institution_admin"}):
        raise PermissionDenied()
    require_capability(institution, "report_cards")
    period = AcademicPeriod.objects.filter(institution=institution, pk=period.pk).first()
    if period is None:
        raise NotFound()
    enrolment = enrolments_for_period(institution, period).select_related("candidate", "group").filter(pk=enrolment.pk).first()
    if enrolment is None:
        raise NotFound()
    cards = ReportCard.objects.filter(institution=institution, enrolment=enrolment, period=period)
    if cards.filter(state__in=("draft", "published")).exists():
        raise ValidationError("Withdraw the current report card before creating a new revision.")
    snapshot = snapshot_for(institution, enrolment, period, result_ids, remark, lock=True)
    card = ReportCard.objects.create(institution=institution, enrolment=enrolment, period=period,
        revision=(cards.aggregate(number=Max("revision"))["number"] or 0) + 1,
        snapshot=snapshot, source_result_ids=result_ids, created_by=actor)
    audit(card, actor, "report_card_created")
    return card


@transaction.atomic
def transition_card(institution, card_id, actor, action):
    institution = Institution.objects.select_for_update().get(pk=institution.pk)
    if not can_manage_institution(actor, institution.pk, {"institution_admin"}):
        raise PermissionDenied()
    require_capability(institution, "report_cards")
    card = ReportCard.objects.filter(institution=institution, pk=card_id).select_for_update().first()
    if card is None:
        raise NotFound()
    if action == "publish":
        require_result_release(actor, institution.pk)
        if card.state != "draft":
            raise ValidationError("Only a draft can be published.")
        current = snapshot_for(institution, card.enrolment, card.period, card.source_result_ids, card.snapshot["remark"], lock=True)
        if current != card.snapshot:
            raise ValidationError("The underlying record changed. Withdraw this draft and create a new revision.")
        card.state, card.published_at = "published", timezone.now()
    elif action == "withdraw":
        if card.state not in ("draft", "published"):
            raise ValidationError("This report card has already been withdrawn.")
        card.state, card.withdrawn_at = "withdrawn", timezone.now()
    else:
        raise NotFound()
    card.save()
    audit(card, actor, f"report_card_{action}")
    return card


def source_results_visible(card):
    # Revocation or regrading must not leak obsolete marks through an old report card.
    results = Result.objects.filter(institution=card.institution, candidate=card.enrolment.candidate,
        pk__in=card.source_result_ids).select_related("institution", "assessment__subject", "attempt")
    expected = {row["result_id"]: row for row in card.snapshot["results"]}
    actual = list(results)
    fields = ("assessment_id", "attempt", "score", "maximum", "percentage", "grade")
    if len(actual) != len(expected):
        return False
    for result in actual:
        if result.pk not in expected or not _candidate_visible(result):
            return False
        row = result_row(result)
        if any(row[field] != expected[result.pk][field] for field in fields):
            return False
    return True
