from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.exceptions import NotFound

from institutions.academic_models import AcademicPeriod
from institutions.entitlements import capability_decision, require_capability
from tenants.querysets import resolve_institution_context
from groups.models import Group

from .models import ReportCard
from .services import available_results, create_card, enrolments_for_period, result_row, source_results_visible, transition_card


class CreateCardInput(serializers.Serializer):
    period = serializers.IntegerField(min_value=1)
    enrolment = serializers.IntegerField(min_value=1)
    result_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1, max_length=100)
    remark = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")

    def validate_result_ids(self, value):
        if len(set(value)) != len(value):
            raise serializers.ValidationError("Duplicate results are not permitted.")
        return value


class Filters(serializers.Serializer):
    period = serializers.IntegerField(min_value=1, required=False)
    group = serializers.IntegerField(min_value=1, required=False)
    enrolment = serializers.IntegerField(min_value=1, required=False)
    page = serializers.IntegerField(min_value=1, max_value=10000, default=1)
    search = serializers.CharField(max_length=100, required=False, allow_blank=True)


def card_data(card):
    return {"id": card.pk, "revision": card.revision, "state": card.state,
            "created_at": card.created_at, "published_at": card.published_at,
            "withdrawn_at": card.withdrawn_at, "snapshot": card.snapshot}


class PrivateView(APIView):
    permission_classes = (IsAuthenticated,)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        return response


class StaffView(PrivateView):
    def institution(self):
        institution = resolve_institution_context(self.request, {"institution_admin"})
        require_capability(institution, "report_cards")
        return institution


class ReportOptions(StaffView):
    def get(self, request):
        institution = self.institution()
        filters = Filters(data=request.query_params)
        filters.is_valid(raise_exception=True)
        data = filters.validated_data
        periods = AcademicPeriod.objects.filter(institution=institution).select_related("session")
        options = {"periods": [{"id": p.pk, "name": p.name, "session": p.session.name} for p in periods],
                   "groups": list(Group.objects.filter(institution=institution).order_by("name", "pk").values("id", "name")),
                   "learners": [], "has_more": False}
        if not data.get("period") or not data.get("group"):
            return Response(options)
        period = get_object_or_404(periods, pk=data["period"])
        get_object_or_404(Group, institution=institution, pk=data["group"])
        rows = enrolments_for_period(institution, period).filter(group_id=data["group"]).select_related("candidate")
        if data.get("search"):
            term = data["search"]
            rows = rows.filter(Q(candidate__first_name__icontains=term) | Q(candidate__last_name__icontains=term) | Q(candidate__candidate_id__icontains=term))
        start = (data["page"] - 1) * 50
        learners = list(rows.order_by("candidate__last_name", "candidate__first_name", "pk")[start:start + 51])
        options["learners"] = [{"id": e.pk, "name": f"{e.candidate.first_name} {e.candidate.last_name}", "candidate_id": e.candidate.candidate_id, "start": e.start_date} for e in learners[:50]]
        options["has_more"] = len(learners) > 50
        return Response(options)


class ReportCards(StaffView):
    def get(self, request):
        institution = self.institution()
        filters = Filters(data=request.query_params)
        filters.is_valid(raise_exception=True)
        data = filters.validated_data
        if not data.get("period") or not data.get("enrolment"):
            return Response({"results": [], "cards": []})
        period = get_object_or_404(AcademicPeriod, institution=institution, pk=data["period"])
        enrolment = get_object_or_404(enrolments_for_period(institution, period), pk=data["enrolment"])
        results = [result_row(r) for r in available_results(institution, enrolment, period)[:501]]
        return Response({"results": results[:500], "results_truncated": len(results) > 500,
            "cards": [card_data(c) for c in ReportCard.objects.filter(institution=institution, period=period, enrolment=enrolment)[:50]]})

    def post(self, request):
        institution = self.institution()
        serializer = CreateCardInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        period = get_object_or_404(AcademicPeriod, institution=institution, pk=data["period"])
        enrolment = get_object_or_404(enrolments_for_period(institution, period), pk=data["enrolment"])
        card = create_card(institution, enrolment, period, data["result_ids"], data["remark"], request.user)
        return Response(card_data(card), status=201)


class ReportCardAction(StaffView):
    def post(self, request, card_id, action):
        return Response(card_data(transition_card(self.institution(), card_id, request.user, action)))


class MyReportCards(PrivateView):
    def get(self, request):
        # No workspace selector: only the authenticated learner's active profiles.
        queryset = ReportCard.objects.filter(state="published", institution__is_active=True,
            enrolment__candidate__user=request.user, enrolment__candidate__status="active",
            enrolment__institution=F("institution"), enrolment__candidate__institution=F("institution"),
        ).select_related("institution", "enrolment__candidate")
        output = []
        decisions = {}
        for card in queryset[:100]:
            if card.institution_id not in decisions:
                decisions[card.institution_id] = capability_decision(card.institution, "report_cards")["allowed"]
            if decisions[card.institution_id] and source_results_visible(card):
                output.append(card_data(card))
        return Response(output)
