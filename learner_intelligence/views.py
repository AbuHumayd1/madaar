from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from academic_records.views import PrivateView
from audit.models import AuditEvent
from audit.services import record_event
from candidates.models import Candidate
from candidates.views import resolve_portal_candidate
from institutions.entitlements import capability_decision, require_capability
from institutions.models import Institution
from tenants.querysets import resolve_institution_context

from .models import SupportAction
from .services import pulse


def access(institution, capability):
    return bool(institution.is_active and capability_decision(institution, capability)["allowed"])


def institution_for(request):
    institution = resolve_institution_context(request, {"institution_admin"})
    require_capability(institution, "learner_intelligence")
    return institution


def my_candidate(request):
    candidate = resolve_portal_candidate(request.user)
    require_capability(candidate.institution, "learner_intelligence")
    return candidate


def candidates(institution):
    return Candidate.objects.filter(institution=institution, status="active")


def actions(candidate):
    return SupportAction.objects.filter(candidate=candidate, institution_id=candidate.institution_id,
                                       candidate__institution_id=F("institution_id"))


def action_data(action):
    return {"id": action.pk, "title": action.title, "instructions": action.instructions,
            "due_date": action.due_date, "state": action.state, "updated_at": action.updated_at}


def detail(candidate):
    can_plan = access(candidate.institution, "intervention")
    active = actions(candidate).filter(state__in=("assigned", "submitted"))
    history = actions(candidate).filter(state__in=("completed", "cancelled"))
    return {"learner": f"{candidate.first_name} {candidate.last_name}", "institution": candidate.institution.name,
            "evidence": pulse(candidate), "can_plan": can_plan,
            "actions": [action_data(a) for a in active[:30]] + [action_data(a) for a in history[:20]] if can_plan else []}


class Search(serializers.Serializer):
    search = serializers.CharField(max_length=100, required=False, allow_blank=True)
    page = serializers.IntegerField(min_value=1, max_value=10000, default=1)


class StaffLearners(PrivateView):
    def get(self, request):
        institution = institution_for(request)
        params = Search(data=request.query_params)
        params.is_valid(raise_exception=True)
        data = params.validated_data
        qs = candidates(institution)
        if data.get("search"):
            term = data["search"]
            qs = qs.filter(Q(first_name__icontains=term) | Q(last_name__icontains=term) | Q(candidate_id__icontains=term))
        start = (data["page"]-1)*25
        rows = list(qs.order_by("last_name", "first_name", "pk")[start:start+26])
        return Response({"items": [{"id": c.pk, "name": f"{c.first_name} {c.last_name}", "candidate_id": c.candidate_id} for c in rows[:25]],
                         "has_more": len(rows)>25})


class StaffDetail(PrivateView):
    def get(self, request, candidate_id):
        return Response(detail(get_object_or_404(candidates(institution_for(request)), pk=candidate_id)))


class StudentAccess(PrivateView):
    def get(self, request):
        # Use the same fail-closed identity resolution as the candidate portal.
        candidate = resolve_portal_candidate(request.user)
        return Response({"allowed": access(candidate.institution, "learner_intelligence")})


class StudentDetail(PrivateView):
    def get(self, request):
        return Response(detail(my_candidate(request)))


class NewAction(serializers.Serializer):
    title = serializers.CharField(max_length=160)
    instructions = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")
    due_date = serializers.DateField(required=False, allow_null=True, default=None)

    def validate_due_date(self, value):
        if value and value < timezone.localdate():
            raise serializers.ValidationError("Choose today or a future date.")
        return value


def audit(action, actor, transition):
    record_event(institution=action.institution, actor=actor, event_type=AuditEvent.Type.INSTITUTION_CORE_CHANGED,
                 resource=action, metadata={"action": transition})


class StaffAssign(PrivateView):
    @transaction.atomic
    def post(self, request, candidate_id):
        institution = institution_for(request)
        require_capability(institution, "intervention")
        candidate = get_object_or_404(candidates(institution).select_for_update(), pk=candidate_id)
        data = NewAction(data=request.data)
        data.is_valid(raise_exception=True)
        open_actions = actions(candidate).filter(state__in=("assigned", "submitted"))
        if open_actions.filter(title__iexact=data.validated_data["title"]).exists():
            raise ValidationError("This learner already has an open action with that name.")
        if open_actions.count() >= 30:
            raise ValidationError("Resolve an existing action before assigning more.")
        action = SupportAction.objects.create(institution=institution, candidate=candidate, created_by=request.user, **data.validated_data)
        audit(action, request.user, "support_assigned")
        return Response(action_data(action), status=201)


class Transition(serializers.Serializer):
    state = serializers.ChoiceField(choices=SupportAction.State.choices)
    expected_state = serializers.ChoiceField(choices=SupportAction.State.choices)


def transition(request, candidate, action_id, staff):
    require_capability(candidate.institution, "intervention")
    data = Transition(data=request.data)
    data.is_valid(raise_exception=True)
    action = get_object_or_404(actions(candidate).select_for_update(), pk=action_id)
    current = action.state
    requested = data.validated_data["state"]
    allowed = {("submitted", "completed"), ("submitted", "assigned"), ("assigned", "cancelled"), ("submitted", "cancelled")} if staff else {("assigned", "submitted")}
    if current != data.validated_data["expected_state"] or (current, requested) not in allowed:
        return Response({"detail": "This action has changed or the transition is not available."}, status=409)
    action.state = requested
    action.save(update_fields=["state", "updated_at"])
    audit(action, request.user, "support_" + requested)
    return Response(action_data(action))


class StaffTransition(PrivateView):
    @transaction.atomic
    def post(self, request, candidate_id, action_id):
        candidate = get_object_or_404(candidates(institution_for(request)), pk=candidate_id)
        return transition(request, candidate, action_id, True)


class StudentTransition(PrivateView):
    @transaction.atomic
    def post(self, request, action_id):
        return transition(request, my_candidate(request), action_id, False)
