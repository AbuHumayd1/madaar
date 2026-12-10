import secrets
import string
from collections.abc import Mapping

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.status import HTTP_201_CREATED
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from audit.models import AuditEvent
from audit.services import record_event
from groups.models import Group
from subjects.models import Subject
from tenants.models import InstitutionMembership
from tenants.querysets import resolve_institution_context
from .academic_models import AcademicSession, TeachingAssignment
from .models import Institution
from .workspace_access import WorkspaceAccessMixin
from .permissions import is_platform_administrator


User = get_user_model()
PASSWORD_ALPHABET = string.ascii_letters + string.digits + "!@#$%^&*()-_=+"


def _validated_password(value, user, field):
    try:
        validate_password(value, user)
    except DjangoValidationError as error:
        raise serializers.ValidationError({field: error.messages})
    return value


def _generate_password(user):
    while True:
        password = "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(24))
        try:
            validate_password(password, user)
        except DjangoValidationError:
            continue
        return password


class TeacherProvisioningInput(serializers.Serializer):
    full_name = serializers.CharField(max_length=301)
    email = serializers.EmailField(max_length=254)
    initial_password = serializers.CharField(max_length=128, trim_whitespace=False, required=False, allow_blank=True, write_only=True)
    job_title = serializers.CharField(max_length=100, allow_blank=True, required=False, default="")
    department = serializers.CharField(max_length=100, allow_blank=True, required=False, default="")
    assignment_session = serializers.IntegerField(required=False, allow_null=True)
    assignment_group = serializers.IntegerField(required=False, allow_null=True)
    assignment_subject = serializers.IntegerField(required=False, allow_null=True)

    def to_internal_value(self, data):
        if not isinstance(data, Mapping):
            raise serializers.ValidationError({"non_field_errors": ["Enter teacher account fields."]})
        unknown = set(data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError({key: "This field is not accepted." for key in sorted(unknown)})
        return super().to_internal_value(data)

    def validate_email(self, value):
        return User.objects.normalize_email(value.strip()).casefold()

    def validate(self, attrs):
        full_name = " ".join(attrs["full_name"].split())
        if not full_name:
            raise serializers.ValidationError({"full_name": "Enter the teacher's full name."})
        attrs["first_name"], _, attrs["last_name"] = full_name.partition(" ")
        if len(attrs["first_name"]) > 150 or len(attrs["last_name"]) > 150:
            raise serializers.ValidationError({"full_name": "The teacher's name is too long."})
        attrs["job_title"] = attrs["job_title"].strip()
        attrs["department"] = attrs["department"].strip()
        assignment_values = (
            attrs.get("assignment_session"),
            attrs.get("assignment_group"),
            attrs.get("assignment_subject"),
        )
        if any(value is not None for value in assignment_values) and any(value is None for value in assignment_values):
            raise serializers.ValidationError({
                "assignment": "Choose a session, class, and subject together, or leave all three blank."
            })
        password = attrs.get("initial_password")
        if password:
            user = User(
                email=attrs["email"],
                first_name=attrs["first_name"],
                last_name=attrs["last_name"],
            )
            attrs["initial_password"] = _validated_password(password, user, "initial_password")
        return attrs


class TeacherPasswordResetInput(serializers.Serializer):
    reactivate = serializers.BooleanField(required=False, default=False)

    def to_internal_value(self, data):
        if not isinstance(data, Mapping):
            raise serializers.ValidationError({"non_field_errors": ["Enter password-reset options."]})
        unknown = set(data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError({key: "This field is not accepted." for key in sorted(unknown)})
        return super().to_internal_value(data)


class TeacherCreateView(WorkspaceAccessMixin, APIView):
    permission_classes = (IsAuthenticated,)
    workspace_module = "institution"
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "teacher_create"

    def post(self, request):
        institution = resolve_institution_context(request, {InstitutionMembership.Role.INSTITUTION_ADMIN})
        serializer = TeacherProvisioningInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        user = User(
            email=values["email"],
            first_name=values["first_name"],
            last_name=values["last_name"],
        )
        initial_password = values.get("initial_password") or _generate_password(user)
        user.set_password(initial_password)
        assignment_ids = (
            values.get("assignment_session"),
            values.get("assignment_group"),
            values.get("assignment_subject"),
        )
        try:
            with transaction.atomic():
                institution = Institution.objects.select_for_update().get(pk=institution.pk)
                if User.objects.filter(email__iexact=values["email"]).exists():
                    raise ValidationError({
                        "email": "An account already uses this email. Connect the existing staff account instead."
                    })
                user.save()
                membership = InstitutionMembership.objects.create(
                    user=user,
                    institution=institution,
                    role=InstitutionMembership.Role.TEACHER,
                    job_title=values["job_title"],
                    department=values["department"],
                    is_active=True,
                )
                assignment = None
                if assignment_ids[0] is not None:
                    session = AcademicSession.objects.filter(
                        pk=assignment_ids[0],
                        institution=institution,
                    ).exclude(status=AcademicSession.Status.CLOSED).first()
                    group = Group.objects.filter(
                        pk=assignment_ids[1],
                        institution=institution,
                        is_active=True,
                    ).first()
                    subject = Subject.objects.filter(
                        pk=assignment_ids[2],
                        institution=institution,
                        is_active=True,
                    ).first()
                    if session is None or group is None or subject is None:
                        raise ValidationError({
                            "assignment": "Select an active session, class, and subject from this institution."
                        })
                    assignment = TeachingAssignment.objects.create(
                        institution=institution,
                        teacher=membership,
                        session=session,
                        group=group,
                        subject=subject,
                    )
                    record_event(
                        institution=institution,
                        actor=request.user,
                        event_type=AuditEvent.Type.INSTITUTION_CORE_CHANGED,
                        resource=assignment,
                        metadata={"action": "created", "source": "teacher_provisioning"},
                    )
                record_event(
                    institution=institution,
                    actor=request.user,
                    event_type=AuditEvent.Type.MEMBERSHIP_CHANGED,
                    resource=membership,
                    metadata={"action": "teacher_created", "role": InstitutionMembership.Role.TEACHER},
                )
        except IntegrityError:
            raise ValidationError({
                "email": "An account or matching teacher assignment already exists. Review the institution records."
            })
        response = Response({
            "user": {
                "id": user.pk,
                "email": user.email,
                "first_name": user.first_name,
                "last_name": user.last_name,
            },
            "membership": {
                "id": membership.pk,
                "institution": institution.pk,
                "role": membership.role,
                "is_active": membership.is_active,
            },
            "assignment": assignment.pk if assignment else None,
            "initial_password": initial_password,
            "password_generated": not bool(values.get("initial_password")),
        }, status=HTTP_201_CREATED)
        response["Cache-Control"] = "no-store, private"
        response["Pragma"] = "no-cache"
        return response


class TeacherPasswordResetView(WorkspaceAccessMixin, APIView):
    permission_classes = (IsAuthenticated,)
    workspace_module = "institution"
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "teacher_password_reset"

    def post(self, request, membership_id):
        institution = resolve_institution_context(request, {InstitutionMembership.Role.INSTITUTION_ADMIN})
        serializer = TeacherPasswordResetInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        reactivate = serializer.validated_data["reactivate"]
        try:
            with transaction.atomic():
                Institution.objects.select_for_update().get(pk=institution.pk)
                membership = InstitutionMembership.objects.select_for_update().select_related(
                    "user",
                ).get(
                    pk=membership_id,
                    institution=institution,
                    role=InstitutionMembership.Role.TEACHER,
                )
                user = User.objects.select_for_update().get(pk=membership.user_id)
                if not is_platform_administrator(request.user) and (
                    user.pk == request.user.pk or user.is_staff or user.is_superuser
                    or user.institution_memberships.exclude(pk=membership.pk).exists()
                ):
                    raise PermissionDenied(
                        'A platform administrator must review password recovery for this account.'
                    )
                was_active = membership.is_active and user.is_active
                if not was_active and not reactivate:
                    raise ValidationError({
                        "reactivate": "Confirm reactivation before issuing credentials to an inactive teacher."
                    })
                if not user.is_active and user.institution_memberships.filter(
                    is_active=True,
                ).exclude(pk=membership.pk).exists():
                    raise ValidationError({
                        "reactivate": "A platform administrator must review this account before it can be reactivated."
                    })
                temporary_password = _generate_password(user)
                user.set_password(temporary_password)
                update_fields = ["password"]
                if not user.is_active:
                    user.is_active = True
                    update_fields.append("is_active")
                user.save(update_fields=update_fields)
                if not membership.is_active:
                    membership.is_active = True
                    membership.save(update_fields=("is_active", "updated_at"))
                record_event(
                    institution=institution,
                    actor=request.user,
                    event_type=AuditEvent.Type.MEMBERSHIP_CHANGED,
                    resource=membership,
                    metadata={
                        "action": "teacher_password_reset" if was_active else "teacher_reactivated_with_password_reset",
                        "role": InstitutionMembership.Role.TEACHER,
                    },
                )
        except InstitutionMembership.DoesNotExist:
            raise NotFound("Teacher membership not found.")
        response = Response({
            "email": user.email,
            "temporary_password": temporary_password,
            "reactivated": not was_active,
        })
        response["Cache-Control"] = "no-store, private"
        response["Pragma"] = "no-cache"
        return response
