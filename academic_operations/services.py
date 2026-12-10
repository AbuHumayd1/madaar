from zoneinfo import ZoneInfo

from django.db.models import Count, Exists, OuterRef, Q
from django.utils import timezone

from institutions.academic_models import AcademicSession, Enrolment, TeachingAssignment

from .models import AttendanceRecord, TimetableSlot


def institution_today(institution):
    return timezone.localtime(timezone.now(), ZoneInfo(institution.timezone)).date()


def eligible_enrolments(*, institution, group, session, period, attendance_date):
    queryset = Enrolment.objects.filter(
        institution=institution,
        group=group,
        session=session,
        status=Enrolment.Status.ACTIVE,
        candidate__status="active",
        candidate__institution=institution,
        group__is_active=True,
        start_date__lte=attendance_date,
    ).filter(Q(end_date__isnull=True) | Q(end_date__gte=attendance_date))
    if period:
        queryset = queryset.filter(Q(period__isnull=True) | Q(period=period))
    else:
        queryset = queryset.filter(period__isnull=True)
    return queryset.select_related("candidate", "group", "session").order_by(
        "candidate__last_name", "candidate__first_name", "candidate_id",
    )


def teacher_can_manage_group(*, user, institution, group, session, period=None):
    assignments = TeachingAssignment.objects.filter(
        institution=institution,
        teacher__user=user,
        teacher__role="teacher",
        teacher__is_active=True,
        teacher__user__is_active=True,
        group=group,
        session=session,
        is_active=True,
    )
    if period:
        assignments = assignments.filter(Q(period__isnull=True) | Q(period=period))
    else:
        assignments = assignments.filter(period__isnull=True)
    return assignments.exists()


def attendance_counts(*, records, enrolled_count):
    counts = {status: 0 for status, _ in AttendanceRecord.Status.choices}
    for record in records:
        counts[record.status] += 1
    return attendance_counts_by_status(counts=counts, enrolled_count=enrolled_count)


def attendance_counts_by_status(*, counts, enrolled_count):
    recorded_count = sum(counts.values())
    denominator = counts["present"] + counts["late"] + counts["absent"]
    attendance_rate = round((counts["present"] + counts["late"]) * 100 / denominator, 1) if denominator else None
    return {
        "present": counts["present"],
        "late": counts["late"],
        "absent": counts["absent"],
        "excused": counts["excused"],
        "recorded": recorded_count,
        "unrecorded": max(enrolled_count - recorded_count, 0),
        "enrolled": enrolled_count,
        "attendance_rate": attendance_rate,
        "attendance_rate_denominator": denominator,
    }


def slots_for_date(*, institution, selected_date, group_ids=None, teacher_user=None, session=None):
    weekday = selected_date.weekday()
    queryset = TimetableSlot.objects.filter(
        timetable__institution=institution,
        timetable__is_active=True,
        status=TimetableSlot.Status.SCHEDULED,
        day_of_week=weekday,
        timetable__session__start_date__lte=selected_date,
        timetable__session__end_date__gte=selected_date,
    ).filter(
        Q(timetable__period__isnull=True)
        | Q(timetable__period__start_date__lte=selected_date, timetable__period__end_date__gte=selected_date)
    )
    if session is not None:
        queryset = queryset.filter(timetable__session=session)
    if group_ids is not None:
        queryset = queryset.filter(timetable__group_id__in=group_ids)
    if teacher_user is not None:
        queryset = queryset.filter(teacher__user=teacher_user)
    return queryset.select_related(
        "timetable__group", "timetable__session", "timetable__period", "subject", "teacher__user",
    ).order_by("start_time", "end_time", "pk")


def daily_attendance_summary(*, institution, selected_date, session, groups):
    summaries = []
    total = {
        "present": 0, "late": 0, "absent": 0, "excused": 0, "recorded": 0,
        "unrecorded": 0, "enrolled": 0, "attendance_rate": None, "attendance_rate_denominator": 0,
    }
    active_groups = list(groups)
    group_ids = [group.pk for group in active_groups]
    enrolments = eligible_enrolments_for_groups(
        institution=institution, groups=active_groups, session=session, attendance_date=selected_date,
    ).values("group_id").annotate(enrolled=Count("candidate_id", distinct=True))
    enrolled_by_group = {row["group_id"]: row["enrolled"] for row in enrolments}
    eligible_record_enrolments = Enrolment.objects.filter(
        institution=institution,
        group_id=OuterRef("group_id"),
        candidate_id=OuterRef("candidate_id"),
        session=session,
        status=Enrolment.Status.ACTIVE,
        candidate__status="active",
        group__is_active=True,
        start_date__lte=selected_date,
    ).filter(
        Q(end_date__isnull=True) | Q(end_date__gte=selected_date),
    ).filter(
        Q(period__isnull=True)
        | Q(period__start_date__lte=selected_date, period__end_date__gte=selected_date),
    )
    record_counts = AttendanceRecord.objects.filter(
        institution=institution,
        attendance_date=selected_date,
        session=session,
        group_id__in=group_ids,
    ).annotate(
        has_eligible_enrolment=Exists(eligible_record_enrolments),
    ).filter(
        has_eligible_enrolment=True,
    ).values("group_id", "status").annotate(total=Count("pk"))
    by_group = {}
    for row in record_counts:
        by_group.setdefault(row["group_id"], {})[row["status"]] = row["total"]
    for group in active_groups:
        counts = attendance_counts_by_status(
            counts={
                status: by_group.get(group.pk, {}).get(status, 0)
                for status, _ in AttendanceRecord.Status.choices
            },
            enrolled_count=enrolled_by_group.get(group.pk, 0),
        )
        summaries.append({"group": group.pk, "group_name": group.name, **counts})
        for key in ("present", "late", "absent", "excused", "recorded", "unrecorded", "enrolled", "attendance_rate_denominator"):
            total[key] += counts[key]
    denominator = total["present"] + total["late"] + total["absent"]
    total["attendance_rate"] = round((total["present"] + total["late"]) * 100 / denominator, 1) if denominator else None
    return {"groups": summaries, "totals": total}


def eligible_enrolments_for_groups(*, institution, groups, session, attendance_date):
    if not groups:
        return Enrolment.objects.none()
    return Enrolment.objects.filter(
        institution=institution,
        group_id__in=[group.pk for group in groups],
        session=session,
        status=Enrolment.Status.ACTIVE,
        candidate__status="active",
        group__is_active=True,
        start_date__lte=attendance_date,
    ).filter(
        Q(end_date__isnull=True) | Q(end_date__gte=attendance_date),
    ).filter(
        Q(period__isnull=True)
        | Q(period__start_date__lte=attendance_date, period__end_date__gte=attendance_date),
    ).select_related("group", "candidate")


def current_academic_context(institution):
    session = AcademicSession.objects.filter(institution=institution, current_for=institution).first()
    period = session.periods.filter(current_for=session).first() if session else None
    return session, period
