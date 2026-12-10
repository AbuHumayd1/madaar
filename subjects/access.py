"""Institution subject visibility shared by APIs and relation pickers."""
from institutions.teaching_access import is_institution_teacher, teacher_assignments
from tenants.querysets import can_manage_institution
from .models import Subject


def visible_subjects(user, institution):
    queryset = Subject.objects.filter(institution=institution, owner_scope='institution')
    if not user.is_authenticated or not user.is_active or not institution.is_active or not can_manage_institution(
        user, institution.pk, {'institution_admin', 'teacher', 'examiner'},
    ):
        return queryset.none()
    if is_institution_teacher(user, institution):
        queryset = queryset.filter(pk__in=teacher_assignments(user, institution).filter(
            session__status__in=('planned', 'active'),
        ).values('subject_id'))
    return queryset
