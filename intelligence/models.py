"""Grading adjustments, result history and integrity incidents.

Question revisions and attempt snapshots stay immutable: a correction is a
separate, approved overlay applied when an attempt is marked.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class AppendOnly(models.Model):
    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Historical entries are append-only.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Historical entries cannot be deleted.")


def person(**kwargs):
    return models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", **kwargs)


class GradingAdjustment(models.Model):
    class Kind(models.TextChoices):
        ANSWER_KEY = "answer_key", "Replace the correct answer"
        ALSO_ACCEPT = "also_accept", "Also accept other options"
        FULL_MARKS = "full_marks", "Award full marks to everyone"
        CANDIDATE_MARKS = "candidate_marks", "Moderate one candidate's mark"

    class Status(models.TextChoices):
        PENDING = "pending", "Awaiting approval"
        APPLIED = "applied", "Applied"
        REJECTED = "rejected", "Rejected"
        REVERTED = "reverted", "Reverted"

    institution = models.ForeignKey("institutions.Institution", on_delete=models.PROTECT, related_name="+")
    assessment = models.ForeignKey("assessments.Assessment", on_delete=models.PROTECT, related_name="grading_adjustments")
    question = models.ForeignKey("questions.Question", on_delete=models.PROTECT, related_name="+")
    attempt = models.ForeignKey("attempts.Attempt", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    option_ids = models.JSONField(default=list, blank=True)
    marks = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    reason = models.CharField(max_length=500)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    proposed_by = person()
    decided_by = person(null=True, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=500, blank=True)
    reverted_by = person(null=True, blank=True)
    reverted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-id")
        indexes = [models.Index(fields=("assessment", "status"), name="adjust_assess_status_idx")]

    def delete(self, *args, **kwargs):
        raise ValidationError("Grading adjustments cannot be deleted.")


class ResultRevision(AppendOnly):
    """The score before and after one adjustment changed a stored result."""

    institution = models.ForeignKey("institutions.Institution", on_delete=models.PROTECT, related_name="+")
    result = models.ForeignKey("results.Result", on_delete=models.PROTECT, related_name="revisions")
    adjustment = models.ForeignKey(GradingAdjustment, on_delete=models.PROTECT, related_name="revisions")
    before_marks = models.DecimalField(max_digits=9, decimal_places=2)
    after_marks = models.DecimalField(max_digits=9, decimal_places=2)
    before_percentage = models.DecimalField(max_digits=6, decimal_places=2)
    after_percentage = models.DecimalField(max_digits=6, decimal_places=2)
    before_grade = models.CharField(max_length=2)
    after_grade = models.CharField(max_length=2)
    before_passed = models.BooleanField()
    after_passed = models.BooleanField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-id")


class IntegrityIncident(models.Model):
    class Category(models.TextChoices):
        FOCUS_LOSS = "focus_loss", "Leaving the exam screen"
        CONTENT_COPYING = "content_copying", "Copying or capturing content"
        IMPERSONATION = "impersonation", "Identity or impersonation"
        COLLUSION = "collusion", "Collusion or outside help"
        TECHNICAL = "technical", "Technical disruption"
        OTHER = "other", "Other"

    class Severity(models.TextChoices):
        LOW = "low", "Low"
        MEDIUM = "medium", "Medium"
        HIGH = "high", "High"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        UNDER_REVIEW = "under_review", "Under review"
        RESOLVED = "resolved", "Resolved"
        DISMISSED = "dismissed", "Dismissed"

    CLOSED = (Status.RESOLVED, Status.DISMISSED)

    institution = models.ForeignKey("institutions.Institution", on_delete=models.PROTECT, related_name="+")
    assessment = models.ForeignKey("assessments.Assessment", on_delete=models.PROTECT, related_name="integrity_incidents")
    attempt = models.ForeignKey("attempts.Attempt", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    category = models.CharField(max_length=20, choices=Category.choices)
    severity = models.CharField(max_length=8, choices=Severity.choices, default=Severity.MEDIUM)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN)
    summary = models.CharField(max_length=300)
    opened_by = person()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at", "-id")
        indexes = [models.Index(fields=("assessment", "status"), name="incident_assess_status_idx")]

    def delete(self, *args, **kwargs):
        raise ValidationError("Integrity incidents cannot be deleted.")


class IncidentEntry(AppendOnly):
    """The incident timeline: who changed what, and why."""

    incident = models.ForeignKey(IntegrityIncident, on_delete=models.PROTECT, related_name="entries")
    author = person()
    note = models.CharField(max_length=2000)
    from_status = models.CharField(max_length=12, blank=True)
    to_status = models.CharField(max_length=12, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("created_at", "id")
