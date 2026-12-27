from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True
    dependencies = [
        ("results", "0001_initial"),
        ("attempts", "0003_attemptgradingjob"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="RegradeRequest",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("reason", models.CharField(max_length=1000)),
                ("decision_note", models.CharField(blank=True, max_length=1000)),
                ("state", models.CharField(choices=[("pending", "Pending"), ("applied", "Applied"), ("rejected", "Rejected")], default="pending", max_length=12)),
                ("before", models.JSONField(default=dict)),
                ("after", models.JSONField(default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("requested_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("reviewed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("result", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="regrade_requests", to="results.result")),
            ],
            options={"ordering": ("-created_at", "-pk"), "constraints": [
                models.UniqueConstraint(fields=("result",), condition=models.Q(state="pending"), name="intel_one_pending_regrade"),
                models.CheckConstraint(condition=models.Q(reviewed_by__isnull=True) | ~models.Q(requested_by=models.F("reviewed_by")), name="intel_distinct_reviewer"),
                models.CheckConstraint(condition=models.Q(state="pending", reviewed_by__isnull=True, reviewed_at__isnull=True) | models.Q(state__in=("applied", "rejected"), reviewed_by__isnull=False, reviewed_at__isnull=False), name="intel_review_state_valid"),
            ]},
        ),
        migrations.CreateModel(
            name="IncidentReview",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("state", models.CharField(choices=[("resolved", "Reviewed"), ("dismissed", "Dismissed")], max_length=12)),
                ("note", models.CharField(max_length=1000)),
                ("signals", models.JSONField(default=dict)),
                ("reviewed_at", models.DateTimeField(auto_now_add=True)),
                ("attempt", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="incident_review", to="attempts.attempt")),
                ("reviewed_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
        ),
    ]
