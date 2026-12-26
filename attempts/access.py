from dataclasses import dataclass
from typing import Optional

from accounts.models import User
from assessments.models import Assessment, QuickExamSession
from candidates.models import Candidate
from institutions.models import Institution


@dataclass(frozen=True)
class ExamAccessContext:
    """Server-resolved examination identity, never constructed from request input."""

    access_mode: str
    candidate: Candidate
    assessment: Assessment
    institution: Institution
    user: Optional[User] = None
    quick_session: Optional[QuickExamSession] = None


def validate_quick_context(context):
    # Lazy import keeps the access boundary independent of HTTP authentication.
    from assessments.quick_sessions import resolve_session
    return resolve_session(session_id=context.quick_session.pk, lock=True)


def validate_quick_read_context(context, *, attempt_id=None, question_id=None, include_attempt=False):
    """Fresh committed authorization in a separate, non-locking transaction.

    Durable boundaries prevent an outer repeatable-read snapshot from hiding
    invalidation. Django TestCase permits its own rollback-only outer wrapper.
    """
    from django.db import transaction
    from rest_framework.exceptions import AuthenticationFailed, NotFound
    from assessments.quick_sessions import INVALID_SESSION, resolve_committed_read_session

    with transaction.atomic(durable=True):
        fresh = resolve_committed_read_session(session_id=context.quick_session.pk, attempt_id=attempt_id, question_id=question_id, include_attempt=include_attempt)
        if (fresh.candidate.pk, fresh.assessment.pk, fresh.institution.pk) != (
            context.candidate.pk, context.assessment.pk, context.institution.pk,
        ):
            raise AuthenticationFailed(INVALID_SESSION)
        if attempt_id is not None and not fresh.quick_session._owned_attempt:
            raise NotFound()
        if question_id is not None and not fresh.quick_session._owned_question:
            raise NotFound()
        return fresh
