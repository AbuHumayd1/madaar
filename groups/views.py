from institutions.workspace_access import WorkspaceAccessMixin
from audit.models import AuditEvent
from audit.services import record_event
from institutions.models import Institution
from rest_framework import viewsets
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from tenants.permissions import CanManageGroups
from tenants.querysets import resolve_institution_context
from institutions.teaching_access import is_institution_teacher, teacher_assignments
from .models import Group
from .serializers import GroupSerializer


class GroupDeletionConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = {
        "code": "group_has_academic_history",
        "detail": "This class is linked to learners, assignments, schedules, attendance, or assessments. Deactivate it instead.",
    }


class GroupViewSet(WorkspaceAccessMixin, viewsets.ModelViewSet):
    workspace_module = "groups"
    serializer_class = GroupSerializer
    permission_classes = [CanManageGroups]
    def get_institution(self):
        roles = {'institution_admin', 'teacher', 'examiner'} if self.request.method in ('GET', 'HEAD', 'OPTIONS') else {'institution_admin'}
        return resolve_institution_context(self.request, roles)
    def get_queryset(self):
        institution = self.get_institution()
        groups = Group.objects.filter(institution=institution)
        if is_institution_teacher(self.request.user, institution):
            groups = groups.filter(
                pk__in=teacher_assignments(self.request.user, institution).values("group_id")
            )
        return groups
    def perform_create(self, serializer):
        selected = self.get_institution()
        if 'institution' in self.request.data and str(self.request.data['institution']) != str(selected.pk):
            raise ValidationError({'institution': 'Use the selected workspace.'})
        try:
            with transaction.atomic():
                serializer.save(institution=selected)
        except IntegrityError:
            raise ValidationError({'code': 'This group code already exists in the selected institution.'})
    def perform_update(self, serializer):
        if "institution" in self.request.data and str(self.request.data["institution"]) != str(serializer.instance.institution_id):
            raise ValidationError({"institution": "Groups cannot be moved between institutions through this API."})
        try:
            with transaction.atomic():
                serializer.save()
        except IntegrityError:
            raise ValidationError({'code': 'This group code already exists in the selected institution.'})

    def perform_destroy(self, instance):
        try:
            with transaction.atomic():
                Institution.objects.select_for_update().get(pk=instance.institution_id)
                group = Group.objects.select_for_update().get(
                    pk=instance.pk,
                    institution_id=instance.institution_id,
                )
                if any((
                    group.memberships.exists(),
                    group.enrolments.exists(),
                    group.teaching_assignments.exists(),
                    group.timetables.exists(),
                    group.attendance_records.exists(),
                    group.assessments.exists(),
                )):
                    raise GroupDeletionConflict()
                record_event(
                    institution=group.institution,
                    actor=self.request.user,
                    event_type=AuditEvent.Type.INSTITUTION_CORE_CHANGED,
                    resource=group,
                    metadata={"action": "group_deleted"},
                )
                group.delete()
        except (ProtectedError, IntegrityError) as error:
            raise GroupDeletionConflict() from error
