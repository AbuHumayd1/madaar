"""Institution-scoped registration and single-use launch for external portals."""
import hmac
import json
import os
import re
import secrets
import time
from datetime import timedelta

from django.core.exceptions import ValidationError as ModelError
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.throttling import SimpleRateThrottle

from attempts.models import Attempt
from results.models import Result
from candidates.models import Candidate
from tenants.models import InstitutionMembership
from institutions.permissions import is_platform_administrator
from .models import Assessment, AssessmentCandidate, PortalRegistration, QuickExamConfiguration
from .quick_services import _authorize, _credential_valid, generate_credential, _institution_barrier
from .quick_sessions import _locked_credential, issue_locked_session, token_digest
from .quick_public_views import QuickPublicView, session_response, session_summary


def partner_config(partner):
    try:
        config = json.loads(os.environ.get("MADAAR_PORTALS", "{}"))[partner]
        if (re.fullmatch(r"[a-z0-9_-]{1,48}", partner)
                and isinstance(config["key"], str) and len(config["key"]) >= 32
                and isinstance(config["exams"], list)
                and config["institution"] and config["admin"]):
            return config
    except (KeyError, TypeError, ValueError):
        pass
    raise PermissionDenied()


def authorize(partner, exam_id):
    config = partner_config(partner)
    if exam_id not in config["exams"]:
        raise PermissionDenied()
    exam = Assessment.objects.select_related("institution", "created_by").filter(
        institution_id=config["institution"], institution__is_active=True,
        pk=exam_id, candidate_access="access_code").first()
    if not exam:
        raise PermissionDenied()
    admins = InstitutionMembership.objects.select_related("user").filter(
        institution=exam.institution, role="institution_admin", is_active=True, user__is_active=True)
    if config["admin"] == "managed_creator":
        # Explicit deployment opt-in for managed workspaces only. Retain an active
        # client administrator and the existing platform preparation requirement.
        contact = config.get("client_admin_email")
        actor = exam.created_by
        if (exam.institution.workspace_mode != "managed_exam" or not isinstance(contact, str)
                or not contact or not admins.filter(user__email__iexact=contact).exists()
                or not actor.is_active or not is_platform_administrator(actor)):
            raise PermissionDenied()
    else:
        if type(config["admin"]) is not int:
            raise PermissionDenied()
        member = admins.filter(user_id=config["admin"]).first()
        if not member:
            raise PermissionDenied()
        actor = member.user
    _authorize(actor, exam)
    return exam, actor


def registrations(partner, exam):
    return PortalRegistration.objects.filter(
        partner=partner, assessment=exam, credential__configuration__assessment=exam,
        credential__candidate__institution=exam.institution, credential__candidate__status="active",
        credential__candidate__assessment_assignments__assessment=exam,
    ).select_related("credential__candidate", "credential__configuration__assessment__institution")


@transaction.atomic
def register(partner, exam, actor, subject, name):
    _institution_barrier(exam.pk)
    exam = Assessment.objects.select_for_update().get(pk=exam.pk, institution=exam.institution)
    if registrations(partner, exam).filter(subject=subject).exists():
        return
    config = QuickExamConfiguration.objects.filter(assessment=exam, enabled=True).first()
    if (not config or exam.status == "archived" or (exam.end_at and exam.end_at <= timezone.now())
            or Attempt.objects.filter(assessment=exam).exists()
            or PortalRegistration.objects.filter(partner=partner, assessment=exam, subject=subject).exists()):
        raise ValidationError("Registration is closed.")
    first, _, last = name.partition(" ")
    candidate = Candidate.objects.create(institution=exam.institution, first_name=first[:150],
        last_name=last[:150], candidate_id="EXT-" + secrets.token_hex(10).upper())
    AssessmentCandidate.objects.create(assessment=exam, candidate=candidate, assigned_by=actor)
    credential, _ = generate_credential(config, candidate, actor)
    PortalRegistration.objects.create(partner=partner, subject=subject, assessment=exam, credential=credential)


def status(row, attempt):
    state = "registered"
    result = None
    if attempt:
        state = attempt.status
        grade = getattr(attempt, "result", None)
        exam = row.assessment
        now = timezone.now()
        visible = exam.result_visibility == "after_submission" or (
            exam.result_visibility == "scheduled_release" and exam.end_at and exam.end_at <= now)
        if (visible and state in ("submitted", "expired") and grade and grade.status == Result.Status.PUBLISHED
                and grade.published_at and grade.published_at <= now and grade.institution_id == exam.institution_id
                and grade.candidate_id == row.credential.candidate_id and grade.assessment_id == exam.pk):
            result = {"marks": str(grade.marks_obtained), "total": str(grade.total_marks),
                      "percentage": str(grade.percentage), "grade": grade.grade}
    return {"state": state, "result": result}


def report(partner, exam, subject=None):
    rows = registrations(partner, exam).select_related("assessment")
    if subject:
        rows = rows.filter(subject=subject)
    attempts = Attempt.objects.filter(assessment=exam, institution=exam.institution,
        candidate_id__in=rows.values("credential__candidate_id")).select_related("result").order_by("attempt_number")
    latest = {a.candidate_id: a for a in attempts}
    data = {}
    for row in rows:
        candidate = row.credential.candidate
        data[row.subject] = status(row, latest.get(candidate.pk))
        if not subject:
            data[row.subject]["name"] = (candidate.first_name + " " + candidate.last_name).strip()
        elif _credential_valid(row.credential, timezone.now()):
            from attempts.access import ExamAccessContext
            context = ExamAccessContext("quick", candidate, exam, exam.institution)
            data[row.subject]["availability"] = session_summary(context)["availability"]
    return data


class Command(serializers.Serializer):
    action = serializers.ChoiceField(choices=["register", "status", "launch", "roster"])
    exam = serializers.IntegerField(min_value=1, max_value=2**63-1)
    subject = serializers.RegexField(r"^[a-f0-9]{64}$", required=False)
    name = serializers.CharField(max_length=200, required=False)


class PortalTraffic(SimpleRateThrottle):
    # One Dawana server serves the entire hall. Isolate its budget from logins.
    scope = "portal_exchange"
    rate = "1200/minute"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class PortalLaunchTraffic(PortalTraffic):
    scope = "portal_redeem"
    rate = "300/minute"


class PortalExchange(APIView):
    throttle_classes = (PortalTraffic,)
    authentication_classes = ()
    permission_classes = (AllowAny,)

    def post(self, request):
        partner = request.headers.get("X-Portal", "")
        config = partner_config(partner)
        stamp = request.headers.get("X-Time", "")
        if not re.fullmatch("[0-9]{10}", stamp) or abs(time.time() - int(stamp)) > 90:
            raise PermissionDenied()
        signature = hmac.digest(config["key"].encode(), f"portal-v1.{partner}.{stamp}.".encode() + request.body, "sha256").hex()
        if not secrets.compare_digest(signature.encode(), request.headers.get("X-Signature", "").encode()):
            raise PermissionDenied()
        command = Command(data=request.data)
        command.is_valid(raise_exception=True)
        data = command.validated_data
        exam, actor = authorize(partner, data["exam"])
        action, subject = data["action"], data.get("subject")
        payload = {"title": exam.title, "minutes": exam.duration_minutes, "starts": exam.start_at, "ends": exam.end_at}
        if action == "roster":
            payload["rows"] = list(report(partner, exam).values())
        elif not subject:
            raise ValidationError("Missing participant.")
        elif action == "launch":
            row = registrations(partner, exam).filter(subject=subject).first()
            if not row or not _credential_valid(row.credential, timezone.now()):
                raise PermissionDenied()
            ticket = secrets.token_urlsafe(32)
            PortalRegistration.objects.filter(pk=row.pk).update(ticket_hash=token_digest(ticket),
                expires=timezone.now()+timedelta(seconds=60), credential_version=row.credential.version,
                configuration_version=row.credential.configuration.session_version)
            payload = {"ticket": ticket}
        else:
            if action == "register":
                if not data.get("name"):
                    raise ValidationError("Missing name.")
                try:
                    register(partner, exam, actor, subject, data["name"])
                except ModelError:
                    raise ValidationError("Registration is closed.")
            payload.update(report(partner, exam, subject).get(subject) or {"state": "closed" if (
                exam.status == "archived" or (exam.end_at and exam.end_at <= timezone.now())
                or Attempt.objects.filter(assessment=exam).exists()
                or not QuickExamConfiguration.objects.filter(assessment=exam, enabled=True).exists()
            ) else "open"})
        return Response(payload, headers={"Cache-Control": "no-store, private"})


class PortalRedeem(QuickPublicView):
    throttle_classes = (PortalLaunchTraffic,)

    @transaction.atomic
    def post(self, request):
        ticket = request.data.get("ticket") if isinstance(request.data, dict) else None
        if not isinstance(ticket, str) or not re.fullmatch("[a-zA-Z0-9_-]{43}", ticket):
            raise PermissionDenied()
        digest = token_digest(ticket)
        row = PortalRegistration.objects.filter(ticket_hash=digest, expires__gt=timezone.now()).first()
        if not row:
            raise PermissionDenied()
        exam, _ = authorize(row.partner, row.assessment_id)
        locked = _locked_credential(row.credential_id)
        now = timezone.now()
        if (not locked or not _credential_valid(locked, now) or
                not registrations(row.partner, exam).filter(pk=row.pk).exists()):
            raise PermissionDenied()
        consumed = PortalRegistration.objects.filter(pk=row.pk, ticket_hash=digest, expires__gt=now,
            credential_version=locked.version, configuration_version=locked.configuration.session_version
        ).update(ticket_hash=None, expires=None)
        if not consumed:
            raise PermissionDenied()
        response = session_response(*issue_locked_session(locked, now))
        response.data["partner"] = row.partner
        return response
