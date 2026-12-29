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
            name="GuardianLink",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("email", models.EmailField(max_length=254)),
                ("token_hash", models.CharField(max_length=64, unique=True)),
                ("expires_at", models.DateTimeField()),
                ("accepted_at", models.DateTimeField(blank=True, null=True)),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("candidate", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="candidates.candidate")),
                ("institution", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="institutions.institution")),
                ("guardian", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="guardian_links", to=settings.AUTH_USER_MODEL)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="guardian_invitations_created", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ("-pk",), "constraints": [
                models.UniqueConstraint(fields=("candidate", "email"), condition=models.Q(revoked_at__isnull=True), name="guardian_current_candidate_email"),
                models.CheckConstraint(condition=models.Q(guardian__isnull=True, accepted_at__isnull=True) | models.Q(guardian__isnull=False, accepted_at__isnull=False), name="guardian_link_acceptance"),
            ]},
        ),
        migrations.CreateModel(
            name="GuardianMessage",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("side", models.CharField(choices=[("guardian", "Guardian"), ("staff", "Staff")], max_length=8)),
                ("body", models.CharField(max_length=2000)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("author", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
                ("link", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="messages", to="guardian_portal.guardianlink")),
            ],
            options={"ordering": ("-pk",)},
        ),
    ]
