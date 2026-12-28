from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True
    dependencies = [
        ("assessments", "0005_assessment_show_score_immediately"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="PreparationAssessment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("board", models.CharField(choices=[("jamb", "JAMB"), ("waec", "WAEC"), ("neco", "NECO")], max_length=8)),
                ("purpose", models.CharField(choices=[("practice", "Practice"), ("mock", "Mock")], max_length=8)),
                ("target_percentage", models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True)),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("assessment", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="readiness_profile", to="assessments.assessment")),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ("-created_at", "-pk"), "constraints": [
                models.CheckConstraint(condition=models.Q(board__in=("jamb", "waec", "neco")), name="readiness_valid_board"),
                models.CheckConstraint(condition=models.Q(purpose__in=("practice", "mock")), name="readiness_valid_purpose"),
                models.CheckConstraint(condition=models.Q(target_percentage__isnull=True) | models.Q(target_percentage__gte=0, target_percentage__lte=100), name="readiness_target_bounds"),
            ]},
        ),
    ]
