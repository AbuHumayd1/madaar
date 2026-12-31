"""In-person checks for DIC; legacy tickets and admin-announced shared codes."""
import time

from django.core.cache import cache
from django.utils.crypto import salted_hmac
from rest_framework.exceptions import APIException
from audit.models import AuditEvent
from audit.services import record_event
import secrets
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from .models import Assessment, PortalRegistration, QuickExamConfiguration, QuickExamSession
from .quick_sessions import _locked_credential, _session_valid, audit_session


def supervised(exam):
    return PortalRegistration.objects.filter(assessment=exam, partner="dic").exists()


def pending_code():
    return f"{secrets.randbelow(100000000):08d}"


def admitted(session):
    return session.hall_until and session.hall_until > timezone.now()


class SharedHallError(APIException):
    status_code = 403
    default_detail = "Enter the code announced by your invigilator."


def code_for(config):
    # Store a random nonce, never the short code. Scope the derived code to the
    # assessment and server secret; it cannot be guessed from a database row.
    value = salted_hmac("dic-shared-hall-v1", f"{config.assessment_id}:{config.hall_nonce}",
                        algorithm="sha256").hexdigest()
    return f"{int(value, 16) % 100000:05d}"


def hall_open(config, now):
    return bool(config.enabled and config.hall_nonce and config.hall_expires_at
                and config.hall_expires_at > now)


def hall_status(config, now):
    opened = hall_open(config, now)
    return {"hall_open": opened, "hall_code": code_for(config) if opened else None,
            "hall_expires_at": config.hall_expires_at if opened else None}


@transaction.atomic
def manage_shared_hall(exam, actor, officer, operation):
    # Same lock order as attempt starts. Rotation/closure waits for a start
    # already verified under the shared assessment/configuration barriers.
    from .quick_services import _institution_barrier
    from .portal import direct_available
    _institution_barrier(exam.pk)
    exam = Assessment.objects.select_for_update().get(pk=exam.pk, institution=exam.institution)
    config = QuickExamConfiguration.objects.select_for_update().filter(assessment=exam).first()
    from attempts.models import Attempt
    from .portal import portal_only
    now = timezone.now()
    recovery = bool(config and config.enabled and exam.status != "archived" and portal_only("dic", exam)
                    and Attempt.objects.filter(assessment=exam, status=Attempt.Status.IN_PROGRESS, expires_at__gt=now).exists())
    if not config:
        if operation in ("status", "close"):
            return {"hall_open": False, "hall_code": None, "hall_expires_at": None}
        raise ValidationError("This exam is not available for shared hall entry.")
    if operation != "close" and not (direct_available("dic", exam) or recovery):
        if operation == "status":
            return {"hall_open": False, "hall_code": None, "hall_expires_at": None}
        raise ValidationError("This exam is not available for shared hall entry.")
    if operation == "status" or (operation == "open" and hall_open(config, now)):
        return hall_status(config, now)
    if operation == "close":
        config.hall_nonce = ""
        config.hall_expires_at = None
    else:
        previous = code_for(config) if config.hall_nonce else None
        while True:
            config.hall_nonce = secrets.token_hex(32)
            if code_for(config) != previous:
                break
        config.hall_expires_at = now + timedelta(minutes=15)
    config.save(update_fields=["hall_nonce", "hall_expires_at"])
    record_event(institution=exam.institution, actor=actor,
                 event_type=AuditEvent.Type.MEMBERSHIP_CHANGED, resource=config,
                 metadata={"action": "dic_shared_hall_" + operation, "assessment_id": exam.pk,
                           "officer": officer})
    return hall_status(config, now)


def reserve_guess(key, limit):
    # Atomic shared Redis counters (local cache in isolated tests), keyed by
    # time bucket and identity, not IP or session. A replacement ticket cannot
    # reset a candidate's failed guesses. Valid guesses release immediately.
    key = f"dic-shared-hall:{key}:{int(time.time()) // 300}"
    cache.add(key, 0, 600)
    if cache.incr(key) > limit:
        cache.decr(key)
        return None
    return key


def require_shared_code_for_identity(config, supplied, identity):
    """Same bounded, constant-time code check before or after ticket creation."""
    if not supplied:
        raise SharedHallError({"detail": "Enter the hall code.", "reason": "hall_required"})
    if not hall_open(config, timezone.now()):
        raise SharedHallError({"detail": "Wait for the invigilator to open this exam.", "reason": "hall_closed"})
    candidate_key = reserve_guess(f"{identity}:{config.hall_nonce}", 5)
    if not candidate_key:
        err = SharedHallError({"detail": "Too many attempts. Try again in a few minutes.", "reason": "hall_limited"})
        err.status_code = 429
        raise err
    exam_key = reserve_guess(f"exam:{config.assessment_id}:{config.hall_nonce}", 100)
    if not exam_key:
        cache.decr(candidate_key)
        err = SharedHallError({"detail": "Too many attempts. Ask your invigilator for help.", "reason": "hall_limited"})
        err.status_code = 429
        raise err
    deployment_key = reserve_guess("all", 500)
    if not deployment_key:
        cache.decr(candidate_key)
        cache.decr(exam_key)
        err = SharedHallError({"detail": "Too many attempts. Ask your invigilator for help.", "reason": "hall_limited"})
        err.status_code = 429
        raise err
    if not secrets.compare_digest(code_for(config), supplied):
        raise SharedHallError({"detail": "Incorrect hall code. Try again.", "reason": "hall_invalid"})
    cache.decr(candidate_key)
    cache.decr(exam_key)
    cache.decr(deployment_key)


def require_shared_code(session, supplied):
    require_shared_code_for_identity(session.credential.configuration, supplied,
                                     f"candidate:{session.credential_id}")


def require_start(context, active, *, hall_code=None):
    # Called under the credential/session locks. A consumed ticket only resumes
    # the same live attempt, never another attempt on this assessment.
    session = context.quick_session
    if not supervised(context.assessment):
        return False
    if active and session.hall_attempt == active.pk:
        return True
    if session.shared_hall:
        require_shared_code(session, hall_code)
    elif not admitted(session):
        raise PermissionDenied("Ask the invigilator to verify this device.")
    return True


def bind_attempt(context, attempt):
    session = context.quick_session
    if session.hall_attempt == attempt.pk:
        return
    session.hall_attempt = attempt.pk
    session.hall_until = None
    session.save(update_fields=["hall_attempt", "hall_until"])
    audit_session(session, "hall_entry_consumed", attempt_id=attempt.pk)


@transaction.atomic
def admit(registration, code, officer):
    invalid = ValidationError("Check this camper's current hall code.")
    locked = _locked_credential(registration.credential_id)
    if not locked or locked.configuration.assessment_id != registration.assessment_id:
        raise invalid
    session = QuickExamSession.objects.select_for_update().filter(
        credential=locked, revoked_at__isnull=True).first()
    now = timezone.now()
    if not session or not session.hall_code or session.created_at + timedelta(minutes=10) <= now:
        raise invalid
    session.credential = locked
    if not _session_valid(session, now) or not secrets.compare_digest(session.hall_code, code):
        raise invalid
    session.hall_until = now + timedelta(minutes=2)
    session.hall_code = ""
    session.save(update_fields=["hall_code", "hall_until"])
    audit_session(session, "hall_entry_approved", partner="dic", officer=officer)
    return session.hall_until
