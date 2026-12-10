from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from audit.models import AuditEvent
from audit.services import record_event
from institutions.entitlements import require_capability
from institutions.learning_context import validate_learning_context
from institutions.models import Institution
from institutions.teaching_access import is_institution_administrator, teacher_assignments
from tenants.querysets import can_manage_institution
from .models import CurriculumVersion, CurriculumObjective, CurriculumAllocation


def require_curriculum_access(actor, institution, *, manage=False):
    roles = {'institution_admin'} if manage else {'institution_admin', 'teacher'}
    if not actor.is_authenticated or not actor.is_active or not institution.is_active or not can_manage_institution(actor, institution.pk, roles):
        raise PermissionDenied('You do not have access to this learning activity.')
    require_capability(institution, 'curriculum')


def visible_allocations(actor, institution):
    require_curriculum_access(actor, institution)
    rows = CurriculumAllocation.objects.filter(institution=institution, curriculum__institution=institution)
    if not is_institution_administrator(actor, institution):
        assignments = teacher_assignments(actor, institution).filter(
            session_id=OuterRef('session_id'), group_id=OuterRef('group_id'),
            subject_id=OuterRef('curriculum__subject_id'),
        ).filter(Q(period__isnull=True) | Q(period_id=OuterRef('period_id')))
        rows = rows.filter(curriculum__status='published', session__status__in=('planned', 'active'),
            group__is_active=True, curriculum__subject__is_active=True).annotate(
                authorised=Exists(assignments)).filter(authorised=True)
    return rows


def visible_curricula(actor, institution):
    require_curriculum_access(actor, institution)
    rows = CurriculumVersion.objects.filter(institution=institution)
    if not is_institution_administrator(actor, institution):
        rows = rows.filter(pk__in=visible_allocations(actor, institution).values('curriculum_id'))
    return rows


def audit(actor, row, action):
    record_event(institution=row.institution, actor=actor,
        event_type=AuditEvent.Type.INSTITUTION_CORE_CHANGED, resource=row,
        metadata={'action': action, 'module': 'curriculum'})


@transaction.atomic
def create_curriculum(actor, institution, *, title, subject, objectives):
    require_curriculum_access(actor, institution, manage=True)
    Institution.objects.select_for_update().get(pk=institution.pk)
    row = CurriculumVersion.objects.create(institution=institution, title=title, subject=subject)
    for values in objectives:
        CurriculumObjective.objects.create(institution=institution, curriculum=row, **values)
    audit(actor, row, 'curriculum_created')
    return row


@transaction.atomic
def edit_curriculum(actor, institution, pk, *, title, subject, objectives):
    require_curriculum_access(actor, institution, manage=True)
    Institution.objects.select_for_update().get(pk=institution.pk)
    row = CurriculumVersion.objects.get(pk=pk, institution=institution)
    if row.status != 'draft' or row.subject_id != subject.pk:
        raise ValidationError('Edit a draft within its existing subject, or create a new revision.')
    row.title = title
    row.save()
    for objective in row.objectives.all():
        objective.delete()
    for values in objectives:
        CurriculumObjective.objects.create(institution=institution, curriculum=row, **values)
    audit(actor, row, 'curriculum_draft_updated')
    return row


@transaction.atomic
def publish_curriculum(actor, institution, pk):
    require_curriculum_access(actor, institution, manage=True)
    Institution.objects.select_for_update().get(pk=institution.pk)
    row = CurriculumVersion.objects.select_for_update().get(pk=pk, institution=institution)
    if row.status != 'draft':
        raise ValidationError('This curriculum has already been published.')
    if not row.subject.is_active:
        raise ValidationError({'subject': 'Publish curriculum for an active subject.'})
    for objective in row.objectives.select_related('topic'):
        if objective.topic_id and not objective.topic.is_active:
            raise ValidationError({'objectives': 'Use active topics before publishing.'})
        objective.topic_name = objective.topic.name if objective.topic_id else ''
        objective.save()
    row.status, row.published_at = 'published', timezone.now()
    row.save()
    audit(actor, row, 'curriculum_published')
    return row


@transaction.atomic
def revise_curriculum(actor, institution, pk):
    require_curriculum_access(actor, institution, manage=True)
    Institution.objects.select_for_update().get(pk=institution.pk)
    source = CurriculumVersion.objects.get(pk=pk, institution=institution)
    if source.status != 'published':
        raise ValidationError('Only published curriculum needs a new revision.')
    latest = CurriculumVersion.objects.filter(family=source.family).order_by('-revision').first()
    row = CurriculumVersion.objects.create(institution=institution, family=source.family,
        revision=latest.revision + 1, title=source.title, subject=source.subject)
    for objective in source.objectives.all():
        CurriculumObjective.objects.create(institution=institution, curriculum=row,
            code=objective.code, title=objective.title, description=objective.description,
            topic=objective.topic, position=objective.position)
    audit(actor, row, 'curriculum_revision_created')
    return row


@transaction.atomic
def link_curriculum(actor, institution, *, curriculum, session, group, period=None):
    require_curriculum_access(actor, institution, manage=True)
    Institution.objects.select_for_update().get(pk=institution.pk)
    curriculum = CurriculumVersion.objects.get(pk=curriculum.pk, institution=institution)
    context = validate_learning_context(actor=actor, institution=institution, session=session,
        group=group, subject=curriculum.subject, period=period)
    row = CurriculumAllocation.objects.create(institution=institution, curriculum=curriculum,
        session=context.session, group=context.group, period=context.period)
    audit(actor, row, 'curriculum_class_linked')
    return row
