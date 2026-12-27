from django.conf import settings
from django.db import models


class RegradeRequest(models.Model):
    class State(models.TextChoices):
        PENDING = "pending", "Pending"
        APPLIED = "applied", "Applied"
        REJECTED = "rejected", "Rejected"

    result = models.ForeignKey("results.Result", on_delete=models.PROTECT, related_name="regrade_requests")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True)
    reason = models.CharField(max_length=1000)
    decision_note = models.CharField(max_length=1000, blank=True)
    state = models.CharField(max_length=12, choices=State.choices, default=State.PENDING)
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.UniqueConstraint(fields=("result",), condition=models.Q(state="pending"), name="intel_one_pending_regrade"),
            models.CheckConstraint(condition=models.Q(reviewed_by__isnull=True) | ~models.Q(requested_by=models.F("reviewed_by")), name="intel_distinct_reviewer"),
            models.CheckConstraint(condition=models.Q(state="pending", reviewed_by__isnull=True, reviewed_at__isnull=True) | models.Q(state__in=("applied", "rejected"), reviewed_by__isnull=False, reviewed_at__isnull=False), name="intel_review_state_valid"),
        ]


class IncidentReview(models.Model):
    class State(models.TextChoices):
        RESOLVED = "resolved", "Reviewed"
        DISMISSED = "dismissed", "Dismissed"

    attempt = models.OneToOneField("attempts.Attempt", on_delete=models.PROTECT, related_name="incident_review")
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    state = models.CharField(max_length=12, choices=State.choices)
    note = models.CharField(max_length=1000)
    signals = models.JSONField(default=dict)
    reviewed_at = models.DateTimeField(auto_now_add=True)
