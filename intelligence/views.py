from django.db.models import Count, Q
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from candidates.models import Candidate
from institutions.workspace_access import WorkspaceAccessMixin
from results.models import Result, ResultQuestion
from results.services import mark_attempt
from . import analytics, grading, integrity
from .access import APPROVE_ROLES, OVERSIGHT_ROLES, Viewer
from .models import GradingAdjustment, IntegrityIncident

PAGE_SIZE = 25


class ProposalSerializer(serializers.Serializer):
    question = serializers.IntegerField(min_value=1)
    kind = serializers.ChoiceField(choices=GradingAdjustment.Kind.choices)
    option_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False, max_length=20)
    attempt = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    marks = serializers.DecimalField(max_digits=7, decimal_places=2, required=False, allow_null=True)
    reason = serializers.CharField(max_length=500, min_length=5)


class NoteSerializer(serializers.Serializer):
    note = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class IncidentSerializer(serializers.Serializer):
    attempt = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    category = serializers.ChoiceField(choices=IntegrityIncident.Category.choices)
    severity = serializers.ChoiceField(choices=IntegrityIncident.Severity.choices, default="medium")
    summary = serializers.CharField(max_length=300, min_length=5)


class IncidentUpdateSerializer(serializers.Serializer):
    note = serializers.CharField(max_length=2000, min_length=3)
    status = serializers.ChoiceField(choices=IntegrityIncident.Status.choices, required=False)
    severity = serializers.ChoiceField(choices=IntegrityIncident.Severity.choices, required=False)


def validated(serializer_class, request):
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def display_name(user):
    if user is None:
        return None
    return (user.get_full_name() if hasattr(user, "get_full_name") else "") or getattr(user, "email", None) or str(user)


class InsightView(WorkspaceAccessMixin, APIView):
    """Private, tenant-resolved responses; writes are throttled."""

    def get_throttles(self):
        if self.request.method == "POST":
            self.throttle_scope = "insight_write"
            return [ScopedRateThrottle()]
        return super().get_throttles()

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        return response

    def answer(self, viewer, data, status=200):
        # The client rejects a response that belongs to another workspace.
        return Response({"institution": viewer.institution.pk, **data}, status=status)

    def page(self, request, queryset):
        pager = PageNumberPagination()
        pager.page_size = PAGE_SIZE
        return pager.paginate_queryset(queryset, request, view=self), pager.page.paginator.count


class AssessmentListView(InsightView):
    def get(self, request):
        viewer = Viewer(request)
        queryset = viewer.assessments().select_related("subject", "group").annotate(
            marked=Count("results__candidate_id", distinct=True),
        ).order_by("-created_at", "-pk")
        search = request.query_params.get("search", "").strip()[:200]
        if search:
            queryset = queryset.filter(Q(title__icontains=search) | Q(subject__name__icontains=search))
        rows, count = self.page(request, queryset)
        return self.answer(viewer, {"count": count, "results": [{
            "id": a.pk, "title": a.title, "subject": a.subject.name, "class": a.group.name if a.group else None,
            "status": a.status, "participants": a.marked,
        } for a in rows]})


class AssessmentInsightView(InsightView):
    def get(self, request, assessment_pk):
        viewer = Viewer(request)
        assessment = viewer.assessment(assessment_pk)
        results = analytics.latest_results(viewer.assessments().filter(pk=assessment.pk))
        summary = analytics.score_summary(results)
        questions = analytics.question_analysis(assessment, results, include_key=viewer.sees_answer_key)
        gaps = analytics.learning_gaps(ResultQuestion.objects.filter(result__in=results))
        unmarked = grading.unmarked_attempts(assessment).count()
        return self.answer(viewer, {
            "assessment": {"id": assessment.pk, "title": assessment.title, "subject": assessment.subject.name,
                           "class": assessment.group.name if assessment.group else None},
            "permissions": {"oversight": viewer.oversight, "approve": viewer.can_approve,
                            "answer_key": viewer.sees_answer_key},
            "summary": summary, "questions": questions, "gaps": gaps, "unmarked": unmarked,
            "minimum_sample": analytics.MINIMUM_SAMPLE,
            "insights": analytics.insights(summary, questions, gaps, unmarked),
        })


class CohortView(InsightView):
    def get(self, request):
        viewer = Viewer(request)
        results = analytics.latest_results(viewer.assessments())
        return self.answer(viewer, {
            "summary": analytics.score_summary(results),
            "subjects": analytics.cohort_breakdown(results, "assessment__subject_id", "assessment__subject__name"),
            "classes": analytics.cohort_breakdown(results, "assessment__group_id", "assessment__group__name"),
            "gaps": analytics.learning_gaps(ResultQuestion.objects.filter(result__in=results)),
        })


def visible_learners(viewer):
    queryset = Candidate.objects.filter(institution=viewer.institution)
    restriction = viewer.learner_filter()
    return queryset if restriction is None else queryset.filter(pk__in=restriction)


class LearnerListView(InsightView):
    def get(self, request):
        viewer = Viewer(request)
        queryset = visible_learners(viewer).order_by("first_name", "last_name", "pk")
        search = request.query_params.get("search", "").strip()[:200]
        if search:
            queryset = queryset.filter(Q(first_name__icontains=search) | Q(last_name__icontains=search)
                                       | Q(candidate_id__icontains=search))
        rows, count = self.page(request, queryset)
        return self.answer(viewer, {"count": count, "results": [{
            "id": c.pk, "name": f"{c.first_name} {c.last_name}".strip(), "candidate_id": c.candidate_id,
        } for c in rows]})


class LearnerInsightView(InsightView):
    def get(self, request, candidate_pk):
        viewer = Viewer(request)
        candidate = visible_learners(viewer).filter(pk=candidate_pk).first()
        if candidate is None:
            raise NotFound()
        results = analytics.latest_results(viewer.assessments()).filter(candidate=candidate)
        history = list(results.select_related("assessment", "assessment__subject", "attempt").order_by("attempt__submitted_at", "pk"))
        return self.answer(viewer, {
            "learner": {"id": candidate.pk, "name": f"{candidate.first_name} {candidate.last_name}".strip(),
                        "candidate_id": candidate.candidate_id},
            "summary": analytics.score_summary(results),
            "history": [{"assessment": r.assessment_id, "title": r.assessment.title,
                         "subject": r.assessment.subject.name, "percentage": float(r.percentage),
                         "grade": r.grade, "passed": r.passed, "submitted_at": r.attempt.submitted_at} for r in history],
            "gaps": analytics.learning_gaps(ResultQuestion.objects.filter(result__in=results)),
        })


def adjustment_data(item, viewer):
    return {
        "id": item.pk, "question": item.question_id, "attempt": item.attempt_id, "kind": item.kind,
        "option_ids": item.option_ids if viewer.sees_answer_key else [],
        "marks": None if item.marks is None else str(item.marks), "reason": item.reason, "status": item.status,
        "proposed_by": display_name(item.proposed_by), "mine": item.proposed_by_id == viewer.user.pk,
        "decided_by": display_name(item.decided_by), "decision_note": item.decision_note,
        "created_at": item.created_at, "changed": item.revision_count,
    }


class GradingView(InsightView):
    workspace_module = "preparation"

    def get_workspace(self, request, assessment_pk):
        viewer = Viewer(request)
        viewer.require(OVERSIGHT_ROLES)
        return viewer, viewer.assessment(assessment_pk)


class GradingOverviewView(GradingView):
    workspace_module = None

    def get(self, request, assessment_pk):
        viewer, assessment = self.get_workspace(request, assessment_pk)
        adjustments = assessment.grading_adjustments.select_related("proposed_by", "decided_by").annotate(
            revision_count=Count("revisions"))
        pending_jobs = grading.unmarked_attempts(assessment).select_related("candidate", "grading_job")[:100]
        rows = []
        for attempt in pending_jobs:
            job = getattr(attempt, "grading_job", None)
            rows.append({"attempt": attempt.pk, "candidate_id": attempt.candidate.candidate_id,
                         "name": f"{attempt.candidate.first_name} {attempt.candidate.last_name}".strip(),
                         "state": job.state if job else "not_queued"})
        return self.answer(viewer, {
            "unmarked_count": grading.unmarked_attempts(assessment).count(), "unmarked": rows,
            "adjustments": [adjustment_data(item, viewer) for item in adjustments[:100]],
        })


class MarkMissingView(GradingView):
    def post(self, request, assessment_pk):
        viewer, assessment = self.get_workspace(request, assessment_pk)
        ids = list(grading.unmarked_attempts(assessment).order_by("pk").values_list("pk", flat=True)[:100])
        marked = failed = 0
        for attempt_id in ids:
            try:
                mark_attempt(attempt_id, actor=viewer.user)
                marked += 1
            except Exception:  # one corrupt attempt must not block the rest
                failed += 1
        return self.answer(viewer, {"marked": marked, "failed": failed,
                                    "remaining": grading.unmarked_attempts(assessment).count()})


class ProposalView(GradingView):
    def post(self, request, assessment_pk):
        viewer, assessment = self.get_workspace(request, assessment_pk)
        if not viewer.sees_answer_key:
            raise PermissionDenied("Answer keys are managed by the platform team in this workspace.")
        item = grading.propose(viewer, assessment, validated(ProposalSerializer, request))
        return self.answer(viewer, {"id": item.pk, "status": item.status}, 201)


class DecisionView(GradingView):
    def post(self, request, assessment_pk, pk, action):
        viewer, assessment = self.get_workspace(request, assessment_pk)
        viewer.require(APPROVE_ROLES)
        note = validated(NoteSerializer, request)["note"]
        if action == "preview":
            item = assessment.grading_adjustments.filter(pk=pk).first()
            if item is None:
                raise NotFound()
            return self.answer(viewer, grading.preview(viewer, assessment, item))
        if action in ("approve", "reject"):
            item, remarked, changed = grading.decide(viewer, assessment, pk, approve=action == "approve", note=note)
        elif action == "revert":
            if len(note.strip()) < 5:
                raise ValidationError({"note": "Explain why this correction is being reverted."})
            item, remarked, changed = grading.revert(viewer, assessment, pk, note=note)
        else:
            raise NotFound()
        return self.answer(viewer, {"id": item.pk, "status": item.status, "remarked": remarked, "changed": changed})


def incident_data(incident):
    return {
        "id": incident.pk, "attempt": incident.attempt_id, "category": incident.category,
        "severity": incident.severity, "status": incident.status, "summary": incident.summary,
        "opened_by": display_name(incident.opened_by), "created_at": incident.created_at,
        "candidate_id": incident.attempt.candidate.candidate_id if incident.attempt else None,
        "entries": [{"note": e.note, "from_status": e.from_status, "to_status": e.to_status,
                     "author": display_name(e.author), "created_at": e.created_at} for e in incident.entries.all()],
    }


class IntegrityView(InsightView):
    def get_workspace(self, request, assessment_pk):
        viewer = Viewer(request)
        viewer.require(OVERSIGHT_ROLES)
        return viewer, viewer.assessment(assessment_pk)

    def get(self, request, assessment_pk):
        viewer, assessment = self.get_workspace(request, assessment_pk)
        incidents = assessment.integrity_incidents.select_related("opened_by", "attempt__candidate").prefetch_related("entries__author")
        return self.answer(viewer, {**integrity.monitor(assessment),
                                    "incidents": [incident_data(i) for i in incidents[:100]]})

    def post(self, request, assessment_pk):
        viewer, assessment = self.get_workspace(request, assessment_pk)
        item = integrity.open_incident(viewer, assessment, validated(IncidentSerializer, request))
        return self.answer(viewer, {"id": item.pk, "status": item.status}, 201)


class IncidentView(IntegrityView):
    http_method_names = ["post", "options"]

    def post(self, request, assessment_pk, pk):
        viewer, assessment = self.get_workspace(request, assessment_pk)
        item = integrity.update_incident(viewer, assessment, pk, validated(IncidentUpdateSerializer, request))
        return self.answer(viewer, {"id": item.pk, "status": item.status})
