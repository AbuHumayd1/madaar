from django.conf import settings
from django.db import models


class PreparationAssessment(models.Model):
    """Classification only; eligibility, timing and marks remain owned by Assessment."""
    class Board(models.TextChoices):
        JAMB = "jamb", "JAMB"
        WAEC = "waec", "WAEC"
        NECO = "neco", "NECO"
        NBAIS = "nbais", "NBAIS"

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
            models.CheckConstraint(condition=models.Q(board__in=("jamb", "waec", "neco", "nbais")), name="readiness_valid_board"),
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
    outline_scope = models.CharField(max_length=20, choices=(("local", "Local outline"), ("reviewed_complete", "Staff-reviewed complete outline")), default="local")
    expected_entries = models.PositiveSmallIntegerField(null=True, blank=True)
    is_active = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.UniqueConstraint(fields=("institution", "subject", "board", "edition"), name="readiness_unique_syllabus_edition"),
            models.UniqueConstraint(fields=("institution", "subject", "board"), condition=models.Q(is_active=True), name="readiness_one_active_syllabus"),
            models.CheckConstraint(condition=models.Q(board__in=("jamb", "waec", "neco", "nbais")), name="readiness_syllabus_board"),
            models.CheckConstraint(condition=models.Q(target_percentage__gte=0, target_percentage__lte=100), name="readiness_syllabus_target"),
            models.CheckConstraint(condition=models.Q(minimum_questions__gte=1, minimum_questions__lte=100), name="readiness_min_evidence"),
            models.CheckConstraint(condition=(models.Q(outline_scope="local", expected_entries__isnull=True) | models.Q(outline_scope="reviewed_complete", expected_entries__isnull=False, expected_entries__gte=1, expected_entries__lte=500)), name="readiness_outline_scope"),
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
            models.CheckConstraint(condition=models.Q(board__in=("jamb", "waec", "neco", "nbais")), name="readiness_programme_board"),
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



class ObjectivePaperSpecification(models.Model):
    """Immutable institution-reviewed reference, not a board certification."""
    institution = models.ForeignKey("institutions.Institution", on_delete=models.PROTECT)
    subject = models.ForeignKey("subjects.Subject", on_delete=models.PROTECT)
    board = models.CharField(max_length=8, choices=PreparationAssessment.Board.choices)
    edition = models.CharField(max_length=100)
    paper_name = models.CharField(max_length=100)
    source_url = models.URLField(max_length=500)
    source_reference = models.CharField(max_length=300)
    questions = models.PositiveSmallIntegerField()
    minutes = models.PositiveSmallIntegerField()
    options = models.PositiveSmallIntegerField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at","-pk")
        constraints = [
            models.UniqueConstraint(fields=("institution","subject","board","edition","paper_name"),name="readiness_unique_paper_spec"),
            models.CheckConstraint(condition=models.Q(board__in=("jamb","waec","neco","nbais")),name="readiness_spec_board"),
            models.CheckConstraint(condition=models.Q(questions__gte=1,questions__lte=1000,minutes__gte=1,minutes__lte=1440),name="readiness_spec_bounds"),
            models.CheckConstraint(condition=models.Q(options__isnull=True)|models.Q(options__gte=2,options__lte=20),name="readiness_spec_options"),
        ]


class SupervisedPaper(models.Model):
    """Institution-authored, supervised human-marked practice; not an official board sitting."""
    class Kind(models.TextChoices):
        WRITTEN = "written", "Written"
        ORAL = "oral", "Oral"
        PRACTICAL = "practical", "Practical"

    institution = models.ForeignKey("institutions.Institution", on_delete=models.PROTECT)
    subject = models.ForeignKey("subjects.Subject", on_delete=models.PROTECT)
    group = models.ForeignKey("groups.Group", on_delete=models.PROTECT)
    board = models.CharField(max_length=8, choices=PreparationAssessment.Board.choices)
    kind = models.CharField(max_length=9, choices=Kind.choices)
    name = models.CharField(max_length=150)
    duration_minutes = models.PositiveSmallIntegerField()
    max_marks = models.DecimalField(max_digits=7, decimal_places=2)
    rubric = models.TextField(max_length=6000)
    remote = models.BooleanField(default=False)
    prompt = models.TextField(max_length=6000, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-pk",)
        constraints = [
            models.CheckConstraint(condition=models.Q(board__in=("jamb","waec","neco","nbais")), name="readiness_manual_board"),
            models.CheckConstraint(condition=models.Q(kind__in=("written","oral","practical")), name="readiness_manual_kind"),
            models.CheckConstraint(condition=models.Q(max_marks__gt=0, duration_minutes__gte=1, duration_minutes__lte=1440), name="readiness_manual_bounds"),
        ]


class SupervisedMark(models.Model):
    paper = models.ForeignKey(SupervisedPaper, on_delete=models.PROTECT, related_name="marks")
    candidate = models.ForeignKey("candidates.Candidate", on_delete=models.PROTECT)
    # Snapshot account identity. No result is exposed to a subsequently reassigned account.
    candidate_user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    max_marks = models.DecimalField(max_digits=7, decimal_places=2)
    score = models.DecimalField(max_digits=7, decimal_places=2, null=True)
    feedback = models.TextField(max_length=2000, blank=True)
    marked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    released_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    released_at = models.DateTimeField(null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("candidate_id",)
        constraints = [
            models.UniqueConstraint(fields=("paper","candidate"), name="readiness_manual_unique_mark"),
            models.CheckConstraint(condition=models.Q(max_marks__gt=0) & (models.Q(score__isnull=True) | models.Q(score__gte=0, score__lte=models.F("max_marks"))), name="readiness_manual_score_bounds"),
            models.CheckConstraint(condition=(models.Q(score__isnull=True, marked_by__isnull=True) | models.Q(score__isnull=False, marked_by__isnull=False)), name="readiness_manual_mark_shape"),
            models.CheckConstraint(condition=(models.Q(released_at__isnull=True, released_by__isnull=True) | (models.Q(released_at__isnull=False, released_by__isnull=False, score__isnull=False, marked_by__isnull=False) & ~models.Q(released_by=models.F("marked_by")))), name="readiness_manual_release_shape"),
        ]


class SupervisedSubmission(models.Model):
    """Timed, private remote evidence; one immutable final submission per assigned mark."""
    mark = models.OneToOneField(SupervisedMark, on_delete=models.PROTECT, related_name="submission")
    started_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    submitted_at = models.DateTimeField(null=True)
    essay = models.TextField(max_length=30000, blank=True)
    recording = models.BinaryField(null=True, editable=False)
    recording_type = models.CharField(max_length=40, blank=True)
    recording_size = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(expires_at__gt=models.F("started_at")), name="readiness_remote_timer"),
            models.CheckConstraint(condition=models.Q(submitted_at__isnull=True) | models.Q(submitted_at__gte=models.F("started_at"),submitted_at__lte=models.F("expires_at")), name="readiness_remote_submit_time"),
            models.CheckConstraint(condition=models.Q(recording_size__lte=5242880), name="readiness_remote_recording_limit"),
        ]


class RemoteRecordingBudget(models.Model):
    """Single database lock serializes the bounded recording allowance."""
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
