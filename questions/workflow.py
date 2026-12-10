"""Shared, audited question transitions and atomic institution bulk approval."""
from types import SimpleNamespace

from django.core.exceptions import ValidationError as ModelValidationError
from django.db import transaction
from rest_framework.exceptions import PermissionDenied, ValidationError

from audit.services import record_event
from institutions.workspace_access import enforce_workspace_mode
from .models import Question
from .tenancy import APPROVE_ROLES, has_question_role


def apply_transition(question, *, actor, allowed_from, to_status, set_reviewer=False):
    """Caller holds the family/root and question locks in an atomic transaction."""
    if question.status not in allowed_from:
        raise ValidationError({'status': f'Cannot transition a {question.status} question to {to_status}.'})
    question.status = to_status
    if set_reviewer:
        question.reviewed_by = actor
    try:
        question.save(update_fields=('status', 'reviewed_by', 'updated_at'))
    except ModelValidationError as error:
        raise ValidationError(error.messages) from error
    record_event(institution=question.institution, actor=actor,
        event_type='question_revision_retired' if to_status == Question.Status.ARCHIVED else 'question_workflow_changed',
        resource=question, metadata={'status': to_status, 'revision_number': question.revision_number})
    return question


@transaction.atomic
def transition_question(question, **kwargs):
    Question.objects.select_for_update().filter(revision_family=question.revision_family, revision_number=1).first()
    current = Question.objects.select_for_update().get(pk=question.pk)
    return apply_transition(current, **kwargs)


def parse_question_ids(data):
    if not isinstance(data, dict) or set(data) != {'question_ids'}:
        raise ValidationError({'question_ids': 'Provide only a question_ids list.'})
    ids = data['question_ids']
    if not isinstance(ids, list) or not ids or len(ids) > 2000:
        raise ValidationError({'question_ids': 'Select between 1 and 2000 question IDs.'})
    if any(type(value) is not int or value < 1 or value > 9223372036854775807 for value in ids):
        raise ValidationError({'question_ids': 'Use positive integer question IDs.'})
    return sorted(set(ids))


@transaction.atomic
def bulk_approve_questions(*, question_ids, institution, actor):
    # Also protect direct service callers; collection permission alone is not tenant authority.
    if institution is None or not has_question_role(actor, institution.pk, APPROVE_ROLES):
        raise PermissionDenied()
    enforce_workspace_mode(SimpleNamespace(user=actor, headers={'X-Institution-ID': str(institution.pk)},
        query_params={}, method='POST'), 'questions')
    ids = parse_question_ids({'question_ids': question_ids})
    scoped = Question.objects.filter(owner_scope='institution', institution=institution, pk__in=ids)
    identities = list(scoped.values('pk', 'revision_family'))
    missing = sorted(set(ids) - {row['pk'] for row in identities})
    if missing:
        # Foreign and nonexistent IDs receive the same response: no cross-tenant disclosure.
        raise ValidationError({'question_ids': 'Some questions are unavailable in the selected institution.',
            'unavailable_question_ids': missing})
    families = {row['revision_family'] for row in identities}
    # Same root-before-revision ordering as individual transitions/revision creation.
    # A stable order serializes overlapping batches and avoids inverse batch lock order.
    list(Question.objects.select_for_update().filter(revision_family__in=families, revision_number=1).order_by('pk'))
    questions = list(scoped.select_for_update().prefetch_related('institution', 'subject', 'topic',
        'created_by', 'reviewed_by').order_by('pk'))
    missing = sorted(set(ids) - {question.pk for question in questions})
    if missing:
        raise ValidationError({'unavailable_question_ids': missing})
    blockers = []
    for question in questions:
        if question.status not in {Question.Status.DRAFT, Question.Status.REVIEW, Question.Status.APPROVED}:
            blockers.append({'question_id': question.pk, 'detail': 'Only Draft, In Review or Approved questions can be bulk approved.'})
            continue
        try:
            question.validate_integrity()
            if question.status != Question.Status.APPROVED:
                question.validate_objective_options()
        except ModelValidationError as error:
            blockers.append({'question_id': question.pk, 'detail': error.messages})
    if blockers:
        raise ValidationError({'detail': 'No questions were approved. Correct the blocking questions and retry.',
            'blocking_questions': blockers})
    already_approved = 0
    for question in questions:
        if question.status == Question.Status.APPROVED:
            already_approved += 1
            continue
        try:
            if question.status == Question.Status.DRAFT:
                apply_transition(question, actor=actor, allowed_from={Question.Status.DRAFT}, to_status=Question.Status.REVIEW)
            apply_transition(question, actor=actor, allowed_from={Question.Status.REVIEW},
                to_status=Question.Status.APPROVED, set_reviewer=True)
        except ValidationError as error:
            # The outer transaction rolls back every transition and audit, including late failures.
            raise ValidationError({'detail': 'No questions were approved. Correct the blocking question and retry.',
                'blocking_questions': [{'question_id': question.pk, 'detail': error.detail}]}) from error
    return {'requested': len(ids), 'approved': len(ids) - already_approved,
        'already_approved': already_approved, 'failed': 0}
