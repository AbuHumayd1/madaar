"""Who may see which assessment intelligence. Unknown roles fail closed.

Administrators and examiners see their institution. Teachers see only the
subject/class pairs they are assigned to teach (and exams they created).
"""
from django.db.models import Q
from rest_framework.exceptions import NotFound, PermissionDenied

from assessments.models import Assessment
from institutions.permissions import is_platform_administrator
from institutions.teaching_access import teacher_assignments, teacher_enrolments
from tenants.querysets import resolve_institution_context

VIEW_ROLES = {"platform_admin", "institution_admin", "examiner", "teacher"}
OVERSIGHT_ROLES = {"platform_admin", "institution_admin", "examiner"}
APPROVE_ROLES = {"platform_admin", "institution_admin"}


class Viewer:
    def __init__(self, request):
        self.user = request.user
        self.institution = resolve_institution_context(request, VIEW_ROLES)
        self.platform = is_platform_administrator(self.user)
        roles = set(self.user.institution_memberships.filter(
            institution=self.institution, is_active=True, institution__is_active=True,
        ).values_list("role", flat=True))
        if self.platform:
            roles.add("platform_admin")
        self.roles = roles & VIEW_ROLES
        if not self.roles:
            raise PermissionDenied("You do not have permission to view assessment insights.")

    @property
    def oversight(self):
        return bool(self.roles & OVERSIGHT_ROLES)

    @property
    def can_approve(self):
        return bool(self.roles & APPROVE_ROLES)

    @property
    def sees_answer_key(self):
        # Managed examinations keep question content with the platform team.
        return self.platform or self.institution.workspace_mode != "managed_exam"

    def require(self, roles):
        if not self.roles & roles:
            raise PermissionDenied("You do not have permission to perform this action.")

    def assessments(self):
        queryset = Assessment.objects.filter(institution=self.institution)
        if self.oversight:
            return queryset
        visible = Q(created_by=self.user)
        pairs = teacher_assignments(self.user, self.institution).values_list("subject_id", "group_id").distinct()
        for subject_id, group_id in pairs:
            visible |= Q(subject_id=subject_id, group_id=group_id)
        return queryset.filter(visible)

    def assessment(self, pk):
        assessment = self.assessments().select_related("subject", "group", "institution").filter(pk=pk).first()
        if assessment is None:
            raise NotFound()
        return assessment

    def learner_filter(self):
        """Restriction on candidate ids, or None when every learner is visible."""
        if self.oversight:
            return None
        return teacher_enrolments(self.user, self.institution).values("candidate_id")
