"""Explicit academic assignments for tests using the teacher access policy."""
from datetime import date

from groups.models import Group
from institutions.academic_models import AcademicSession, TeachingAssignment, Enrolment
from tenants.models import InstitutionMembership


def assign_teacher(user, institution, subjects, group=None, candidates=()):
    membership = InstitutionMembership.objects.get(user=user, institution=institution, role="teacher")
    session, _ = AcademicSession.objects.get_or_create(
        institution=institution, name="Test academic session",
        defaults={"start_date": date(2025, 1, 1), "end_date": date(2030, 12, 31), "status": "active"},
    )
    if group is None:
        group, _ = Group.objects.get_or_create(institution=institution, code="TEST-CLASS", defaults={"name": "Test class"})
    for subject in subjects:
        TeachingAssignment.objects.get_or_create(
            institution=institution, teacher=membership, subject=subject, group=group, session=session,
        )
    for candidate in candidates:
        Enrolment.objects.get_or_create(
            institution=institution, candidate=candidate, session=session, group=group,
            start_date=session.start_date,
        )
    return group
