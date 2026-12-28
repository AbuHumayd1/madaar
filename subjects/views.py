from uuid import uuid4
from institutions.workspace_access import WorkspaceAccessMixin
from audit.models import AuditEvent
from audit.services import record_event
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from rest_framework import status, viewsets
from rest_framework.exceptions import APIException, ValidationError
from django.core.exceptions import ValidationError as ModelValidationError
from tenants.permissions import CanManageSubjects
from tenants.querysets import can_manage_institution, resolve_institution_context
from institutions.models import Institution
from .models import Subject
from .serializers import SubjectSerializer
from .access import visible_subjects
from tenants.permissions import CanManageInstitution


class SubjectDeletionConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = {
        "code": "subject_has_academic_history",
        "detail": "This subject is linked to topics, questions, assessments, teaching assignments, or timetable slots. Deactivate it instead.",
    }


class SubjectViewSet(WorkspaceAccessMixin, viewsets.ModelViewSet):
    workspace_module = "subjects"
    serializer_class = SubjectSerializer
    permission_classes = [CanManageSubjects]
    def get_permissions(self):
        if self.request.method not in ('GET', 'HEAD', 'OPTIONS'):
            return [CanManageInstitution()]
        return super().get_permissions()

    def get_queryset(self):
        roles = {'institution_admin', 'teacher', 'examiner'} if self.request.method in ('GET', 'HEAD', 'OPTIONS') else {'institution_admin'}
        institution = resolve_institution_context(self.request, roles)
        return visible_subjects(self.request.user, institution)
    def perform_create(self, serializer):
        institution_id = self.request.data.get("institution")
        if self.request.headers.get("X-Institution-ID") or self.request.query_params.get("institution"):
            selected = resolve_institution_context(self.request, {"institution_admin"})
            if str(institution_id) != str(selected.pk):
                raise ValidationError({"institution": "Use the selected workspace."})
        if not institution_id or not can_manage_institution(self.request.user, institution_id, ["institution_admin"]):
            raise ValidationError({"institution": "Choose an institution you are authorized to manage."})
        from institutions.models import Institution
        from institutions.entitlements import require_capability, CORE
        require_capability(Institution.objects.get(pk=institution_id), CORE)
        code = serializer.validated_data.get("code") or f"SUB-{uuid4().hex}"
        duplicate_error = {"code": "A subject with this code already exists in this institution."}
        if Subject.objects.filter(institution_id=institution_id, code=code).exists():
            raise ValidationError(duplicate_error)
        try:
            with transaction.atomic():
                serializer.save(institution_id=institution_id, code=code)
        except ModelValidationError as error:
            raise ValidationError(error.message_dict if hasattr(error, 'message_dict') else error.messages)
        except IntegrityError:
            # Retain the database constraint as the authority for concurrent creates.
            if Subject.objects.filter(institution_id=institution_id, code=code).exists():
                raise ValidationError(duplicate_error)
            raise
    def perform_update(self, serializer):
        if "institution" in self.request.data and str(self.request.data["institution"]) != str(serializer.instance.institution_id):
            raise ValidationError({"institution": "Subjects cannot be moved between institutions through this API."})
        code = serializer.validated_data.get('code', serializer.instance.code)
        if Subject.objects.filter(institution_id=serializer.instance.institution_id, code=code).exclude(pk=serializer.instance.pk).exists():
            raise ValidationError({'code': 'A subject with this code already exists in this institution.'})
        try:
            with transaction.atomic():
                serializer.save()
        except ModelValidationError as error:
            raise ValidationError(error.message_dict if hasattr(error, 'message_dict') else error.messages)
        except IntegrityError:
            if Subject.objects.filter(institution_id=serializer.instance.institution_id, code=code).exclude(pk=serializer.instance.pk).exists():
                raise ValidationError({'code': 'A subject with this code already exists in this institution.'})
            raise

    def perform_destroy(self, instance):
        try:
            with transaction.atomic():
                Institution.objects.select_for_update().get(pk=instance.institution_id)
                subject = Subject.objects.select_for_update().get(
                    pk=instance.pk,
                    institution_id=instance.institution_id,
                )
                if any((
                    subject.topics.exists(),
                    subject.questions.exists(),
                    subject.assessments.exists(),
                    subject.teaching_assignments.exists(),
                    subject.timetable_slots.exists(),
                )):
                    raise SubjectDeletionConflict()
                record_event(
                    institution=subject.institution,
                    actor=self.request.user,
                    event_type=AuditEvent.Type.INSTITUTION_CORE_CHANGED,
                    resource=subject,
                    metadata={"action": "subject_deleted", "code": subject.code},
                )
                subject.delete()
        except (ProtectedError, IntegrityError) as error:
            raise SubjectDeletionConflict() from error
