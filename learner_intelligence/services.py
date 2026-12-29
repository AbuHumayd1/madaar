"""Bounded descriptive evidence; never a prediction or grading decision."""
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Count, F, OuterRef, Q, Subquery, Sum
from django.utils import timezone

from academic_operations.models import AttendanceRecord
from assessments.models import Assessment
from results.models import Result, ResultQuestion
from institutions.entitlements import capability_decision

MAX_ASSESSMENTS = 100
MAX_TOPICS = 50
MIN_OBSERVATIONS = 5
MIN_ASSESSMENTS = 2


def released_results(candidate):
    now = timezone.now()
    institution = candidate.institution_id
    qs = Result.objects.filter(
        institution_id=institution, institution__is_active=True,
        candidate=candidate, candidate__institution_id=institution, candidate__status="active",
        assessment__institution_id=institution, assessment__subject__institution_id=institution,
        attempt__institution_id=institution, attempt__candidate_id=F("candidate_id"),
        attempt__assessment_id=F("assessment_id"), attempt__status__in=("submitted", "expired"),
        status=Result.Status.PUBLISHED, published_at__isnull=False, published_at__lte=now, total_marks__gt=0,
    ).filter(
        Q(assessment__result_visibility=Assessment.ResultVisibility.AFTER_SUBMISSION)
        | Q(assessment__result_visibility=Assessment.ResultVisibility.SCHEDULED_RELEASE, assessment__end_at__lte=now)
    )
    latest = qs.filter(assessment_id=OuterRef("assessment_id")).order_by("-attempt__attempt_number", "-pk").values("pk")[:1]
    return qs.filter(pk=Subquery(latest)).order_by("-attempt__started_at", "-pk")


def percentage(obtained, available):
    return (Decimal(obtained) * 100 / Decimal(available)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if available else None


def topic_state(observations, assessments, score):
    if observations < MIN_OBSERVATIONS or assessments < MIN_ASSESSMENTS or score is None:
        return "insufficient"
    if score < 60:
        return "focus"
    if score >= 80:
        return "strong"
    return "developing"


def pulse(candidate):
    # Latest currently released attempt for each assessment. Recomputed on every read,
    # so moderation, withholding or release-policy changes remove stale evidence.
    rows = list(released_results(candidate).select_related("assessment", "attempt")[:MAX_ASSESSMENTS + 1])
    bounded = len(rows) > MAX_ASSESSMENTS
    rows = rows[:MAX_ASSESSMENTS]
    institution = candidate.institution_id
    prefix = "attempt_question__question__"
    questions = ResultQuestion.objects.filter(
        result_id__in=[row.pk for row in rows],
        attempt_question__attempt_id=F("result__attempt_id"),
        attempt_question__question__institution_id=institution,
        attempt_question__question__subject__institution_id=institution,
        attempt_question__question__topic__institution_id=institution,
        attempt_question__question__topic__subject_id=F(prefix + "subject_id"),
        marks_available__gt=0,
        status__in=("correct", "incorrect", "unanswered"),
    ).filter(Q(result__assessment__is_combined=True) | Q(attempt_question__question__subject_id=F("result__assessment__subject_id")))
    aggregated = list(questions.order_by().values(prefix + "topic_id", prefix + "topic__name", prefix + "subject__name").annotate(
        observations=Count("pk"), assessments=Count("result__assessment_id", distinct=True),
        obtained=Sum("marks_obtained"), available=Sum("marks_available"),
    ).order_by(prefix + "topic_id"))
    topics = []
    for item in aggregated:
        score = percentage(item["obtained"], item["available"])
        topics.append({"id": item[prefix + "topic_id"], "name": item[prefix + "topic__name"],
                       "subject": item[prefix + "subject__name"], "observations": item["observations"],
                       "assessments": item["assessments"], "percentage": score,
                       "state": topic_state(item["observations"], item["assessments"], score)})
    topics.sort(key=lambda row: ({"focus": 0, "developing": 1, "strong": 2, "insufficient": 3}[row["state"]],
                                 row["percentage"], row["id"]))
    today = timezone.localdate()
    attendance = AttendanceRecord.objects.filter(
        institution_id=institution, candidate=candidate, group__institution_id=institution,
        session__institution_id=institution, attendance_date__gte=today-timedelta(days=29),
        attendance_date__lte=today,
    ).filter(Q(period__isnull=True) | Q(period__institution_id=institution)).order_by().values("status").annotate(count=Count("pk"))
    if not capability_decision(candidate.institution, "attendance")["allowed"]:
        attendance = []
    return {
        "assessments": len(rows), "assessment_limit_reached": bounded, "topic_limit_reached": len(topics) > MAX_TOPICS,
        "topics": topics[:MAX_TOPICS],
        "latest_results": [{"id": row.pk, "name": row.assessment.title, "percentage": percentage(row.marks_obtained, row.total_marks),
                            "date": row.attempt.started_at} for row in rows[:10]],
        "attendance": {row["status"]: row["count"] for row in attendance},
        "attention_topics": sum(row["state"] == "focus" for row in topics),
    }
