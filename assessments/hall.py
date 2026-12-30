"""In-person checks for DIC. Only the candidate's current session shows the code."""
import secrets
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from .models import PortalRegistration, QuickExamSession
from .quick_sessions import _locked_credential, _session_valid, audit_session


def supervised(exam):
    return PortalRegistration.objects.filter(assessment=exam, partner="dic").exists()


def pending_code():
    return f"{secrets.randbelow(100000000):08d}"


def admitted(session):
    return session.hall_until and session.hall_until > timezone.now()


def require_start(context, active):
    # Called under the credential/session locks. A consumed ticket only resumes
    # the same live attempt, never another attempt on this assessment.
    session = context.quick_session
    if not supervised(context.assessment):
        return False
    if active and session.hall_attempt == active.pk:
        return True
    if not admitted(session):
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
