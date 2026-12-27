from decimal import Decimal

from django.db.models import Avg, Count, F, Q
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from candidates.views import resolve_portal_candidate
from institutions.entitlements import capability_decision, require_capability
from tenants.querysets import resolve_institution_context
from .models import PreparationAssessment
from .services import (CAPABILITY, STAFF, portal_assessments, scoped_profiles, valid_profiles,
    eligible_profiles, released_results, register_assessment, set_active, profile_data, result_data, topic_evidence)


class Registration(serializers.Serializer):
    assessment = serializers.IntegerField(min_value=1)
    board = serializers.ChoiceField(choices=PreparationAssessment.Board.choices)
    purpose = serializers.ChoiceField(choices=PreparationAssessment.Purpose.choices)
    target_percentage = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=Decimal("0"),
                                                 max_value=Decimal("100"), required=False, allow_null=True)


class Activation(serializers.Serializer):
    active = serializers.BooleanField()


class Filters(serializers.Serializer):
    board = serializers.ChoiceField(choices=PreparationAssessment.Board.choices, required=False)
    subject = serializers.IntegerField(min_value=1, required=False)
    search = serializers.CharField(max_length=100, allow_blank=True, required=False)


class PrivateView(APIView):
    permission_classes = (IsAuthenticated,)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        return response

    def paginate(self, queryset, request, transform=list):
        pager = PageNumberPagination()
        pager.page_size = 25
        page = pager.paginate_queryset(queryset, request, view=self)
        return pager.get_paginated_response(transform(page))

    def filters(self, request):
        filters = Filters(data=request.query_params)
        filters.is_valid(raise_exception=True)
        return filters.validated_data


class StaffView(PrivateView):
    def institution(self, request):
        institution = resolve_institution_context(request, STAFF)
        require_capability(institution, CAPABILITY)
        return institution


def filter_profiles(profiles, filters):
    if "board" in filters:
        profiles = profiles.filter(board=filters["board"])
    if "subject" in filters:
        profiles = profiles.filter(assessment__subject_id=filters["subject"])
    if filters.get("search"):
        profiles = profiles.filter(assessment__title__icontains=filters["search"])
    return profiles


class Catalogue(StaffView):
    def get(self, request):
        institution = self.institution(request)
        filters = self.filters(request)
        exams = portal_assessments(institution).filter(readiness_profile__isnull=True)
        if filters.get("search"):
            exams = exams.filter(title__icontains=filters["search"])
        if "subject" in filters:
            exams = exams.filter(subject_id=filters["subject"])
        response = self.paginate(exams.order_by("-pk").values("id", "title", "subject__name", "assessment_type"), request)
        response.data["subjects"] = list(portal_assessments(institution).filter(readiness_profile__isnull=True)
            .order_by("subject__name", "subject_id").values("subject_id", "subject__name").distinct()[:500])
        return response


class Profiles(StaffView):
    def get(self, request):
        institution = self.institution(request)
        profiles = filter_profiles(scoped_profiles(institution), self.filters(request))
        valid = valid_profiles(institution)

        def rows(page):
            ids = [p.pk for p in page]
            eligible = set(valid.filter(pk__in=ids).values_list("pk", flat=True))
            evidence = {r["assessment_id"]: r for r in released_results(institution, valid.filter(pk__in=ids, is_active=True)).
                order_by().values("assessment_id").annotate(learners=Count("candidate_id"), mean_percentage=Avg("percentage"))}
            return [{**profile_data(p), "eligible": p.pk in eligible, "evidence": evidence.get(p.assessment_id,
                     {"learners": 0, "mean_percentage": None})} for p in page]

        response = self.paginate(profiles.select_related("assessment__subject", "assessment__group"), request, rows)
        response.data["subjects"] = list(scoped_profiles(institution).order_by("assessment__subject__name", "assessment__subject_id")
            .values(subject_id=F("assessment__subject_id"), subject__name=F("assessment__subject__name")).distinct()[:500])
        return response

    def post(self, request):
        institution = self.institution(request)
        serializer = Registration(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = register_assessment(institution, request.user, serializer.validated_data)
        return Response(profile_data(profile), status=201)


class ProfileActivation(StaffView):
    def post(self, request, profile_id):
        institution = self.institution(request)
        serializer = Activation(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(profile_data(set_active(institution, request.user, profile_id, serializer.validated_data["active"])))


class StaffLearners(StaffView):
    def get(self, request, profile_id):
        institution = self.institution(request)
        profile = get_object_or_404(valid_profiles(institution), pk=profile_id, is_active=True)
        results = released_results(institution, valid_profiles(institution).filter(pk=profile.pk, is_active=True))
        def rows(page):
            return [{"candidate_id": r.candidate.candidate_id, "name": f"{r.candidate.first_name} {r.candidate.last_name}",
                **result_data(r, profile.target_percentage)} for r in page]
        return self.paginate(results.select_related("candidate", "attempt").order_by("candidate_id", "pk"), request, rows)


class StudentAccess(PrivateView):
    def get(self, request):
        candidate = resolve_portal_candidate(request.user)
        return Response({"allowed": capability_decision(candidate.institution, CAPABILITY)["allowed"]})


class StudentView(PrivateView):
    def candidate(self, request):
        candidate = resolve_portal_candidate(request.user)
        require_capability(candidate.institution, CAPABILITY)
        return candidate


class StudentReadiness(StudentView):
    def get(self, request):
        candidate = self.candidate(request)
        profiles = filter_profiles(eligible_profiles(candidate), self.filters(request))
        results = released_results(candidate.institution, profiles, candidate=candidate)
        summary = results.aggregate(released_assessments=Count("pk"), mean_percentage=Avg("percentage"),
            target_met=Count("pk", filter=Q(assessment__readiness_profile__target_percentage__isnull=False,
                                          percentage__gte=F("assessment__readiness_profile__target_percentage"))),
            targets_assessed=Count("pk", filter=Q(assessment__readiness_profile__target_percentage__isnull=False)))
        summary["assigned_assessments"] = profiles.count()

        def rows(page):
            evidence = {r.assessment_id: r for r in results.filter(assessment_id__in=[p.assessment_id for p in page]).select_related("attempt")}
            return [{**profile_data(p), "result": result_data(evidence[p.assessment_id], p.target_percentage)
                     if p.assessment_id in evidence else None} for p in page]
        response = self.paginate(profiles.select_related("assessment__subject", "assessment__group"), request, rows)
        response.data["summary"] = summary
        response.data["subjects"] = list(eligible_profiles(candidate).order_by("assessment__subject__name", "assessment__subject_id")
            .values(subject_id=F("assessment__subject_id"), subject__name=F("assessment__subject__name")).distinct()[:500])
        return response


class StudentTopics(StudentView):
    def get(self, request, profile_id):
        candidate = self.candidate(request)
        profiles = eligible_profiles(candidate)
        get_object_or_404(profiles, pk=profile_id)
        results = released_results(candidate.institution, profiles.filter(pk=profile_id), candidate=candidate)
        return self.paginate(topic_evidence(results, candidate.institution), request)
