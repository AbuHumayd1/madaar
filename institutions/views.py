from institutions.workspace_access import WorkspaceAccessMixin
from django.db import transaction
from django.conf import settings
from rest_framework import viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from audit.models import AuditEvent
from audit.services import record_event
from tenants.models import InstitutionMembership
from tenants.querysets import resolve_institution_context
from .models import Institution
from .permissions import CanManageInstitutionProfile, is_platform_administrator
from .serializers import InstitutionSerializer
from .onboarding import WorkspaceCreationSerializer


class InstitutionViewSet(WorkspaceAccessMixin, viewsets.ModelViewSet):
    workspace_module = "institution"

    def initial(self, request, *args, **kwargs):
        self.workspace_module = None if self.action == "create_workspace" else "institution"
        super().initial(request, *args, **kwargs)
    serializer_class = InstitutionSerializer
    permission_classes = (CanManageInstitutionProfile,)
    http_method_names = ("get", "post", "patch", "head", "options")

    @action(detail=False, methods=["post"], url_path="create-workspace",
            permission_classes=[IsAuthenticated], throttle_classes=[ScopedRateThrottle])
    def create_workspace(self, request):
        if not settings.MADAAR_PUBLIC_WORKSPACE_CREATION_ENABLED:
            return Response({"detail": "Workspace creation is not currently available. Contact Madaar to discuss institution access.", "code": "public_workspace_creation_disabled"}, status=403)
        serializer = WorkspaceCreationSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        institution = serializer.save()
        return Response(WorkspaceCreationSerializer(institution).data, status=201)

    def get_throttles(self):
        if self.action == "create_workspace":
            self.throttle_scope = "workspace_create"
        return super().get_throttles()

    @action(detail=True, methods=['get', 'patch'], url_path='access')
    def access(self, request, pk=None):
        from .entitlements import access_summary, configure_access
        institution = self.get_object()
        if request.method == 'PATCH':
            institution = configure_access(request.user, institution, request.data)
        return Response({'institution': institution.pk, **access_summary(institution)})

    def get_queryset(self):
        user = self.request.user
        if is_platform_administrator(user):
            queryset = Institution.objects.all()
            selector = self.request.headers.get("X-Institution-ID") or self.request.query_params.get("institution")
            return queryset.filter(pk=selector) if selector and str(selector).isdigit() else queryset.none() if selector else queryset
        queryset = Institution.objects.filter(
            memberships__user=user,
            memberships__is_active=True,
            memberships__role=InstitutionMembership.Role.INSTITUTION_ADMIN,
            is_active=True,
        ).distinct()
        if self.request.headers.get("X-Institution-ID") or self.request.query_params.get("institution"):
            queryset = queryset.filter(pk=resolve_institution_context(self.request, {"institution_admin"}, require_entitlement=False).pk)
        return queryset

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        if not is_platform_administrator(request.user):
            raise PermissionDenied("Only platform administrators can create institutions.")
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        institution = serializer.save()
        membership, created = InstitutionMembership.objects.get_or_create(
            user=self.request.user,
            institution=institution,
            defaults={"role": InstitutionMembership.Role.INSTITUTION_ADMIN, "is_active": True},
        )
        if created:
            record_event(
                institution=institution,
                actor=self.request.user,
                event_type=AuditEvent.Type.MEMBERSHIP_CHANGED,
                resource=membership,
                metadata={"action": "created", "role": membership.role},
            )

    @transaction.atomic
    def perform_update(self, serializer):
        serializer.instance = Institution.objects.select_for_update().get(pk=serializer.instance.pk)
        original = serializer.instance
        changed_fields = [
            field for field in ("name", "institution_type", "logo", "email", "phone", "address", "timezone", "is_active")
            if getattr(original, field) != serializer.validated_data.get(field, getattr(original, field))
        ]
        institution = serializer.save()
        if changed_fields:
            record_event(
                institution=institution,
                actor=self.request.user,
                event_type=AuditEvent.Type.INSTITUTION_PROFILE_UPDATED,
                resource=institution,
                metadata={"fields": sorted(changed_fields)},
            )
