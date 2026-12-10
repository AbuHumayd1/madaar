from django.conf import settings
from django.db import models


class TeacherInvitation(models.Model):
    membership = models.ForeignKey(
        "tenants.InstitutionMembership",
        on_delete=models.CASCADE,
        related_name="teacher_invitations",
    )
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="created_teacher_invitations",
    )
    created_at = models.DateTimeField(auto_now_add=True)
