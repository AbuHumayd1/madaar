import hashlib
import secrets
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.response import Response

from accounts.models import User
from accounts.registration import RegistrationSerializer
from academic_operations.models import AttendanceRecord
from academic_records.models import ReportCard
from academic_records.services import result_row, source_results_visible
from academic_records.views import PrivateView, card_data
from audit.models import AuditEvent
from audit.services import record_event
from candidates.models import Candidate
from institutions.academic_models import Enrolment, TeachingAssignment
from institutions.entitlements import capability_decision, require_capability
from institutions.models import Institution
from results.models import Result
from results.views import _candidate_visible
from tenants.querysets import can_manage_institution, resolve_institution_context

from .models import GuardianLink, GuardianMessage


def allowed(institution, capability="parent_portal"):
    return institution.is_active and capability_decision(institution, capability)["allowed"]


def active_links():
    return GuardianLink.objects.filter(
        revoked_at__isnull=True, accepted_at__isnull=False, guardian__is_active=True,
        institution__is_active=True, candidate__status="active", candidate__institution=F("institution"),
    ).select_related("institution", "candidate", "guardian")


def link_row(link, *, staff=False, show_email=True):
    row = {"id": link.pk, "learner": f"{link.candidate.first_name} {link.candidate.last_name}",
           "candidate_id": link.candidate.candidate_id, "institution": link.institution.name}
    if staff:
        row.update(state=("revoked" if link.revoked_at else "active" if link.accepted_at
                   else "expired" if link.expires_at <= timezone.now() else "pending"))
        if show_email:
            row["email"] = link.email
    return row


def audit(link, actor, action):
    record_event(institution=link.institution, actor=actor,
                 event_type=AuditEvent.Type.INSTITUTION_CORE_CHANGED, resource=link,
                 metadata={"action": action})


def staff_institution(request, *, admin=False):
    institution = resolve_institution_context(request, {"institution_admin"} if admin else {"institution_admin", "teacher"})
    require_capability(institution, "parent_portal")
    return institution


def teacher_scope(user, institution):
    today = timezone.localdate()
    assignments = TeachingAssignment.objects.filter(institution=institution, teacher__user=user,
        teacher__institution=institution, teacher__role="teacher", teacher__is_active=True,
        is_active=True, group__is_active=True, session__status="active",
        session__start_date__lte=today, session__end_date__gte=today,
    ).filter(Q(period__isnull=True) | Q(period__start_date__lte=today, period__end_date__gte=today))
    enrolments = Enrolment.objects.filter(institution=institution, candidate__institution=institution,
        status="active", start_date__lte=today).filter(Q(end_date__isnull=True) | Q(end_date__gte=today))
    # Match group AND session AND period, not just a broad class membership.
    from django.db.models import Exists, OuterRef
    scoped = assignments.filter(group_id=OuterRef("group_id"), session_id=OuterRef("session_id")).filter(
        Q(period__isnull=True) | Q(period_id=OuterRef("period_id")))
    return enrolments.filter(Exists(scoped)).values("candidate_id")


def staff_links(request, institution):
    if can_manage_institution(request.user, institution.pk, {"institution_admin"}):
        return GuardianLink.objects.filter(institution=institution, candidate__institution=institution).select_related("candidate", "institution")
    return active_links().filter(institution=institution, candidate_id__in=teacher_scope(request.user, institution))


def guardian_links(user):
    return active_links().filter(guardian=user)


def guardian_link(user, pk):
    link = get_object_or_404(guardian_links(user), pk=pk)
    if not allowed(link.institution):
        raise NotFound()
    return link


class PageInput(serializers.Serializer):
    page = serializers.IntegerField(min_value=1, max_value=10000, default=1)
    search = serializers.CharField(max_length=100, allow_blank=True, required=False)


class InviteInput(serializers.Serializer):
    candidate = serializers.IntegerField(min_value=1)
    email = serializers.EmailField(max_length=254)


class StaffLinks(PrivateView):
    def get(self, request):
        institution = staff_institution(request)
        query = PageInput(data=request.query_params)
        query.is_valid(raise_exception=True)
        rows = staff_links(request, institution)
        search = query.validated_data.get("search", "")
        if search:
            rows = rows.filter(Q(candidate__candidate_id__icontains=search) | Q(candidate__first_name__icontains=search)
                               | Q(candidate__last_name__icontains=search) | Q(email__icontains=search))
        start = (query.validated_data["page"] - 1) * 50
        items = list(rows[start:start+51])
        can_manage = can_manage_institution(request.user, institution.pk, {"institution_admin"})
        return Response({"items": [link_row(x, staff=True, show_email=can_manage) for x in items[:50]], "has_more": len(items)>50,
                         "can_manage": can_manage})

    @transaction.atomic
    def post(self, request):
        institution = staff_institution(request, admin=True)
        institution = Institution.objects.select_for_update().get(pk=institution.pk)
        require_capability(institution, "parent_portal")
        if not can_manage_institution(request.user, institution.pk, {"institution_admin"}):
            raise PermissionDenied()
        form = InviteInput(data=request.data)
        form.is_valid(raise_exception=True)
        candidate = get_object_or_404(Candidate, institution=institution, status="active", pk=form.validated_data["candidate"])
        email = form.validated_data["email"].casefold()
        if candidate.user_id and candidate.user.email.casefold() == email:
            raise ValidationError("A learner cannot be their own guardian.")
        current = GuardianLink.objects.filter(candidate=candidate, email=email, revoked_at__isnull=True)
        if current.exists():
            raise ValidationError("An invitation or link already exists. Revoke it before issuing another.")
        token = secrets.token_urlsafe(32)
        link = GuardianLink.objects.create(institution=institution, candidate=candidate, email=email,
            token_hash=hashlib.sha256(token.encode()).hexdigest(), expires_at=timezone.now()+timedelta(hours=48),
            created_by=request.user)
        audit(link, request.user, "guardian_invited")
        return Response({**link_row(link, staff=True), "code": token, "expires_at": link.expires_at}, status=201)


class LearnerOptions(PrivateView):
    def get(self, request):
        institution = staff_institution(request, admin=True)
        query = PageInput(data=request.query_params)
        query.is_valid(raise_exception=True)
        rows = Candidate.objects.filter(institution=institution, status="active").order_by("last_name", "first_name", "pk")
        search = query.validated_data.get("search", "")
        if search:
            rows = rows.filter(Q(candidate_id__icontains=search) | Q(first_name__icontains=search) | Q(last_name__icontains=search))
        start = (query.validated_data["page"] - 1) * 50
        items = list(rows[start:start+51])
        return Response({"items": [{"id": x.pk, "name": f"{x.first_name} {x.last_name}", "candidate_id": x.candidate_id} for x in items[:50]],
                         "has_more": len(items)>50})


class Revoke(PrivateView):
    @transaction.atomic
    def post(self, request, pk):
        institution = staff_institution(request, admin=True)
        link = get_object_or_404(GuardianLink.objects.select_for_update(), institution=institution, candidate__institution=institution, pk=pk)
        if link.revoked_at is None:
            link.revoked_at = timezone.now()
            link.save(update_fields=["revoked_at"])
            audit(link, request.user, "guardian_revoked")
        return Response(link_row(link, staff=True))


class ClaimInput(serializers.Serializer):
    code = serializers.CharField(max_length=64, trim_whitespace=True, write_only=True)
    email = serializers.EmailField(max_length=254)
    first_name = serializers.CharField(max_length=150, required=False)
    last_name = serializers.CharField(max_length=150, required=False)
    password = serializers.CharField(max_length=128, trim_whitespace=False, required=False, write_only=True)
    password_confirmation = serializers.CharField(max_length=128, trim_whitespace=False, required=False, write_only=True)


@method_decorator(csrf_protect, name="dispatch")
class Claim(PrivateView):
    permission_classes = (AllowAny,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "auth_register"

    @transaction.atomic
    def post(self, request):
        form = ClaimInput(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        email = data["email"].casefold()
        invalid = "Invitation unavailable. Check the code and email or ask the institution for a new invitation."
        link = GuardianLink.objects.select_for_update(of=("self",)).filter(
            token_hash=hashlib.sha256(data["code"].encode()).hexdigest(), email=email,
            revoked_at__isnull=True, accepted_at__isnull=True, expires_at__gt=timezone.now(),
            candidate__institution=F("institution"), candidate__status="active", institution__is_active=True,
        ).select_related("institution", "candidate").first()
        if not link or not allowed(link.institution):
            raise ValidationError(invalid)
        if request.user.is_authenticated:
            if request.user.email.casefold() != email or not request.user.is_active:
                raise ValidationError(invalid)
            guardian = request.user
        else:
            # Never attach an existing account using an invitation alone.
            if User.objects.filter(email__iexact=email).exists():
                raise ValidationError("Sign in with the invited email to accept this invitation.")
            registration = RegistrationSerializer(data={k: data.get(k, "") for k in RegistrationSerializer().fields})
            registration.is_valid(raise_exception=True)
            try:
                with transaction.atomic():
                    guardian = registration.save()
            except IntegrityError:
                raise ValidationError(invalid)
        if guardian.pk == link.candidate.user_id:
            raise ValidationError(invalid)
        link.guardian, link.accepted_at = guardian, timezone.now()
        link.save(update_fields=["guardian", "accepted_at"])
        audit(link, guardian, "guardian_accepted")
        return Response({"accepted": True}, status=201)


class MyLearners(PrivateView):
    def get(self, request):
        return Response([link_row(link) for link in guardian_links(request.user) if allowed(link.institution)])


class LearnerOverview(PrivateView):
    def get(self, request, pk):
        link = guardian_link(request.user, pk)
        institution, candidate = link.institution, link.candidate
        results = Result.objects.filter(institution=institution, candidate=candidate,
            assessment__institution=institution, assessment__subject__institution=institution,
            attempt__institution=institution, attempt__candidate=candidate, attempt__assessment=F("assessment"),
            status="published", published_at__isnull=False, assessment__dic_results_held=False).filter(
            Q(assessment__result_visibility="after_submission") |
            Q(assessment__result_visibility="scheduled_release", assessment__end_at__lte=timezone.now())
        ).select_related("assessment__subject", "institution", "attempt").order_by("-published_at", "-pk")
        cards = ReportCard.objects.filter(institution=institution, enrolment__candidate=candidate,
            enrolment__institution=institution, period__institution=institution, state="published").select_related("institution", "enrolment__candidate")
        attendance = AttendanceRecord.objects.filter(institution=institution, candidate=candidate,
            group__institution=institution, session__institution=institution).order_by("-attendance_date", "-pk")
        return Response({"learner": link_row(link), "results": [result_row(r) for r in results[:100] if _candidate_visible(r)],
                         "cards": [card_data(c) for c in cards[:50] if source_results_visible(c)] if allowed(institution, "report_cards") else [],
                         "attendance": list(attendance.values("attendance_date", "group__name", "status")[:90]) if allowed(institution,"attendance") else []})


class MessageInput(serializers.Serializer):
    body = serializers.CharField(max_length=2000, trim_whitespace=True)


class Messages(PrivateView):
    staff = False

    def link(self, request, pk):
        if not self.staff:
            return guardian_link(request.user, pk)
        institution = staff_institution(request)
        return get_object_or_404(staff_links(request, institution).filter(revoked_at__isnull=True, accepted_at__isnull=False,
            candidate__status="active", guardian__is_active=True), pk=pk)

    def get(self, request, pk):
        link = self.link(request, pk)
        query = PageInput(data=request.query_params)
        query.is_valid(raise_exception=True)
        start = (query.validated_data["page"] - 1) * 50
        items = list(link.messages.all()[start:start+51])
        return Response({"items": [{"id": m.pk, "side": m.side, "body": m.body, "created_at": m.created_at} for m in reversed(items[:50])],
                         "has_more": len(items)>50})

    @transaction.atomic
    def post(self, request, pk):
        link = self.link(request, pk)
        # Serialize with revocation; authorization is rechecked after taking the lock.
        GuardianLink.objects.select_for_update().get(pk=link.pk)
        link = self.link(request, pk)
        form = MessageInput(data=request.data)
        form.is_valid(raise_exception=True)
        if link.messages.filter(created_at__gte=timezone.now()-timedelta(minutes=1), author=request.user).count() >= 10:
            raise ValidationError("Please wait before sending another message.")
        message = GuardianMessage.objects.create(link=link, author=request.user, side="staff" if self.staff else "guardian",
                                                 body=form.validated_data["body"])
        return Response({"id": message.pk, "side": message.side, "body": message.body, "created_at": message.created_at}, status=201)


class StaffMessages(Messages):
    staff = True
