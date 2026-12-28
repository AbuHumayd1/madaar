from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("exam_readiness", "0001_initial"),
        ("institutions", "0009_teacherinvitation"),
        ("subjects", "0002_content_ownership"),
        ("questions", "0005_content_ownership"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="SyllabusVersion",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("board", models.CharField(choices=[("jamb", "JAMB"), ("waec", "WAEC"), ("neco", "NECO")], max_length=8)),
                ("edition", models.CharField(max_length=100)),
                ("source_url", models.URLField(max_length=500)),
                ("source_reference", models.CharField(max_length=300)),
                ("target_percentage", models.DecimalField(decimal_places=2, max_digits=5)),
                ("minimum_questions", models.PositiveSmallIntegerField(default=5)),
                ("is_active", models.BooleanField(default=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("institution", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="readiness_syllabuses", to="institutions.institution")),
                ("subject", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="readiness_syllabuses", to="subjects.subject")),
            ],
            options={"ordering": ("-created_at", "-pk"), "constraints": [
                models.UniqueConstraint(fields=("institution", "subject", "board", "edition"), name="readiness_unique_syllabus_edition"),
                models.UniqueConstraint(fields=("institution", "subject", "board"), condition=models.Q(is_active=True), name="readiness_one_active_syllabus"),
                models.CheckConstraint(condition=models.Q(board__in=("jamb", "waec", "neco")), name="readiness_syllabus_board"),
                models.CheckConstraint(condition=models.Q(target_percentage__gte=0, target_percentage__lte=100), name="readiness_syllabus_target"),
                models.CheckConstraint(condition=models.Q(minimum_questions__gte=1, minimum_questions__lte=100), name="readiness_min_evidence"),
            ]},
        ),
        migrations.CreateModel(
            name="SyllabusEntry",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.CharField(max_length=40)),
                ("label", models.CharField(max_length=160)),
                ("local_topic", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="readiness_entries", to="questions.topic")),
                ("syllabus", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="entries", to="exam_readiness.syllabusversion")),
            ],
            options={"ordering": ("code", "pk"), "constraints": [
                models.UniqueConstraint(fields=("syllabus", "code"), name="readiness_unique_outline_code"),
                models.UniqueConstraint(fields=("syllabus", "local_topic"), condition=models.Q(local_topic__isnull=False), name="readiness_no_double_topic"),
            ]},
        ),
        migrations.CreateModel(
            name="MockProgramme",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("board", models.CharField(choices=[("jamb", "JAMB"), ("waec", "WAEC"), ("neco", "NECO")], max_length=8)),
                ("title", models.CharField(max_length=150)),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("institution", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="mock_programmes", to="institutions.institution")),
            ],
            options={"ordering": ("-created_at", "-pk"), "constraints": [
                models.UniqueConstraint(fields=("institution", "board", "title"), name="readiness_unique_mock_programme"),
                models.CheckConstraint(condition=models.Q(board__in=("jamb", "waec", "neco")), name="readiness_programme_board"),
            ]},
        ),
        migrations.CreateModel(
            name="MockPaper",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("position", models.PositiveSmallIntegerField()),
                ("profile", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="mock_papers", to="exam_readiness.preparationassessment")),
                ("programme", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="papers", to="exam_readiness.mockprogramme")),
            ],
            options={"ordering": ("position", "pk"), "constraints": [
                models.UniqueConstraint(fields=("programme", "profile"), name="readiness_unique_mock_paper"),
                models.UniqueConstraint(fields=("programme", "position"), name="readiness_unique_paper_position"),
                models.CheckConstraint(condition=models.Q(position__gte=1, position__lte=12), name="readiness_paper_position_range"),
            ]},
        ),
    ]
