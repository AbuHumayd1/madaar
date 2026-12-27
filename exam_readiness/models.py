from django.conf import settings
from django.db import models


class PreparationAssessment(models.Model):
    """Classification only; eligibility, timing and marks remain owned by Assessment."""
    class Board(models.TextChoices):
        JAMB = "jamb", "JAMB"
        WAEC = "waec", "WAEC"
        NECO = "neco", "NECO"

    class Purpose(models.TextChoices):
        PRACTICE = "practice", "Practice"
        MOCK = "mock", "Mock"

    assessment = models.OneToOneField("assessments.Assessment", on_delete=models.PROTECT, related_name="readiness_profile")
    board = models.CharField(max_length=8, choices=Board.choices)
    purpose = models.CharField(max_length=8, choices=Purpose.choices)
    target_percentage = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.CheckConstraint(condition=models.Q(board__in=("jamb", "waec", "neco")), name="readiness_valid_board"),
            models.CheckConstraint(condition=models.Q(purpose__in=("practice", "mock")), name="readiness_valid_purpose"),
            models.CheckConstraint(condition=models.Q(target_percentage__isnull=True) | models.Q(target_percentage__gte=0, target_percentage__lte=100), name="readiness_target_bounds"),
        ]
