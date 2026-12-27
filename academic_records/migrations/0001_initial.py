from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True
    dependencies = [
        ("institutions", "0009_teacherinvitation"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="ReportCard",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("revision", models.PositiveIntegerField(default=1)),
                ("state", models.CharField(choices=[("draft", "Draft"), ("published", "Published"), ("withdrawn", "Withdrawn")], default="draft", max_length=12)),
                ("snapshot", models.JSONField()),
                ("source_result_ids", models.JSONField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("withdrawn_at", models.DateTimeField(blank=True, null=True)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="created_report_cards", to=settings.AUTH_USER_MODEL)),
                ("enrolment", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="institutions.enrolment")),
                ("institution", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="institutions.institution")),
                ("period", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="institutions.academicperiod")),
            ],
            options={
                "ordering": ("-created_at", "-pk"),
                "constraints": [
                    models.UniqueConstraint(fields=("enrolment", "period", "revision"), name="report_card_revision_unique"),
                    models.UniqueConstraint(fields=("enrolment", "period"), condition=models.Q(state__in=("draft", "published")), name="report_card_current_unique"),
                    models.CheckConstraint(condition=models.Q(revision__gte=1), name="report_card_revision_positive"),
                    models.CheckConstraint(condition=(models.Q(state="draft", published_at__isnull=True, withdrawn_at__isnull=True) | models.Q(state="published", published_at__isnull=False, withdrawn_at__isnull=True) | models.Q(state="withdrawn", withdrawn_at__isnull=False)), name="report_card_valid_lifecycle"),
                ],
            },
        ),
    ]
