from django.conf import settings
from django.db import models
from django.db.models import Q


class GuardianLink(models.Model):
    institution = models.ForeignKey("institutions.Institution", on_delete=models.PROTECT)
    candidate = models.ForeignKey("candidates.Candidate", on_delete=models.PROTECT)
    email = models.EmailField()
    guardian = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                 on_delete=models.PROTECT, related_name="guardian_links")
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                   related_name="guardian_invitations_created")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-pk",)
        constraints = [
            models.UniqueConstraint(fields=("candidate", "email"), condition=Q(revoked_at__isnull=True),
                                    name="guardian_current_candidate_email"),
            models.CheckConstraint(condition=Q(guardian__isnull=True, accepted_at__isnull=True)
                                   | Q(guardian__isnull=False, accepted_at__isnull=False),
                                   name="guardian_link_acceptance"),
        ]


class GuardianMessage(models.Model):
    link = models.ForeignKey(GuardianLink, on_delete=models.PROTECT, related_name="messages")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    side = models.CharField(max_length=8, choices=(("guardian", "Guardian"), ("staff", "Staff")))
    body = models.CharField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-pk",)
