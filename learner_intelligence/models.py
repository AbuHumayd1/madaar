from django.conf import settings
from django.db import models
from django.db.models import Q


class SupportAction(models.Model):
    class State(models.TextChoices):
        ASSIGNED = "assigned", "Assigned"
        SUBMITTED = "submitted", "Ready for review"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    institution = models.ForeignKey("institutions.Institution", on_delete=models.PROTECT)
    candidate = models.ForeignKey("candidates.Candidate", on_delete=models.PROTECT)
    title = models.CharField(max_length=160)
    instructions = models.CharField(max_length=1000, blank=True)
    due_date = models.DateField(null=True, blank=True)
    state = models.CharField(max_length=12, choices=State.choices, default=State.ASSIGNED)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-pk",)
        constraints = [
            models.CheckConstraint(condition=Q(state__in=("assigned", "submitted", "completed", "cancelled")), name="support_action_valid_state"),
            models.UniqueConstraint(fields=("candidate", "title"), condition=Q(state__in=("assigned", "submitted")), name="support_action_unique_open"),
        ]
        indexes = [models.Index(fields=("institution", "candidate", "state"), name="support_candidate_state_idx")]
