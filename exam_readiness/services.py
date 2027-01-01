"""Readiness evidence comes only from released, tenant-consistent objective results."""
from django.db import transaction
from django.db.models import Avg, Count, Exists, F, OuterRef, Q, Subquery
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from assessments.models import Assessment, QuickExamConfiguration
from attempts.tenancy import active_group_ids_for_candidate
from audit.models import AuditEvent
from audit.services import record_event
from institutions.entitlements import require_access
from institutions.models import Institution
from results.models import Result, ResultQuestion
from .models import PreparationAssessment

CAPABILITY = "external_exam_readiness"
STAFF = {"institution_admin", "examiner"}
READY = (Assessment.Status.APPROVED, Assessment.Status.SCHEDULED)
PRACTICE_TYPES = (Assessment.Type.QUIZ, Assessment.Type.TEST, Assessment.Type.CLASS_TEST, Assessment.Type.TRAINING_ASSESSMENT)
SUPPORTED_TYPES = (*PRACTICE_TYPES, Assessment.Type.MOCK_EXAM)


def portal_assessments(institution):
    return Assessment.objects.filter(institution=institution, subject__institution=institution,
        status__in=READY, assessment_type__in=SUPPORTED_TYPES,
        candidate_access__in=(Assessment.CandidateAccess.ASSIGNED_GROUP, Assessment.CandidateAccess.SPECIFIC_CANDIDATES),
    ).filter(Q(group__isnull=True) | Q(group__institution=institution, group__is_active=True)).filter(
        Q(candidate_access=Assessment.CandidateAccess.SPECIFIC_CANDIDATES) |
        Q(candidate_access=Assessment.CandidateAccess.ASSIGNED_GROUP, group__isnull=False)
    ).exclude(
        result_visibility=Assessment.ResultVisibility.HIDDEN,
    ).filter(~Exists(QuickExamConfiguration.objects.filter(assessment_id=OuterRef("pk"))))


def scoped_profiles(institution):
    return PreparationAssessment.objects.filter(assessment__institution=institution, assessment__subject__institution=institution)


def valid_profiles(institution):
    return scoped_profiles(institution).filter(assessment__in=portal_assessments(institution)).filter(
        Q(purpose="mock", assessment__assessment_type=Assessment.Type.MOCK_EXAM) |
        Q(purpose="practice", assessment__assessment_type__in=PRACTICE_TYPES)
    )


def eligible_profiles(candidate):
    groups = active_group_ids_for_candidate(candidate)
    exams = portal_assessments(candidate.institution).filter(
        Q(candidate_access=Assessment.CandidateAccess.ASSIGNED_GROUP, group_id__in=groups, group__is_active=True)
        | Q(candidate_access=Assessment.CandidateAccess.SPECIFIC_CANDIDATES, candidate_assignments__candidate=candidate)
    )
    return valid_profiles(candidate.institution).filter(is_active=True, assessment__in=exams)


def released_results(institution, profiles, now=None, candidate=None):
    now = now or timezone.now()
    results = Result.objects.filter(
        institution=institution, candidate__institution=institution, candidate__status="active",
        assessment__institution=institution, assessment__subject__institution=institution,
        assessment_id__in=profiles.values("assessment_id"), attempt__institution=institution,
        attempt__candidate_id=F("candidate_id"), attempt__assessment_id=F("assessment_id"),
        attempt__status__in=("submitted", "expired"), status=Result.Status.PUBLISHED,
        published_at__isnull=False, published_at__lte=now, total_marks__gt=0,
        assessment__dic_results_held=False,
    ).filter(Q(assessment__result_visibility=Assessment.ResultVisibility.AFTER_SUBMISSION) |
             Q(assessment__result_visibility=Assessment.ResultVisibility.SCHEDULED_RELEASE, assessment__end_at__lte=now))
    if candidate is not None:
        results = results.filter(candidate=candidate)
    # One latest currently released attempt per candidate and assessment.
    latest = results.filter(candidate_id=OuterRef("candidate_id"), assessment_id=OuterRef("assessment_id")).order_by(
        "-attempt__attempt_number", "-pk").values("pk")[:1]
    return results.filter(pk=Subquery(latest))


def audit(institution, actor, profile, action):
    record_event(institution=institution, actor=actor, event_type=AuditEvent.Type.INSTITUTION_CORE_CHANGED,
                 resource=profile, metadata={"action": action, "assessment": profile.assessment_id,
                                             "board": profile.board, "purpose": profile.purpose})


@transaction.atomic
def register_assessment(institution, actor, data):
    institution = get_object_or_404(Institution.objects.select_for_update(), pk=institution.pk, is_active=True)
    require_access(actor, institution, CAPABILITY, STAFF)
    # Lock the assessment before validating. Its configuration and attempt history are not modified.
    exam = get_object_or_404(Assessment.objects.select_for_update(of=("self",)), pk=data["assessment"], institution=institution)
    if not portal_assessments(institution).filter(pk=exam.pk).exists():
        raise ValidationError("Choose an approved or scheduled portal practice test or mock with releaseable results.")
    expected = "mock" if exam.assessment_type == Assessment.Type.MOCK_EXAM else "practice"
    if data["purpose"] != expected:
        raise ValidationError("Purpose must match the existing assessment type.")
    if PreparationAssessment.objects.filter(assessment=exam).exists():
        raise ValidationError("This assessment is already registered. Manage its existing preparation record.")
    profile = PreparationAssessment.objects.create(assessment=exam, board=data["board"], purpose=data["purpose"],
        target_percentage=data.get("target_percentage"), created_by=actor)
    audit(institution, actor, profile, "readiness_registered")
    return profile


@transaction.atomic
def set_active(institution, actor, profile_id, active):
    institution = get_object_or_404(Institution.objects.select_for_update(), pk=institution.pk, is_active=True)
    require_access(actor, institution, CAPABILITY, STAFF)
    profile = get_object_or_404(scoped_profiles(institution).select_for_update(of=("self",)), pk=profile_id)
    if active and not valid_profiles(institution).filter(pk=profile.pk).exists():
        raise ValidationError("The assessment is no longer eligible for readiness.")
    if profile.is_active != active:
        profile.is_active = active
        profile.save(update_fields=("is_active",))
        audit(institution, actor, profile, "readiness_enabled" if active else "readiness_disabled")
    return profile


def profile_data(profile):
    exam = profile.assessment
    return {"id": profile.pk, "assessment": exam.pk, "title": exam.title, "subject": exam.subject.name,
            "subject_id": exam.subject_id, "group": exam.group.name if exam.group_id and exam.group.institution_id == exam.institution_id else None,
            "board": profile.board, "purpose": profile.purpose, "is_active": profile.is_active,
            "target_percentage": profile.target_percentage, "duration_minutes": exam.duration_minutes,
            "assessment_status": exam.status, "start_at": exam.start_at, "end_at": exam.end_at}


def result_data(result, target):
    return {"score": result.marks_obtained, "maximum": result.total_marks, "percentage": result.percentage,
            "attempt": result.attempt.attempt_number, "released_at": result.published_at,
            "target_met": None if target is None else result.percentage >= target}


def topic_evidence(results, institution):
    return ResultQuestion.objects.filter(result__in=results,
        attempt_question__attempt_id=F("result__attempt_id"),
        attempt_question__question__institution=institution,
    ).filter(Q(result__assessment__is_combined=True) | Q(attempt_question__question__subject_id=F("result__assessment__subject_id"))).filter(Q(attempt_question__question__subject__institution=institution)).filter(Q(attempt_question__question__topic__isnull=True) |
             Q(attempt_question__question__topic__institution=institution)).order_by().values(
        "attempt_question__question__topic_id", "attempt_question__question__topic__name").annotate(
        exposures=Count("pk"), correct=Count("pk", filter=Q(status=ResultQuestion.Status.CORRECT)),
        incorrect=Count("pk", filter=Q(status=ResultQuestion.Status.INCORRECT)),
        unanswered=Count("pk", filter=Q(status=ResultQuestion.Status.UNANSWERED)),
        invalid=Count("pk", filter=Q(status=ResultQuestion.Status.INVALID)),
    ).order_by("attempt_question__question__topic_id")
