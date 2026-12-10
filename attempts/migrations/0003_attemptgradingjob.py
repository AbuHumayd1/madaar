from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("attempts", "0002_attempt_passmark_snapshot_attemptquestion_marks_available"),
    ]

    operations = [
        migrations.CreateModel(
            name="AttemptGradingJob",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("state", models.CharField(choices=[
                    ("pending", "Pending"), ("processing", "Processing"),
                    ("retry_pending", "Retry pending"), ("completed", "Completed"),
                ], default="pending", max_length=16)),
                ("attempt_count", models.PositiveIntegerField(default=0)),
                ("next_retry_at", models.DateTimeField(blank=True, null=True)),
                ("lease_token", models.UUIDField(blank=True, null=True)),
                ("lease_expires_at", models.DateTimeField(blank=True, null=True)),
                ("completed_at", models.DateTimeField(blank=True, null=True)),
                ("failure_code", models.CharField(blank=True, choices=[
                    ("grading_failed", "Grading failed"), ("invalid_state", "Invalid state"),
                ], default="", max_length=32)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("attempt", models.OneToOneField(
                    on_delete=django.db.models.deletion.PROTECT, related_name="grading_job", to="attempts.attempt",
                )),
            ],
            options={
                "indexes": [
                    models.Index(fields=["state", "next_retry_at"], name="grading_job_retry_idx"),
                    models.Index(fields=["state", "lease_expires_at"], name="grading_job_lease_idx"),
                ],
            },
        ),
    ]
