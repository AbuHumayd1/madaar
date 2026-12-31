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
from django.db.models import Count, Exists, OuterRef
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.throttling import SimpleRateThrottle

from attempts.models import Attempt, AttemptGradingJob
from results.models import Result, ResultQuestion
from candidates.models import Candidate
from tenants.models import InstitutionMembership
from institutions.permissions import is_platform_administrator
from .dic_reinstatement import reinstatement_offer, reinstate, REASONS
from .hall import admit, manage_shared_hall, pending_code, require_shared_code_for_identity, SharedHallError
from .models import Assessment, AssessmentCandidate, PortalRegistration, QuickExamConfiguration, QuickPublication
from .quick_services import _authorize, _credential_valid, generate_credential, _institution_barrier, configure_quick_access
from .quick_sessions import _context, _locked_credential, issue_locked_session, token_digest
from .quick_public_views import QuickPublicView, session_response, session_summary, session_payload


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


def catalogue_floor(partner, config):
    # A separate opt-in leaves existing static partners scoped to their allowlist.
    try:
        policy = json.loads(os.environ.get("MADAAR_PORTAL_CATALOGUES", "{}"))
        if isinstance(policy, dict) and partner not in policy:
            return None
        entry = policy[partner]
        if (entry["institution"] == config["institution"] and
                type(entry["first_exam"]) is int and entry["first_exam"] > 0):
            return entry["first_exam"]
    except (TypeError, KeyError, ValueError):
        pass
    raise PermissionDenied()


def scoped_exams(config):
    return Assessment.objects.select_related("institution", "created_by").filter(
        institution_id=config["institution"], institution__is_active=True, candidate_access="access_code")


def authorize(partner, exam_id):
    config = partner_config(partner)
    floor = catalogue_floor(partner, config)
    if (exam_id < floor if floor else exam_id not in config["exams"]):
        raise PermissionDenied()
    exam = scoped_exams(config).filter(pk=exam_id).first()
    if not exam:
        raise PermissionDenied()
    return exam, exam_actor(config, exam)


def exam_actor(config, exam):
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
    return actor


def teacher_paper(partner, config, data):
    from .papers import paper_response
    floor = catalogue_floor(partner, config)
    if partner != "dic" or not floor:
        raise PermissionDenied()
    # Use the existing managed workspace sponsor, never a user supplied by the browser.
    for existing in scoped_exams(config).order_by("-pk"):
        try:
            actor = exam_actor(config, existing)
        except PermissionDenied:
            continue
        with transaction.atomic():
            response = paper_response(existing.institution, actor, data, portal=partner)
            if "exam" in response.data and response.data["exam"] < floor:
                raise PermissionDenied()
            return response
    raise PermissionDenied()


def catalogue(partner, config):
    floor = catalogue_floor(partner, config)
    if not floor:
        raise PermissionDenied()
    exams = scoped_exams(config).filter(pk__gte=floor, quick_configuration__enabled=True).exclude(
        status="archived").annotate(question_count=Count("assessment_questions"),
        started=Exists(Attempt.objects.filter(assessment_id=OuterRef("pk")))).order_by("-pk")
    rows = []
    for exam in exams:
        try:
            exam_actor(config, exam)
        except PermissionDenied:
            continue
        if not exam.question_count or exam.started or (exam.end_at and exam.end_at <= timezone.now()):
            continue
        # Registration may precede scheduling. Starting still requires normal exam access.
        rows.append({"exam": exam.pk, "title": exam.title, "status": exam.status,
                     "questions": exam.question_count, "minutes": exam.duration_minutes,
                     "starts": exam.start_at, "ends": exam.end_at})
    return rows


def registrations(partner, exam):
    return PortalRegistration.objects.filter(
        partner=partner, assessment=exam, credential__configuration__assessment=exam,
        credential__candidate__institution=exam.institution, credential__candidate__status="active",
        credential__candidate__assessment_assignments__assessment=exam,
    ).select_related("credential__candidate", "credential__configuration__assessment__institution")


def portal_only(partner, exam):
    entries = PortalRegistration.objects.filter(partner=partner, assessment=exam)
    return not AssessmentCandidate.objects.filter(assessment=exam).exclude(
        candidate_id__in=entries.values("credential__candidate_id")).exists()


def direct_available(partner, exam):
    now = timezone.now()
    return bool(partner == "dic" and portal_only(partner, exam)
        and exam.start_at and exam.end_at and exam.end_at > now
        and QuickExamConfiguration.objects.filter(assessment=exam, enabled=True).exists()
        and (exam.status == "scheduled" or (exam.status == "approved" and
            QuickPublication.objects.filter(assessment=exam, portal=partner,
                waiting_for_registration=True).exists())))


def delete_allowed(partner, exam):
    return partner == "dic" and portal_only(partner, exam) and not Attempt.objects.filter(assessment=exam).exists()


@transaction.atomic
def retire(partner, exam, actor):
    _institution_barrier(exam.pk)
    exam = Assessment.objects.select_for_update().get(pk=exam.pk, institution=exam.institution)
    if not delete_allowed(partner, exam):
        raise ValidationError("An exam with attempts or manually assigned candidates cannot be deleted.")
    if QuickExamConfiguration.objects.filter(assessment=exam, enabled=True).exists():
        configure_quick_access(exam, actor, enabled=False)
    if exam.status != "archived":
        from .assessment_events import audit_assessment
        previous = exam.status
        exam.status = "archived"
        exam.save(update_fields=["status", "updated_at"])
        audit_assessment(exam, actor, "assessment_archived", previous_status=previous, status="archived")
    return {"deleted": True}


@transaction.atomic
def register(partner, exam, actor, subject, name, *, direct=False):
    _institution_barrier(exam.pk)
    exam = Assessment.objects.select_for_update().get(pk=exam.pk, institution=exam.institution)
    if registrations(partner, exam).filter(subject=subject).exists():
        return
    config = QuickExamConfiguration.objects.filter(assessment=exam, enabled=True).first()
    if (not config or exam.status == "archived" or (exam.end_at and exam.end_at <= timezone.now())
            or (not direct and Attempt.objects.filter(assessment=exam).exists())
            or (direct and (not direct_available(partner, exam) or exam.start_at > timezone.now()))
            or PortalRegistration.objects.filter(partner=partner, assessment=exam, subject=subject).exists()):
        raise ValidationError("Registration is closed.")
    first, _, last = name.partition(" ")
    candidate = Candidate.objects.create(institution=exam.institution, first_name=first[:150],
        last_name=last[:150], candidate_id="EXT-" + secrets.token_hex(10).upper())
    assignment = AssessmentCandidate(assessment=exam, candidate=candidate, assigned_by=actor)
    assignment.save(portal_partner=partner if direct else None)
    credential, _ = generate_credential(config, candidate, actor)
    PortalRegistration.objects.create(partner=partner, subject=subject, assessment=exam, credential=credential)
    from .papers import schedule_registration
    schedule_registration(exam, actor, partner)


def issue_portal_ticket(row, *, shared_hall=False):
    ticket = secrets.token_urlsafe(32)
    PortalRegistration.objects.filter(pk=row.pk).update(ticket_hash=token_digest(ticket),
        expires=timezone.now()+timedelta(seconds=60), ticket_shared_hall=shared_hall,
        credential_version=row.credential.version,
        configuration_version=row.credential.configuration.session_version)
    return {"ticket": ticket}


@transaction.atomic
def exam_only_enter(partner, exam, actor, subject, name, hall_code):
    """Dawana verifies the camper's class and identity; Madaar verifies the hall.

    A successful request only creates/reuses the original signed portal subject
    and a short-lived ticket. Starting/resuming remains the ordinary guarded
    Quick Exam endpoint. This never creates a user or a Camper Portal session.
    """
    denied = PermissionDenied("Check the camper ID and hall code.")
    _institution_barrier(exam.pk)
    exam = Assessment.objects.select_for_update().get(pk=exam.pk, institution=exam.institution)
    config = QuickExamConfiguration.objects.select_for_update().filter(assessment=exam).first()
    if not config or not exam.dic_results_held or not portal_only(partner, exam):
        raise denied
    # Stable opaque subject throttling applies even before a credential exists.
    # Shared exam/deployment budgets and nonce rotation are the same as start.
    try:
        require_shared_code_for_identity(config, hall_code, f"subject:{exam.pk}:{subject}")
    except SharedHallError as error:
        if error.status_code == 429:
            raise
        raise denied from None

    now = timezone.now()
    row = registrations(partner, exam).filter(subject=subject).first()
    if not row:
        if not direct_available(partner, exam) or exam.start_at > now:
            raise denied
        try:
            register(partner, exam, actor, subject, name, direct=True)
        except (ModelError, ValidationError, PermissionDenied):
            raise denied from None
        row = registrations(partner, exam).filter(subject=subject).first()
        # First registration may have transitioned the approved paper to scheduled.
        exam.refresh_from_db(fields=["status"])
    if not row or exam.status == "archived" or not _credential_valid(row.credential, now):
        raise denied
    attempts = Attempt.objects.filter(assessment=exam, institution=exam.institution,
                                      candidate_id=row.credential.candidate_id)
    active = attempts.filter(status=Attempt.Status.IN_PROGRESS, expires_at__gt=now).exists()
    if active:
        if not exam.resume_allowed:
            raise denied
    elif (not direct_available(partner, exam) or exam.start_at > now or
            attempts.count() >= exam.attempt_limit):
        raise denied
    return issue_portal_ticket(row, shared_hall=True)


def status(row, attempt):
    state = "registered"
    result = None
    if attempt:
        state = attempt.status
        grade = getattr(attempt, "result", None)
        exam = row.assessment
        now = timezone.now()
        visible = not exam.dic_results_held and (exam.result_visibility == "after_submission" or (
            exam.result_visibility == "scheduled_release" and exam.end_at and exam.end_at <= now))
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
            if partner == "dic":
                data[row.subject]["entry"] = row.pk
            data[row.subject]["name"] = (candidate.first_name + " " + candidate.last_name).strip()
        elif _credential_valid(row.credential, timezone.now()):
            from attempts.access import ExamAccessContext
            context = ExamAccessContext("quick", candidate, exam, exam.institution)
            data[row.subject]["availability"] = session_summary(context)["availability"]
    return data


def private_assessment_roster(partner, exam, *, breakdown=False):
    """Staff-only graded CBT outcomes, not a publication or candidate response."""
    rows = registrations(partner, exam).order_by("pk")
    attempts = Attempt.objects.filter(assessment=exam, institution=exam.institution,
        candidate_id__in=rows.values("credential__candidate_id")).select_related(
            "result", "grading_job").annotate(invalid_grade=Exists(ResultQuestion.objects.filter(
                result__attempt_id=OuterRef("pk"), status=ResultQuestion.Status.INVALID
            ))).order_by("attempt_number")
    latest, counts = {}, {}
    for attempt in attempts:
        latest[attempt.candidate_id] = attempt
        counts[attempt.candidate_id] = counts.get(attempt.candidate_id, 0) + 1
    roster = []
    reinstatable = partner == "dic" and exam.dic_results_held and portal_only(partner, exam)
    graded = {}
    grade_rows = {}
    if breakdown:
        from .dic_breakdown import canonical_questions, reconciled_question_marks
        questions = canonical_questions(exam)
    for row in rows:
        candidate = row.credential.candidate
        attempt = latest.get(candidate.pk)
        state = attempt.status if attempt else "registered"
        grade = getattr(attempt, "result", None)
        job = getattr(attempt, "grading_job", None)
        result = None
        # A pending worker is never a zero score; historical fully marked attempts
        # without a durable job are supported. Explicitly withheld/invalid grades
        # cannot accidentally be incorporated into a published cumulative result.
        grading_complete = (job is None or job.state == AttemptGradingJob.State.COMPLETED)
        if (attempt and state in ("submitted", "expired") and attempt.submitted_at
                and grading_complete and not attempt.invalid_grade and grade
                and grade.status in (Result.Status.PROVISIONAL, Result.Status.PUBLISHED)
                and grade.marked_at and grade.total_marks > 0
                and grade.institution_id == exam.institution_id and grade.candidate_id == candidate.pk
                and grade.assessment_id == exam.pk and grade.attempt_id == attempt.pk):
            result = {"marks": str(grade.marks_obtained), "total": str(grade.total_marks),
                      "percentage": str(grade.percentage), "grade": grade.grade}
        record = {"subject": row.subject, "entry": row.pk,
                  "name": (candidate.first_name + " " + candidate.last_name).strip(),
                  "state": state, "result": result,
                  "result_status": grade.status if grade else None}
        if reinstatable and attempt and not attempt.invalid_grade:
            offer = reinstatement_offer(attempt, exam, counts.get(candidate.pk, 0), grade, job)
            if offer:
                record["reinstatement"] = offer
        if breakdown:
            record["question_marks"] = None
            if result is not None:
                graded[grade.pk] = grade
                grade_rows[grade.pk] = record
        roster.append(record)
    payload = {"title": exam.title, "held": exam.dic_results_held,
               "can_delete": delete_allowed(partner, exam), "rows": roster}
    if breakdown:
        payload["questions"] = questions
        for grade_id, marks in reconciled_question_marks(questions, graded).items():
            grade_rows[grade_id]["question_marks"] = marks
    return payload


@transaction.atomic
def set_result_policy(partner, exam, actor, officer, operation):
    if operation not in ("status", "hold"):
        raise ValidationError("Choose status or hold.")
    # Serialize with exam starts and native preparation changes. No grading,
    # published status or frozen delivery configuration is changed.
    _institution_barrier(exam.pk)
    exam = Assessment.objects.select_for_update().get(pk=exam.pk, institution=exam.institution)
    if not portal_only(partner, exam):
        raise ValidationError("This exam has manually assigned candidates.")
    if operation == "hold" and not exam.dic_results_held:
        from .assessment_events import audit_assessment
        exam.dic_results_held = True
        exam.save(update_fields=["dic_results_held", "updated_at"])
        audit_assessment(exam, actor, "dic_individual_results_held", officer=officer)
    return {"held": exam.dic_results_held}


class Command(serializers.Serializer):
    action = serializers.ChoiceField(choices=["register", "status", "launch", "roster", "catalogue", "admit", "access", "enter", "retire", "hall_code", "assessment_roster", "result_policy", "exam_only_enter", "reinstate"])
    shared_hall = serializers.BooleanField(required=False, default=False)
    breakdown = serializers.BooleanField(required=False, default=False)
    operation = serializers.ChoiceField(choices=["status", "open", "rotate", "close", "hold"], required=False, default="status")
    entry = serializers.IntegerField(required=False, min_value=1, max_value=2**63-1)
    officer = serializers.IntegerField(required=False, min_value=1, max_value=2**63-1)
    code = serializers.RegexField(r"^[0-9]{8}$", required=False)
    hall_code = serializers.RegexField(r"\A[0-9]{5}\Z", required=False, trim_whitespace=False, write_only=True)
    exam = serializers.IntegerField(required=False, min_value=1, max_value=2**63-1)
    subject = serializers.RegexField(r"^[a-f0-9]{64}$", required=False)
    name = serializers.CharField(max_length=200, required=False)
    expected_attempt = serializers.IntegerField(required=False, min_value=1, max_value=2**63-1)
    reason = serializers.ChoiceField(choices=REASONS, required=False)
    confirmed = serializers.BooleanField(required=False, default=False)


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
        if isinstance(request.data, dict) and request.data.get("action") == "paper":
            return teacher_paper(partner, config, request.data.get("paper"))
        command = Command(data=request.data)
        command.is_valid(raise_exception=True)
        data = command.validated_data
        if data["breakdown"] and data["action"] != "assessment_roster":
            raise PermissionDenied()
        if data["action"] == "catalogue":
            return Response({"exams": catalogue(partner, config)}, headers={"Cache-Control": "no-store, private"})
        if not data.get("exam"):
            raise ValidationError("Missing exam.")
        exam, actor = authorize(partner, data["exam"])
        action, subject = data["action"], data.get("subject")
        payload = {"title": exam.title, "minutes": exam.duration_minutes, "starts": exam.start_at, "ends": exam.end_at}
        if action in ("access", "enter", "retire", "hall_code", "assessment_roster", "result_policy", "exam_only_enter", "reinstate") and (partner != "dic" or not catalogue_floor(partner, config)):
            raise PermissionDenied()
        if action == "exam_only_enter":
            if not subject or not data.get("name") or not data.get("hall_code"):
                raise PermissionDenied("Check the camper ID and hall code.")
            return Response(exam_only_enter(partner, exam, actor, subject, data["name"], data["hall_code"]),
                            headers={"Cache-Control": "no-store, private"})
        if action == "reinstate":
            if not all(data.get(k) for k in ("entry", "expected_attempt", "officer", "reason", "confirmed")):
                raise PermissionDenied("Confirm the camper and reason in person.")
            return Response(reinstate(partner, exam, actor, entry=data["entry"],
                                      expected_attempt=data["expected_attempt"], officer=data["officer"],
                                      reason=data["reason"], confirmed=data["confirmed"]),
                            headers={"Cache-Control": "no-store, private"})
        if action in ("assessment_roster", "result_policy"):
            if not data.get("officer"):
                raise PermissionDenied()
            result = (private_assessment_roster(partner, exam, breakdown=data["breakdown"]) if action == "assessment_roster" else
                      set_result_policy(partner, exam, actor, data["officer"], data["operation"]))
            return Response(result, headers={"Cache-Control": "no-store, private"})
        if action == "hall_code":
            if data["operation"] == "hold":
                raise ValidationError("Choose a hall operation.")
            if not data.get("officer"):
                raise PermissionDenied()
            return Response(manage_shared_hall(exam, actor, data["officer"], data["operation"]),
                            headers={"Cache-Control": "no-store, private"})
        if action == "retire":
            if not data.get("officer"):
                raise PermissionDenied()
            return Response(retire(partner, exam, actor), headers={"Cache-Control": "no-store, private"})
        if action == "admit":
            if partner != "dic" or not all(data.get(k) for k in ("entry", "officer", "code")):
                raise PermissionDenied()
            row = registrations(partner, exam).filter(pk=data["entry"]).first()
            if not row:
                raise PermissionDenied()
            payload = {"until": admit(row, data["code"], data["officer"])}
        elif action == "roster":
            payload["rows"] = list(report(partner, exam).values())
            payload["can_delete"] = bool(partner == "dic" and catalogue_floor(partner, config) and delete_allowed(partner, exam))
        elif not subject:
            raise ValidationError("Missing participant.")
        elif action in ("launch", "enter"):
            if action == "enter":
                if not data.get("name"):
                    raise ValidationError("Missing participant name.")
                try:
                    register(partner, exam, actor, subject, data["name"], direct=True)
                except ModelError:
                    raise ValidationError("Exam access is unavailable.")
            row = registrations(partner, exam).filter(subject=subject).first()
            if not row or exam.status == "archived" or not _credential_valid(row.credential, timezone.now()):
                raise PermissionDenied()
            payload = issue_portal_ticket(row, shared_hall=bool(
                partner == "dic" and catalogue_floor(partner, config) and data["shared_hall"]))
        else:
            if action == "register":
                if not data.get("name"):
                    raise ValidationError("Missing name.")
                try:
                    register(partner, exam, actor, subject, data["name"])
                except ModelError:
                    raise ValidationError("Registration is closed.")
            existing = report(partner, exam, subject).get(subject)
            if action == "access" and not existing:
                available = direct_available(partner, exam)
                can_start = bool(available and exam.start_at <= timezone.now())
                payload.update({"state": "open" if available else "closed", "availability": {
                    "can_start": can_start, "can_resume": False,
                    "message": "Exam has not opened yet." if available and not can_start else None}})
                return Response(payload, headers={"Cache-Control": "no-store, private"})
            payload.update(existing or {"state": "closed" if (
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
            credential_version=locked.version, configuration_version=locked.configuration.session_version,
            ticket_shared_hall=row.ticket_shared_hall
        ).update(ticket_hash=None, expires=None, ticket_shared_hall=False)
        if not consumed:
            raise PermissionDenied()
        session, token = issue_locked_session(locked, now)
        if row.partner == "dic":
            if row.ticket_shared_hall:
                session.shared_hall = True
                session.save(update_fields=["shared_hall"])
            else:
                session.hall_code = pending_code()
                session.save(update_fields=["hall_code"])
        response = session_response(session, token)
        response.data["partner"] = row.partner
        if session.shared_hall:
            response.data["session"] = session_payload(_context(session))
        return response
