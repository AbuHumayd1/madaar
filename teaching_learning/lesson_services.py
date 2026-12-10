"""Transactional lesson lifecycle; role checks and entitlement checks are independent."""
from django.db import transaction
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, PermissionDenied, ValidationError

from academic_operations.services import institution_today
from institutions.academic_models import AcademicPeriod, TeachingAssignment
from institutions.learning_context import validate_learning_context
from institutions.models import Institution
from institutions.teaching_access import is_institution_administrator
from tenants.models import InstitutionMembership
from .models import (CurriculumAllocation, CurriculumObjective, SchemeOfWork, SchemeItem,
    SchemeItemObjective, LessonPlan, LessonPlanObjective, LessonDelivery, LessonDeliveryObjective)
from .services import require_curriculum_access, visible_allocations, audit


class Conflict(APIException):
    status_code = 409
    default_detail = 'This record has changed. Reload before trying again.'
    default_code = 'stale_version'


def lock(actor, institution):
    institution = Institution.objects.select_for_update().get(pk=institution.pk)
    actor = get_user_model().objects.filter(pk=actor.pk, is_active=True).first() if actor.is_authenticated else None
    if actor is None:
        raise PermissionDenied('An active account is required.')
    return actor, institution


def allocation_for(actor, institution, pk, *, historical=False):
    require_curriculum_access(actor, institution)
    if not str(pk).isdecimal():
        raise NotFound()
    if historical and not is_institution_administrator(actor, institution):
        raise PermissionDenied('Only administrators may record historical teaching.')
    rows = CurriculumAllocation.objects.filter(institution=institution) if historical else visible_allocations(actor, institution)
    row = rows.select_related('curriculum__subject', 'session', 'period', 'group').filter(pk=pk).first()
    if not row:
        raise NotFound()
    validate_learning_context(actor=actor, institution=institution, session=row.session,
        period=row.period, group=row.group, subject=row.curriculum.subject, historical=historical)
    return row


def responsible_teacher(actor, institution, allocation, teacher_id=None, *, historical=False):
    admin = is_institution_administrator(actor, institution)
    rows = InstitutionMembership.objects.filter(institution=institution, role='teacher')
    if not admin:
        rows = rows.filter(user=actor, is_active=True, user__is_active=True)
    teacher = rows.filter(pk=teacher_id).first() if teacher_id else rows.filter(user=actor).first()
    if not teacher:
        raise ValidationError({'teacher': 'Select an authorised teacher.'})
    assignments = TeachingAssignment.objects.filter(institution=institution, teacher=teacher,
        session=allocation.session, group=allocation.group, subject=allocation.curriculum.subject)
    assignments = assignments.filter(Q(period__isnull=True) | Q(period=allocation.period)) if allocation.period_id else assignments.filter(period__isnull=True)
    if not historical:
        assignments = assignments.filter(is_active=True, teacher__is_active=True, teacher__user__is_active=True)
    if not assignments.exists():
        raise ValidationError({'teacher': 'No teaching assignment supports this attribution.'})
    return teacher


def visible_records(model, actor, institution):
    require_curriculum_access(actor, institution)
    rows = model.objects.filter(institution=institution, allocation__in=visible_allocations(actor, institution))
    if not is_institution_administrator(actor, institution):
        rows = rows.filter(teacher__user=actor)
    return rows


def owned_record(model, actor, institution, pk, *, historical=False):
    require_curriculum_access(actor, institution)
    if not str(pk).isdecimal():
        raise NotFound()
    row = model.objects.filter(institution=institution, pk=pk).first()
    if not row:
        raise NotFound()
    allocation_for(actor, institution, row.allocation_id, historical=historical)
    if not is_institution_administrator(actor, institution) and row.teacher.user_id != actor.pk:
        raise NotFound()
    return row


def objectives(institution, allocation, ids, *, required=True):
    if len(ids) != len(set(ids)):
        raise ValidationError({'objectives': 'Duplicate objectives are not allowed.'})
    rows = list(CurriculumObjective.objects.filter(institution=institution, curriculum=allocation.curriculum, pk__in=ids))
    if len(rows) != len(ids) or required and not rows:
        raise ValidationError({'objectives': 'Select objectives from this exact allocated curriculum.'})
    return rows


def check_version(row, version):
    if row.version != version:
        raise Conflict()


def date_in_context(allocation, value):
    scope = allocation.period or allocation.session
    if not scope.start_date <= value <= scope.end_date:
        raise ValidationError({'date': 'Choose a date within the allocated academic context.'})


def replace_links(model, row, field, values):
    for link in row.objective_links.all():
        link.delete()
    for objective in values:
        model.objects.create(institution=row.institution, **{field: row}, objective=objective)


@transaction.atomic
def save_scheme(actor, institution, data, pk=None):
    actor, institution = lock(actor, institution)
    data = dict(data)
    if pk:
        row = owned_record(SchemeOfWork, actor, institution, pk)
        allocation_for(actor, institution, row.allocation_id)
        check_version(row, data.pop('version'))
        if row.status != 'draft':
            raise ValidationError({'status': 'Ready schemes cannot be edited.'})
        row.title = data['title']
        row.version += 1
        row.save()
    else:
        allocation = allocation_for(actor, institution, data['allocation'])
        teacher = responsible_teacher(actor, institution, allocation, data.get('teacher'))
        row = SchemeOfWork.objects.create(institution=institution, allocation=allocation, teacher=teacher,
            created_by=actor, title=data['title'])
    # Stable item IDs avoid breaking existing plan references. Temporary positions
    # avoid collisions during a swap; the transaction rolls back on any error.
    items = data.get('items', [])
    existing = {item.pk: item for item in row.items.all()}
    retained = [item['id'] for item in items if item.get('id')]
    if len(retained) != len(set(retained)) or any(pk not in existing for pk in retained):
        raise ValidationError({'items': 'Invalid scheme item identifiers.'})
    for item in existing.values():
        item.position += 1000000
        item.save()
    for item_id, item in existing.items():
        if item_id not in retained:
            item.delete()
    for position, values in enumerate(items, 1):
        item = existing[values['id']] if values.get('id') else SchemeItem(institution=institution, scheme=row)
        item.position, item.title = position, values['title']
        item.target_date, item.notes = values.get('target_date'), values.get('notes', '')
        item.save()
        replace_links(SchemeItemObjective, item, 'item', objectives(institution, row.allocation, values['objectives']))
    audit(actor, row, 'scheme_updated' if pk else 'scheme_created')
    return row


@transaction.atomic
def ready_scheme(actor, institution, pk, version):
    actor, institution = lock(actor, institution)
    row = owned_record(SchemeOfWork, actor, institution, pk)
    check_version(row, version)
    if row.status != 'draft' or not row.items.exists() or row.items.filter(objective_links__isnull=True).exists():
        raise ValidationError({'status': 'A draft scheme must have items before readiness.'})
    row.status, row.version = 'ready', row.version + 1
    row.save()
    audit(actor, row, 'scheme_ready')
    return row


PLAN_CONTENT = ('title', 'intended_date', 'scheme_item', 'learning_intentions', 'activities', 'resource_notes', 'assessment_approach')


@transaction.atomic
def save_plan(actor, institution, data, pk=None):
    actor, institution = lock(actor, institution)
    if pk:
        row = owned_record(LessonPlan, actor, institution, pk)
        check_version(row, data['version'])
        if row.status != 'draft':
            raise ValidationError({'status': 'Create a revision to change a ready or used plan.'})
        row.version += 1
    else:
        allocation = allocation_for(actor, institution, data['allocation'])
        row = LessonPlan(institution=institution, allocation=allocation,
            teacher=responsible_teacher(actor, institution, allocation, data.get('teacher')),
            created_by=actor, revision_by=actor)
    for key in PLAN_CONTENT:
        value = data.get(key, None if key == 'scheme_item' else '')
        if key == 'scheme_item':
            value = SchemeItem.objects.filter(pk=value, institution=institution, scheme__allocation=row.allocation, scheme__teacher=row.teacher).first() if value else None
            if data.get(key) and not value:
                raise ValidationError({'scheme_item': 'Choose an item from this teacher’s allocated scheme.'})
        setattr(row, key, value)
    row.save()
    replace_links(LessonPlanObjective, row, 'plan', objectives(institution, row.allocation, data['objectives']))
    audit(actor, row, 'lesson_plan_updated' if pk else 'lesson_plan_created')
    return row


@transaction.atomic
def ready_plan(actor, institution, pk, version):
    actor, institution = lock(actor, institution)
    row = owned_record(LessonPlan, actor, institution, pk)
    check_version(row, version)
    if row.status != 'draft' or not all((row.title.strip(), row.learning_intentions.strip(), row.activities.strip(), row.assessment_approach.strip(), row.objective_links.exists())):
        raise ValidationError({'status': 'Readiness requires a draft, intentions, activities, assessment approach and objectives.'})
    row.status, row.ready_at, row.version = 'ready', timezone.now(), row.version + 1
    row.save()
    audit(actor, row, 'lesson_plan_ready')
    return row


@transaction.atomic
def revise_plan(actor, institution, pk, version, reason):
    actor, institution = lock(actor, institution)
    reason = reason.strip()
    if not reason:
        raise ValidationError({'reason': 'A revision reason is required.'})
    old = owned_record(LessonPlan, actor, institution, pk)
    check_version(old, version)
    if old.status != 'ready':
        raise ValidationError({'status': 'Only ready/used plans need a revision.'})
    if LessonPlan.objects.filter(previous=old).exists():
        raise Conflict()
    row = LessonPlan.objects.create(institution=institution, allocation=old.allocation, teacher=old.teacher,
        created_by=old.created_by, revision_by=actor, revision_reason=reason, family=old.family,
        revision=old.revision + 1, previous=old, **{key: getattr(old, key) for key in PLAN_CONTENT})
    replace_links(LessonPlanObjective, row, 'plan', [link.objective for link in old.objective_links.all()])
    audit(actor, row, 'lesson_plan_revised')
    return row


@transaction.atomic
def record_delivery(actor, institution, data, pk=None, *, void=False):
    actor, institution = lock(actor, institution)
    admin = is_institution_administrator(actor, institution)
    old = None
    if pk:
        # Only admins may enter this historical route; a teacher still needs
        # current assignment authority, even when correcting their own record.
        old = owned_record(LessonDelivery, actor, institution, pk, historical=admin)
        if old.voided or LessonDelivery.objects.filter(previous=old).exists():
            raise Conflict()
        allocation = allocation_for(actor, institution, old.allocation_id, historical=admin)
        teacher = old.teacher
        responsible_teacher(actor, institution, allocation, teacher.pk, historical=admin)
    else:
        allocation = allocation_for(actor, institution, data['allocation'], historical=admin)
        if admin and not data.get('teacher'):
            raise ValidationError({'teacher': 'Administrators must explicitly select the actual teacher.'})
        teacher = responsible_teacher(actor, institution, allocation, data.get('teacher'), historical=admin)
    reason = data.get('reason', '').strip()
    if void:
        values = {key: getattr(old, key) for key in ('delivery_date', 'start_time', 'end_time', 'notes', 'plan')}
        selected = []
    else:
        values = {key: data.get(key) for key in ('delivery_date', 'start_time', 'end_time')}
        values['notes'] = data.get('notes', '')
        plan_id = data.get('plan')
        values['plan'] = LessonPlan.objects.filter(pk=plan_id, institution=institution, allocation=allocation, teacher=teacher, status='ready').first() if plan_id else None
        if plan_id and not values['plan']:
            raise ValidationError({'plan': 'Select this teacher’s ready plan in this allocation.'})
        selected = objectives(institution, allocation, data['objectives'])
    today = institution_today(institution)
    if values['delivery_date'] > today:
        raise ValidationError({'delivery_date': 'Future delivery dates are not allowed.'})
    date_in_context(allocation, values['delivery_date'])
    if (pk or admin or values['delivery_date'] < today or allocation.session.status == 'closed') and not reason:
        raise ValidationError({'reason': 'A reason is required for corrections, voids, backdating and administrator recording.'})
    start, end = values['start_time'], values['end_time']
    if (start is None) != (end is None) or start is not None and end <= start:
        raise ValidationError({'end_time': 'Supply both times with end after start; overnight delivery is not supported.'})
    row = LessonDelivery.objects.create(institution=institution, allocation=allocation, teacher=teacher,
        recorded_by=actor, previous=old, voided=void, reason=reason, **values)
    row._writing_objectives = True
    for objective in selected:
        LessonDeliveryObjective.objects.create(institution=institution, delivery=row, objective=objective)
    row._writing_objectives = False
    action = 'lesson_delivery_voided' if void else 'lesson_delivery_corrected' if pk else 'lesson_delivery_recorded'
    audit(actor, row, action)
    if admin:
        audit(actor, row, 'administrator_historical_correction' if pk and allocation.session.status == 'closed'
            else 'administrator_late_recording' if not pk and (values['delivery_date'] < today or allocation.session.status == 'closed')
            else 'administrator_lesson_recording')
    return row


def coverage(actor, institution, allocation_id, period_id=None, scheme_id=None):
    allocation = allocation_for(actor, institution, allocation_id, historical=is_institution_administrator(actor, institution))
    rows = LessonDelivery.objects.filter(institution=institution, allocation=allocation, successor__isnull=True, voided=False)
    if period_id:
        if not str(period_id).isdecimal():
            raise ValidationError({'period': 'Choose a valid reporting period.'})
        period = AcademicPeriod.objects.filter(pk=period_id, institution=institution, session=allocation.session).first()
        if not period or allocation.period_id and period.pk != allocation.period_id:
            raise ValidationError({'period': 'Choose a reporting period in this allocation’s session.'})
        rows = rows.filter(delivery_date__range=(period.start_date, period.end_date))
    all_ids = set(CurriculumObjective.objects.filter(institution=institution, curriculum=allocation.curriculum).values_list('pk', flat=True))
    taught = set(LessonDeliveryObjective.objects.filter(institution=institution, delivery__in=rows).values_list('objective_id', flat=True)) & all_ids
    planned = set(LessonPlanObjective.objects.filter(institution=institution, plan__allocation=allocation).values_list('objective_id', flat=True)) & all_ids
    result = {'institution': institution.pk, 'allocation': allocation.pk, 'total': len(all_ids), 'taught': len(taught),
        'remaining': len(all_ids - taught), 'percentage': round(len(taught) * 100 / len(all_ids), 1) if all_ids else None,
        'objectives': [{'id': obj.pk, 'title': obj.title, 'planned': obj.pk in planned, 'taught': obj.pk in taught}
            for obj in CurriculumObjective.objects.filter(pk__in=all_ids).order_by('position')]}
    if scheme_id:
        scheme = owned_record(SchemeOfWork, actor, institution, scheme_id, historical=is_institution_administrator(actor, institution))
        if scheme.allocation_id != allocation.pk:
            raise ValidationError({'scheme': 'Choose a scheme in this allocation.'})
        ids = set(SchemeItemObjective.objects.filter(item__scheme=scheme).values_list('objective_id', flat=True))
        result['scheme_progress'] = {'scheme': scheme.pk, 'total': len(ids), 'taught': len(ids & taught),
            'percentage': round(len(ids & taught) * 100 / len(ids), 1) if ids else None}
    return result
