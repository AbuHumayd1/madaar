from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from rest_framework import serializers

from tenants.models import InstitutionMembership
from .models import Institution


class InstitutionSerializer(serializers.ModelSerializer):
    access = serializers.SerializerMethodField()

    def get_access(self, obj):
        from .entitlements import access_summary
        return access_summary(obj)

    def validate(self, attrs):
        if any(key in self.initial_data for key in ('plan', 'access_state', 'capability_grants', 'access')):
            raise serializers.ValidationError('Institution access must be configured through the platform access action.')
        return attrs

    def validate_timezone(self, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise serializers.ValidationError("Enter a valid IANA timezone name.")
        return value

    class Meta:
        model = Institution
        fields = (
            "id", "name", "slug", "institution_type", "logo", "email", "phone",
            "address", "timezone", "is_active", "created_at", "updated_at", "access", "requested_plan",
        )
        read_only_fields = ("id", "slug", "created_at", "updated_at", "requested_plan")

    def get_fields(self):
        fields = super().get_fields()
        request = self.context.get("request")
        if request and not (
            request.user.is_superuser or request.user.institution_memberships.filter(
                is_active=True, institution__is_active=True,
                role=InstitutionMembership.Role.PLATFORM_ADMIN,
            ).exists()
        ):
            fields["is_active"].read_only = True
        return fields
