from django.db.models import Avg, Count, Exists, F, OuterRef, Q, Sum, CharField
from django.db.models.functions import Cast
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from assessments.models import Assessment
from attempts.models import AnswerSelection, Attempt
from institutions.entitlements import require_capability
from tenants.querysets import resolve_institution_context
from results.models import ResultQuestion

from .models import IncidentReview, RegradeRequest
from .services import (STAFF, scoped_results, scoped_attempts, signal_events, request_regrade,
                       decide_regrade, review_incident)


class Reason(serializers.Serializer):
    reason = serializers.CharField(max_length=1000)


class Decision(serializers.Serializer):
    decision = serializers.ChoiceField(choices=("applied", "rejected"))
    note = serializers.CharField(max_length=1000)


class IncidentDecision(serializers.Serializer):
    state = serializers.ChoiceField(choices=IncidentReview.State.choices)
    note = serializers.CharField(max_length=1000)


class ExamFilters(serializers.Serializer):
    group = serializers.IntegerField(min_value=1, required=False)
    subject = serializers.IntegerField(min_value=1, required=False)
    search = serializers.CharField(max_length=100, required=False, allow_blank=True)


class PrivateView(APIView):
    permission_classes = (IsAuthenticated,)
    capability = "advanced_assessment"
    roles = STAFF

    def institution(self):
        institution = resolve_institution_context(self.request, self.roles)
        require_capability(institution, self.capability)
        return institution

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        return response

    def paginate(self, queryset, request, transform=lambda rows: list(rows)):
        pager = PageNumberPagination()
        pager.page_size = 25
        page = pager.paginate_queryset(queryset, request, view=self)
        return pager.get_paginated_response(transform(page))

    def assessment(self, institution, pk):
        return get_object_or_404(Assessment, pk=pk, institution=institution, subject__institution=institution)


class Exams(PrivateView):
    def get(self, request):
        institution = self.institution()
        filters = ExamFilters(data=request.query_params)
        filters.is_valid(raise_exception=True)
        data = filters.validated_data
        exams = Assessment.objects.filter(institution=institution, subject__institution=institution)
        if "group" in data:
            exams = exams.filter(group_id=data["group"], group__institution=institution)
        if "subject" in data:
            exams = exams.filter(subject_id=data["subject"])
        if data.get("search"):
            exams = exams.filter(title__icontains=data["search"])
        response = self.paginate(exams.order_by("-pk").values("id", "title", "subject__name"), request)
        from groups.models import Group
        from subjects.models import Subject
        response.data["groups"] = list(Group.objects.filter(institution=institution).order_by("name", "pk").values("id", "name")[:500])
        response.data["subjects"] = list(Subject.objects.filter(institution=institution).order_by("name", "pk").values("id", "name")[:500])
        return response


def question_metrics(rows):
    return rows.annotate(
        exposures=Count("pk"),
        correct=Count("pk", filter=Q(status=ResultQuestion.Status.CORRECT)),
        incorrect=Count("pk", filter=Q(status=ResultQuestion.Status.INCORRECT)),
        unanswered=Count("pk", filter=Q(status=ResultQuestion.Status.UNANSWERED)),
        invalid=Count("pk", filter=Q(status=ResultQuestion.Status.INVALID)),
        marks=Sum("marks_obtained"), available=Sum("marks_available"),
    )


class Analytics(PrivateView):
    def get(self, request, exam_id):
        institution = self.institution()
        exam = self.assessment(institution, exam_id)
        results = scoped_results(institution).filter(assessment=exam, attempt__status__in=("submitted", "expired"))
        rows = ResultQuestion.objects.filter(result__in=results,
            attempt_question__attempt_id=F("result__attempt_id"), attempt_question__question__institution=institution,
            attempt_question__question__subject_id=exam.subject_id)
        kind = request.query_params.get("kind", "questions")
        if kind == "learners":
            return self.paginate(results.order_by("candidate_id", "attempt__attempt_number", "pk").values(
                "id", "candidate__candidate_id", "candidate__first_name", "candidate__last_name",
                "attempt__attempt_number", "marks_obtained", "total_marks", "percentage", "grade", "status"), request)
        if kind == "topics":
            grouped = question_metrics(rows.order_by().values("attempt_question__question__topic_id",
                            "attempt_question__question__topic__name")).order_by("attempt_question__question__topic_id")
        elif kind == "questions":
            grouped = question_metrics(rows.order_by().values("attempt_question__question_id",
                "attempt_question__question__text")).order_by("attempt_question__question_id")
        else:
            raise serializers.ValidationError("Choose questions, topics or learners.")

        def metrics(page):
            if kind != "questions":
                return list(page)
            ids = [row["attempt_question__question_id"] for row in page]
            # Multiple-select selections are counted individually, not as exclusive percentages.
            selections = AnswerSelection.objects.filter(
                answer__attempt_id__in=results.values("attempt_id"),
                answer__question_id__in=ids, answer__question__institution=institution,
                option__question_id=F("answer__question_id"),
                answer__question__attempt_links__attempt_id=F("answer__attempt_id"),
            ).order_by().values("answer__question_id", "option_id").annotate(count=Count("pk", distinct=True))
            counts = {}
            for selection in selections:
                counts.setdefault(selection["answer__question_id"], []).append(
                    {"option": selection["option_id"], "count": selection["count"]})
            return [{**row, "selections": counts.get(row["attempt_question__question_id"], [])} for row in page]

        response = self.paginate(grouped, request, metrics)
        response.data["summary"] = results.aggregate(marked_attempts=Count("pk"),
            distinct_learners=Count("candidate_id", distinct=True), passed=Count("pk", filter=Q(passed=True)),
            mean_percentage=Avg("percentage"))
        return response


def case_data(case, actor):
    return {"id": case.pk, "result": case.result_id, "state": case.state, "reason": case.reason,
            "decision_note": case.decision_note, "before": case.before, "after": case.after,
            "requested_by_self": case.requested_by_id == actor.pk, "requested_by": case.requested_by_id,
            "reviewed_by": case.reviewed_by_id, "created_at": case.created_at, "reviewed_at": case.reviewed_at}


class Regrades(PrivateView):
    def get(self, request, exam_id):
        institution = self.institution()
        exam = self.assessment(institution, exam_id)
        cases = RegradeRequest.objects.filter(result__in=scoped_results(institution).filter(assessment=exam))
        return self.paginate(cases, request, lambda page: [case_data(case, request.user) for case in page])


class RequestRegrade(PrivateView):
    def post(self, request, result_id):
        institution = self.institution()
        serializer = Reason(data=request.data)
        serializer.is_valid(raise_exception=True)
        case = request_regrade(institution, request.user, result_id, serializer.validated_data["reason"])
        return Response(case_data(case, request.user), status=201)


class DecideRegrade(PrivateView):
    roles = {"institution_admin"}

    def post(self, request, case_id):
        institution = self.institution()
        serializer = Decision(data=request.data)
        serializer.is_valid(raise_exception=True)
        case = decide_regrade(institution, request.user, case_id, **serializer.validated_data)
        return Response(case_data(case, request.user))


class Incidents(PrivateView):
    capability = "advanced_integrity"

    def get(self, request):
        institution = self.institution()
        attempts = scoped_attempts(institution).annotate(resource=Cast("pk", CharField())).filter(
            Exists(signal_events(institution).filter(resource_id=OuterRef("resource"))))
        status = request.query_params.get("state", "all")
        if status == "open":
            attempts = attempts.filter(incident_review__isnull=True)
        elif status == "reviewed":
            attempts = attempts.filter(incident_review__isnull=False)
        elif status != "all":
            raise serializers.ValidationError("Choose all, open or reviewed.")

        def data(page):
            counts = {}
            for row in signal_events(institution).filter(resource_id__in=[str(a.pk) for a in page]).order_by().values(
                    "resource_id", "event_type").annotate(count=Count("pk")):
                counts.setdefault(row["resource_id"], {})[row["event_type"]] = row["count"]
            rows = []
            for attempt in page:
                review = getattr(attempt, "incident_review", None)
                rows.append({"id": attempt.pk, "assessment": attempt.assessment.title, "candidate_id": attempt.candidate.candidate_id,
                             "attempt_status": attempt.status, "attempt_number": attempt.attempt_number,
                             "signals": counts.get(str(attempt.pk), {}), "state": review.state if review else "open",
                             "review": {"note": review.note, "signals": review.signals, "reviewed_by": review.reviewed_by_id,
                                        "reviewed_at": review.reviewed_at} if review else None})
            return rows
        return self.paginate(attempts.select_related("assessment", "candidate", "incident_review").order_by("-pk"), request, data)


class ReviewIncident(PrivateView):
    capability = "advanced_integrity"

    def post(self, request, attempt_id):
        institution = self.institution()
        serializer = IncidentDecision(data=request.data)
        serializer.is_valid(raise_exception=True)
        review = review_incident(institution, request.user, attempt_id, **serializer.validated_data)
        return Response({"id": review.pk, "state": review.state}, status=201)
