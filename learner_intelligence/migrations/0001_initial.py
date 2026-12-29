from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True
    dependencies = [
        ("candidates", "0001_initial"),
        ("institutions", "0009_teacherinvitation"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="SupportAction",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=160)),
                ("instructions", models.CharField(blank=True, max_length=1000)),
                ("due_date", models.DateField(blank=True, null=True)),
                ("state", models.CharField(choices=[("assigned", "Assigned"), ("submitted", "Ready for review"), ("completed", "Completed"), ("cancelled", "Cancelled")], default="assigned", max_length=12)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("candidate", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="candidates.candidate")),
                ("institution", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="institutions.institution")),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "ordering": ("-pk",),
                "constraints": [
                    models.CheckConstraint(condition=models.Q(state__in=("assigned", "submitted", "completed", "cancelled")), name="support_action_valid_state"),
                    models.UniqueConstraint(fields=("candidate", "title"), condition=models.Q(state__in=("assigned", "submitted")), name="support_action_unique_open"),
                ],
                "indexes": [models.Index(fields=("institution", "candidate", "state"), name="support_candidate_state_idx")],
            },
        )
    ]
