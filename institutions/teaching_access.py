from django.db.models import Exists, OuterRef, Q

from institutions.academic_models import Enrolment, TeachingAssignment
from institutions.permissions import is_platform_administrator


def is_institution_administrator(user, institution):
    return is_platform_administrator(user) or user.institution_memberships.filter(
        institution=institution,
        is_active=True,
        institution__is_active=True,
        role__in=("platform_admin", "institution_admin"),
    ).exists()


def is_institution_teacher(user, institution):
    return user.institution_memberships.filter(
        institution=institution,
        is_active=True,
        institution__is_active=True,
        role="teacher",
    ).exists() and not is_institution_administrator(user, institution)


def teacher_assignments(user, institution):
    return TeachingAssignment.objects.filter(
        institution=institution,
        teacher__user=user,
        teacher__role="teacher",
        teacher__is_active=True,
        teacher__user__is_active=True,
        is_active=True,
        group__is_active=True,
        subject__is_active=True,
    )


def teacher_enrolments(user, institution):
    assignment = teacher_assignments(user, institution).filter(
        group_id=OuterRef("group_id"),
        session_id=OuterRef("session_id"),
    ).filter(
        Q(period__isnull=True) | Q(period_id=OuterRef("period_id")),
    )
    return Enrolment.objects.filter(
        institution=institution,
        status=Enrolment.Status.ACTIVE,
        candidate__status="active",
        candidate__institution=institution,
        group__is_active=True,
        session__status__in=("planned", "active"),
    ).annotate(
        has_teacher_assignment=Exists(assignment),
    ).filter(
        has_teacher_assignment=True,
    )
