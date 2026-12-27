from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class ReportCard(models.Model):
    """Versioned, server-generated academic evidence; never an exam result mutation."""

    class State(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        WITHDRAWN = "withdrawn", "Withdrawn"

    institution = models.ForeignKey("institutions.Institution", on_delete=models.PROTECT)
    enrolment = models.ForeignKey("institutions.Enrolment", on_delete=models.PROTECT)
    period = models.ForeignKey("institutions.AcademicPeriod", on_delete=models.PROTECT)
    revision = models.PositiveIntegerField(default=1)
    state = models.CharField(max_length=12, choices=State.choices, default=State.DRAFT)
    snapshot = models.JSONField()
    source_result_ids = models.JSONField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_report_cards")
    created_at = models.DateTimeField(auto_now_add=True)
    published_at = models.DateTimeField(null=True, blank=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.UniqueConstraint(fields=("enrolment", "period", "revision"), name="report_card_revision_unique"),
            models.UniqueConstraint(fields=("enrolment", "period"), condition=Q(state__in=("draft", "published")), name="report_card_current_unique"),
            models.CheckConstraint(condition=Q(revision__gte=1), name="report_card_revision_positive"),
            models.CheckConstraint(condition=(
                Q(state="draft", published_at__isnull=True, withdrawn_at__isnull=True)
                | Q(state="published", published_at__isnull=False, withdrawn_at__isnull=True)
                | Q(state="withdrawn", withdrawn_at__isnull=False)
            ), name="report_card_valid_lifecycle"),
        ]

    def clean(self):
        if self.enrolment_id and self.period_id:
            if (self.enrolment.institution_id != self.institution_id
                    or self.period.institution_id != self.institution_id
                    or self.enrolment.session_id != self.period.session_id
                    or self.enrolment.period_id not in (None, self.period_id)):
                raise ValidationError("Report card context must match the enrolment and institution.")
        if not isinstance(self.snapshot, dict) or not isinstance(self.source_result_ids, list) or not self.source_result_ids:
            raise ValidationError("Report cards require a generated snapshot and verified source results.")
        if self.pk:
            previous = type(self).objects.get(pk=self.pk)
            identity = ("institution_id", "enrolment_id", "period_id", "revision", "snapshot", "source_result_ids", "created_by_id")
            if any(getattr(previous, field) != getattr(self, field) for field in identity):
                raise ValidationError("Report card evidence is immutable. Create a new revision.")
            if (previous.state, self.state) not in {("draft", "published"), ("draft", "withdrawn"), ("published", "withdrawn")}:
                raise ValidationError("Invalid report card lifecycle transition.")

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Report card history cannot be deleted.")
