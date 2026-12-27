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


class SyllabusVersion(models.Model):
    institution = models.ForeignKey("institutions.Institution", on_delete=models.PROTECT, related_name="readiness_syllabuses")
    subject = models.ForeignKey("subjects.Subject", on_delete=models.PROTECT, related_name="readiness_syllabuses")
    board = models.CharField(max_length=8, choices=PreparationAssessment.Board.choices)
    edition = models.CharField(max_length=100)
    source_url = models.URLField(max_length=500)
    source_reference = models.CharField(max_length=300)
    target_percentage = models.DecimalField(max_digits=5, decimal_places=2)
    minimum_questions = models.PositiveSmallIntegerField(default=5)
    is_active = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.UniqueConstraint(fields=("institution", "subject", "board", "edition"), name="readiness_unique_syllabus_edition"),
            models.UniqueConstraint(fields=("institution", "subject", "board"), condition=models.Q(is_active=True), name="readiness_one_active_syllabus"),
            models.CheckConstraint(condition=models.Q(board__in=("jamb", "waec", "neco")), name="readiness_syllabus_board"),
            models.CheckConstraint(condition=models.Q(target_percentage__gte=0, target_percentage__lte=100), name="readiness_syllabus_target"),
            models.CheckConstraint(condition=models.Q(minimum_questions__gte=1, minimum_questions__lte=100), name="readiness_min_evidence"),
        ]


class SyllabusEntry(models.Model):
    syllabus = models.ForeignKey(SyllabusVersion, on_delete=models.PROTECT, related_name="entries")
    code = models.CharField(max_length=40)
    label = models.CharField(max_length=160)
    local_topic = models.ForeignKey("questions.Topic", on_delete=models.PROTECT, null=True, blank=True, related_name="readiness_entries")

    class Meta:
        ordering = ("code", "pk")
        constraints = [
            models.UniqueConstraint(fields=("syllabus", "code"), name="readiness_unique_outline_code"),
            models.UniqueConstraint(fields=("syllabus", "local_topic"), condition=models.Q(local_topic__isnull=False), name="readiness_no_double_topic"),
        ]


class MockProgramme(models.Model):
    institution = models.ForeignKey("institutions.Institution", on_delete=models.PROTECT, related_name="mock_programmes")
    board = models.CharField(max_length=8, choices=PreparationAssessment.Board.choices)
    title = models.CharField(max_length=150)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.UniqueConstraint(fields=("institution", "board", "title"), name="readiness_unique_mock_programme"),
            models.CheckConstraint(condition=models.Q(board__in=("jamb", "waec", "neco")), name="readiness_programme_board"),
        ]


class MockPaper(models.Model):
    programme = models.ForeignKey(MockProgramme, on_delete=models.PROTECT, related_name="papers")
    profile = models.ForeignKey(PreparationAssessment, on_delete=models.PROTECT, related_name="mock_papers")
    position = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ("position", "pk")
        constraints = [
            models.UniqueConstraint(fields=("programme", "profile"), name="readiness_unique_mock_paper"),
            models.UniqueConstraint(fields=("programme", "position"), name="readiness_unique_paper_position"),
            models.CheckConstraint(condition=models.Q(position__gte=1, position__lte=12), name="readiness_paper_position_range"),
        ]
