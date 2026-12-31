from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("assessments", "0009_quick_publication")]
    operations = [
        migrations.AddField("quickexamconfiguration", "hall_nonce",
                            models.CharField(blank=True, default="", max_length=64, editable=False)),
        migrations.AddField("quickexamconfiguration", "hall_expires_at",
                            models.DateTimeField(blank=True, null=True, editable=False)),
        migrations.AddField("quickexamsession", "shared_hall",
                            models.BooleanField(default=False, editable=False)),
        migrations.AddField("portalregistration", "ticket_shared_hall",
                            models.BooleanField(default=False, editable=False)),
    ]
