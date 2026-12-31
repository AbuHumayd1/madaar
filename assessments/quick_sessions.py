import hashlib
import secrets
from datetime import timedelta
from functools import lru_cache

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ObjectDoesNotExist, ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Subquery, TextField
from django.db.models.functions import Cast, JSONObject
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed

from attempts.access import ExamAccessContext
from attempts.locking import candidate_execution_lock, shared_row
from institutions.models import Institution
from audit.models import AuditEvent
from audit.services import record_event
from candidates.models import Candidate
from .models import Assessment, AssessmentCandidate, QuickExamConfiguration, QuickExamCredential, QuickExamSession
from .quick_models import normalize_exam_code
from .quick_services import _credential_valid


COOKIE_NAME = "quick_exam_session"
COOKIE_PATH = "/api/v1/quick-exam/"
INVALID_DETAILS = "The exam details or access credentials are incorrect."
INVALID_SESSION = "The Quick Exam session is unavailable or has expired. Verify your exam details again."


@lru_cache(maxsize=1)
def dummy_password_hash():
    return make_password(secrets.token_urlsafe(32))


def token_digest(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _context(session):
    credential = session.credential
    assessment = credential.configuration.assessment
    return ExamAccessContext("quick", credential.candidate, assessment, assessment.institution, quick_session=session)


def _session_valid(session, now):
    return (session.revoked_at is None and now < session.expires_at
            and _credential_valid(session.credential, now, assigned=getattr(session, "_assigned_candidate", None))
            and session.credential_version == session.credential.version
            and session.configuration_version == session.credential.configuration.session_version)


def _locked_credential(credential_id):
    identity = QuickExamCredential.objects.filter(pk=credential_id).values("candidate_id", "configuration_id", "configuration__assessment_id", "configuration__assessment__institution_id").first()
    if not identity:
        return None
    # Shared Institution -> Candidate -> shared Assessment/configuration -> credential -> session.
    # Shared reads block invalidating writers without serializing independent candidates.
    try:
        institution = shared_row(Institution, identity["configuration__assessment__institution_id"])
        candidate = candidate_execution_lock(Candidate.objects.all()).filter(pk=identity["candidate_id"]).first()
        assessment = shared_row(Assessment, identity["configuration__assessment_id"])
        if assessment.institution_id != institution.pk:
            return None
        assessment.institution = institution
        configuration = shared_row(QuickExamConfiguration, identity["configuration_id"])
    except ObjectDoesNotExist:
        return None
    credential = QuickExamCredential.objects.select_for_update().filter(pk=credential_id).first()
    if not all((candidate, assessment, configuration, credential)):
        return None
    # Attach freshly resolved related rows, not cached request-time objects.
    configuration.assessment = assessment
    credential.configuration = configuration
    credential.candidate = candidate
    return credential


# The non-locking identity projection must include every field used by
# _session_valid/_credential_valid. Mutation paths resolve and lock full rows.
READ_IDENTITY_FIELDS = (
    "id", "credential_id", "revoked_at", "expires_at", "credential_version", "configuration_version",
    "credential__id", "credential__candidate_id", "credential__configuration_id",
    "credential__active", "credential__revoked_at", "credential__expires_at", "credential__version",
    "credential__candidate__id", "credential__candidate__status", "credential__candidate__institution_id",
    "credential__configuration__id", "credential__configuration__enabled",
    "credential__configuration__session_version", "credential__configuration__assessment_id",
    "credential__configuration__assessment__id", "credential__configuration__assessment__candidate_access",
    "credential__configuration__assessment__institution_id",
    "credential__configuration__assessment__show_score_immediately",
    "credential__configuration__assessment__institution__id",
    "credential__configuration__assessment__institution__is_active",
)
ATTEMPT_VIEW_FIELDS = (
    "credential__configuration__assessment__title",
    "credential__configuration__assessment__assessment_type",
    "credential__configuration__assessment__duration_minutes",
)


def resolve_session(*, token=None, session_id=None, lock=False, identity_only=False):
    if lock:
        with transaction.atomic():
            return _resolve_session(token=token, session_id=session_id, lock=True)
    # Non-locking authentication now obtains all eligibility evidence in one
    # statement. No transaction round trip or cached authorization is needed.
    return _resolve_session(token=token, session_id=session_id, lock=False, identity_only=identity_only)


def resolve_committed_read_session(*, session_id, attempt_id=None, question_id=None, include_attempt=False):
    """Internal read path: a fresh autocommit statement or durable read boundary."""
    database = transaction.get_connection()
    if not database.in_atomic_block and not database.get_autocommit():
        raise transaction.TransactionManagementError("A committed read boundary is required.")
    if database.vendor == "postgresql" and attempt_id is not None and not include_attempt:
        # The final authorization statement is executed for every candidate
        # question and navigation read. Reuse only its SQL text, retaining
        # the same fresh snapshot, deferred identity fields and validity check.
        return _postgresql_final_read_session(database, session_id, attempt_id, question_id)
    return _resolve_session(session_id=session_id, lock=False, attempt_id=attempt_id, question_id=question_id, include_attempt=include_attempt)


# Exact equivalent of READ_IDENTITY_FIELDS for the final read projection.
# Preserve deferred fields and the shared validity predicate; no data cache.
_FINAL_READ_FIELDS = (
    ("s", QuickExamSession, ("id", "credential_id", "revoked_at", "expires_at",
                             "credential_version", "configuration_version")),
    ("c", QuickExamCredential, ("id", "candidate_id", "configuration_id", "active",
                                "revoked_at", "expires_at", "version")),
    ("candidate", Candidate, ("id", "status", "institution_id")),
    ("config", QuickExamConfiguration, ("id", "enabled", "session_version", "assessment_id")),
    ("exam", Assessment, ("id", "candidate_access", "institution_id", "show_score_immediately")),
    ("institution", Institution, ("id", "is_active")),
)


# Model.from_db expects the selected values in model concrete-field order
# when materializing deferred instances, not arbitrary SELECT field order.
_FINAL_READ_MODELS = tuple(
    (alias, model, tuple(field.attname for field in model._meta.concrete_fields if field.attname in names))
    for alias, model, names in _FINAL_READ_FIELDS
)
if any(set(actual) != set(expected) for (_, _, actual), (_, _, expected)
       in zip(_FINAL_READ_MODELS, _FINAL_READ_FIELDS)):
    raise RuntimeError("Final committed read field projection does not match model metadata.")


@lru_cache(maxsize=2)
def _final_read_sql(with_question):
    from django.db import connection
    from attempts.models import Attempt, AttemptQuestion
    quote = connection.ops.quote_name
    table = lambda model: quote(model._meta.db_table)
    projection = ", ".join(
        f"{alias}.{quote(model._meta.get_field(name).column)}"
        for alias, model, fields in _FINAL_READ_MODELS for name in fields
    )
    owned = """
        a.id = %s AND a.candidate_id = c.candidate_id
        AND a.assessment_id = config.assessment_id
        AND a.institution_id = exam.institution_id
        AND candidate.status = %s AND institution.is_active
    """
    question = f""", EXISTS (
        SELECT 1 FROM {table(Attempt)} a
        JOIN {table(AttemptQuestion)} aq ON aq.attempt_id = a.id
        WHERE {owned} AND aq.question_id = %s
    )""" if with_question else ""
    return f"""
        SELECT {projection},
            EXISTS (SELECT 1 FROM {table(AssessmentCandidate)} ac
                    WHERE ac.assessment_id = config.assessment_id
                    AND ac.candidate_id = c.candidate_id),
            EXISTS (SELECT 1 FROM {table(Attempt)} a WHERE {owned})
            {question}
        FROM {table(QuickExamSession)} s
        JOIN {table(QuickExamCredential)} c ON c.id = s.credential_id
        JOIN {table(Candidate)} candidate ON candidate.id = c.candidate_id
        JOIN {table(QuickExamConfiguration)} config ON config.id = c.configuration_id
        JOIN {table(Assessment)} exam ON exam.id = config.assessment_id
        JOIN {table(Institution)} institution ON institution.id = exam.institution_id
        WHERE s.id = %s
    """


def _postgresql_final_read_session(database, session_id, attempt_id, question_id):
    params = [attempt_id, Candidate.Status.ACTIVE]
    if question_id is not None:
        params += [attempt_id, Candidate.Status.ACTIVE, question_id]
    params.append(session_id)
    with database.cursor() as cursor:
        cursor.execute(_final_read_sql(question_id is not None), params)
        row = cursor.fetchone()
    if row is None:
        raise AuthenticationFailed(INVALID_SESSION)
    offset, instances = 0, []
    for _, model, fields in _FINAL_READ_MODELS:
        end = offset + len(fields)
        # The same deferred Django model fields are loaded as the previous
        # select_related/only projection; absent fields are not defaulted.
        instances.append(model.from_db(database.alias, fields, row[offset:end]))
        offset = end
    session, credential, candidate, configuration, assessment, institution = instances
    session.credential = credential
    credential.candidate = candidate
    credential.configuration = configuration
    configuration.assessment = assessment
    assessment.institution = institution
    session._assigned_candidate, session._owned_attempt = row[offset:offset + 2]
    if question_id is not None:
        session._owned_question = row[offset + 2]
    # A single common predicate for both ORM and optimized paths. The caller
    # still verifies the original identity, exact attempt/question ownership.
    if not _session_valid(session, timezone.now()):
        raise AuthenticationFailed(INVALID_SESSION)
    return _context(session)


def _resolve_session(*, token=None, session_id=None, lock=False, attempt_id=None, question_id=None, include_attempt=False, identity_only=False):
    if token is not None:
        if not isinstance(token, str) or len(token) != 43 or not token.isascii():
            raise AuthenticationFailed(INVALID_SESSION)
        filters = {"token_digest": token_digest(token)}
    else:
        filters = {"pk": session_id}
    if lock:
        # Only the credential identity is needed before acquiring lifecycle
        # locks. Never hydrate a stale session/credential graph and discard it.
        credential_id = QuickExamSession.objects.filter(**filters).values_list("credential_id", flat=True).first()
        if credential_id is None:
            raise AuthenticationFailed(INVALID_SESSION)
        credential = _locked_credential(credential_id)
        session = QuickExamSession.objects.select_for_update().filter(**filters).first()
        if not credential or not session or session.credential_id != credential.pk:
            raise AuthenticationFailed(INVALID_SESSION)
        session.credential = credential
    else:
        # Eligibility, session versions and optional final attempt/individual
        # question ownership share the SAME committed database snapshot.
        assigned = AssessmentCandidate.objects.filter(
            assessment_id=OuterRef("credential__configuration__assessment_id"),
            candidate_id=OuterRef("credential__candidate_id"),
        )
        queryset = QuickExamSession.objects.select_related(
            "credential__configuration__assessment__institution", "credential__candidate",
        ).annotate(_assigned_candidate=Exists(assigned))
        if identity_only:
            queryset = queryset.only(*READ_IDENTITY_FIELDS)
        if attempt_id is not None:
            from attempts.models import Attempt
            owned = Attempt.objects.filter(
                pk=attempt_id, candidate_id=OuterRef("credential__candidate_id"),
                assessment_id=OuterRef("credential__configuration__assessment_id"),
                institution_id=OuterRef("credential__configuration__assessment__institution_id"),
                candidate__status=Candidate.Status.ACTIVE, institution__is_active=True,
            )
            if include_attempt:
                # Initial committed read: fetch the owned attempt's exact
                # persisted fields in the same statement as fresh session
                # eligibility. Text casts retain datetime/decimal precision
                # when reconstructing a read-only Django model.
                payload = {
                    field.attname: Cast(F(field.attname), TextField()) if field.get_internal_type() in {"DateTimeField", "DecimalField"}
                    else F(field.attname) for field in Attempt._meta.concrete_fields
                }
                queryset = queryset.annotate(_attempt_snapshot=Subquery(
                    owned.order_by().annotate(_payload=JSONObject(**payload)).values("_payload")[:1]
                )).only(*READ_IDENTITY_FIELDS, *ATTEMPT_VIEW_FIELDS)
            else:
                # Final authorization uses the very same validity predicate
                # and ownership evidence, but never reads secret PIN hashes
                # or unrelated candidate/assessment model fields.
                queryset = queryset.annotate(_owned_attempt=Exists(owned)).only(*READ_IDENTITY_FIELDS)
            if question_id is not None:
                queryset = queryset.annotate(_owned_question=Exists(owned.filter(attempt_questions__question_id=question_id)))
        session = queryset.filter(**filters).first()
    if not session or not _session_valid(session, timezone.now()):
        raise AuthenticationFailed(INVALID_SESSION)
    if include_attempt:
        session._owned_attempt = session._attempt_snapshot is not None
    return _context(session)


def session_expiry(credential, now):
    base = max(1, settings.QUICK_EXAM_SESSION_BASE_SECONDS)
    buffer = max(1, settings.QUICK_EXAM_RECOVERY_BUFFER_SECONDS)
    duration = credential.configuration.assessment.duration_minutes * 60
    expires = now + timedelta(seconds=max(base, duration + buffer))
    end = credential.configuration.assessment.end_at
    if end:
        # Recovery may extend beyond the entry window. Only the Attempt Engine
        # decides whether a new start/resume/deadline operation is permissible.
        expires = min(expires, max(now, end) + timedelta(seconds=duration + buffer))
    if credential.expires_at:
        expires = min(expires, credential.expires_at)
    return expires


def audit_session(session, action, **extra):
    configuration = session.credential.configuration
    record_event(institution=configuration.assessment.institution, actor=None,
                 event_type=AuditEvent.Type.MEMBERSHIP_CHANGED, resource=session,
                 metadata={"action": action, "assessment_id": configuration.assessment_id,
                           "configuration_id": configuration.pk, "candidate_id": session.credential.candidate_id, **extra})


def verify_and_create_session(exam_code, candidate_id, pin):
    credential = None
    try:
        normalized = normalize_exam_code(exam_code)
    except DjangoValidationError:
        normalized = None
    if normalized:
        credential = QuickExamCredential.objects.select_related("configuration__assessment__institution", "candidate").filter(
            configuration__exam_code=normalized, candidate__candidate_id=candidate_id.strip(),
        ).first()
    # Always pay the password verification cost, including absent/disabled rows.
    password_matches = check_password(pin, credential.pin_hash if credential else dummy_password_hash())
    if not credential or not password_matches or not _credential_valid(credential, timezone.now()):
        raise AuthenticationFailed(INVALID_DETAILS)
    with transaction.atomic():
        locked = _locked_credential(credential.pk)
        now = timezone.now()
        if not locked or locked.version != credential.version or locked.pin_hash != credential.pin_hash or not _credential_valid(locked, now):
            raise AuthenticationFailed(INVALID_DETAILS)
        return issue_locked_session(locked, now)


def issue_locked_session(locked, now):
    """Caller has locked and revalidated the credential within this transaction."""
    replaced = QuickExamSession.objects.filter(credential=locked, revoked_at__isnull=True).update(revoked_at=now)
    token = secrets.token_urlsafe(32)
    session = QuickExamSession.objects.create(credential=locked, token_digest=token_digest(token),
        credential_version=locked.version, configuration_version=locked.configuration.session_version,
        expires_at=session_expiry(locked, now))
    audit_session(session, "quick_session_created", replaced_sessions=replaced)
    return session, token


@transaction.atomic
def logout_session(token):
    if not isinstance(token, str) or len(token) != 43 or not token.isascii():
        return
    session = QuickExamSession.objects.select_related("credential__configuration__assessment__institution").filter(token_digest=token_digest(token)).first()
    if session:
        credential = _locked_credential(session.credential_id)
        session = QuickExamSession.objects.select_for_update().filter(pk=session.pk).first()
        if session and credential and session.revoked_at is None:
            session.credential = credential
            session.revoked_at = timezone.now()
            session.save(update_fields=("revoked_at",))
            audit_session(session, "quick_session_revoked")
