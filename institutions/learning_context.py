"""Role/ownership validation only; callers must check their module entitlement.

No request data is trusted as an academic object. Resolve IDs afresh, including
when a caller supplies a model instance. Historical context is admin-only and
must be explicitly requested. Call within a transaction when persisting work.
"""
from dataclasses import dataclass

from rest_framework.exceptions import PermissionDenied, ValidationError

from candidates.models import Candidate
from groups.models import Group
from subjects.models import Subject
from tenants.querysets import can_manage_institution
from .academic_models import AcademicPeriod, AcademicSession, Enrolment, TeachingAssignment
from .models import Institution
from .permissions import is_platform_administrator
from .teaching_access import is_institution_administrator, teacher_assignments


@dataclass(frozen=True)
class LearningContext:
    institution: Institution
    session: AcademicSession
    group: Group
    subject: Subject
    period: AcademicPeriod | None
    assignment: TeachingAssignment | None
    learner: Candidate | None
    enrolment: Enrolment | None


def _resolve(model, value, field, **scope):
    pk = getattr(value, 'pk', value)
    if isinstance(pk, bool) or not str(pk).isdecimal():
        raise ValidationError({field: 'Select a valid record.'})
    record = model.objects.filter(pk=pk, **scope).first()
    if record is None:
        raise ValidationError({field: 'Select a record in the authorised academic context.'})
    return record


def validate_learning_context(*, actor, institution, session, group, subject,
                              period=None, assignment=None, learner=None,
                              enrolment=None, historical=False):
    institution = _resolve(Institution, institution, 'institution', is_active=True)
    if not actor.is_authenticated or not actor.is_active or not can_manage_institution(
        actor, institution.pk, {'institution_admin', 'teacher'},
    ):
        raise PermissionDenied('An active teaching or administrator role is required.')
    administrator = is_platform_administrator(actor) or is_institution_administrator(actor, institution)
    if historical and not administrator:
        raise PermissionDenied('Historical learning context requires administrator authority.')
    session = _resolve(AcademicSession, session, 'session', institution=institution)
    group = _resolve(Group, group, 'group', institution=institution)
    subject = _resolve(Subject, subject, 'subject', institution=institution, owner_scope='institution')
    if not historical and (session.status == 'closed' or not group.is_active or not subject.is_active):
        raise ValidationError('Operational learning context requires an open session and active class and subject.')
    if period is not None:
        period = _resolve(AcademicPeriod, period, 'period', institution=institution, session=session)
    scope = dict(institution=institution, session=session, group=group, subject=subject)
    assignments = TeachingAssignment.objects.filter(**scope) if administrator else teacher_assignments(actor, institution).filter(**scope)
    if not historical:
        assignments = assignments.filter(is_active=True, teacher__is_active=True,
            teacher__role='teacher', teacher__user__is_active=True)
    # A period-specific responsibility never authorises a whole-session action.
    if period is None:
        assignments = assignments.filter(period__isnull=True)
    else:
        from django.db.models import Q
        assignments = assignments.filter(Q(period__isnull=True) | Q(period=period))
    if assignment is not None:
        assignment = _resolve(TeachingAssignment, assignment, 'assignment', pk__in=assignments.values('pk'))
    elif not administrator:
        assignment = assignments.order_by('pk').first()
        if assignment is None:
            raise PermissionDenied('No active teaching assignment authorises this context.')
    resolved_enrolment = None
    if learner is not None:
        learner = _resolve(Candidate, learner, 'learner', institution=institution)
    if learner is not None or enrolment is not None:
        placements = Enrolment.objects.filter(institution=institution, session=session, group=group)
        if learner is not None:
            placements = placements.filter(candidate=learner)
        if period is None:
            placements = placements.filter(period__isnull=True)
        else:
            from django.db.models import Q
            placements = placements.filter(Q(period__isnull=True) | Q(period=period))
        if not historical:
            placements = placements.filter(status='active', candidate__status='active')
        if enrolment is not None:
            resolved_enrolment = _resolve(Enrolment, enrolment, 'enrolment', pk__in=placements.values('pk'))
        else:
            resolved_enrolment = placements.order_by('-start_date', '-pk').first()
            if resolved_enrolment is None:
                raise ValidationError({'learner': 'No eligible enrolment exists in this context.'})
        learner = _resolve(Candidate, resolved_enrolment.candidate_id, 'learner', institution=institution)
    return LearningContext(institution, session, group, subject, period, assignment, learner, resolved_enrolment)
