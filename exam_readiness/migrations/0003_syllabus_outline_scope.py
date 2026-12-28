from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("exam_readiness", "0002_syllabus_and_mock_programmes")]

    operations = [
        migrations.AddField(model_name="syllabusversion", name="outline_scope",
            field=models.CharField(choices=[("local","Local outline"),("reviewed_complete","Staff-reviewed complete outline")], default="local", max_length=20)),
        migrations.AddField(model_name="syllabusversion", name="expected_entries",
            field=models.PositiveSmallIntegerField(blank=True,null=True)),
        migrations.AddConstraint(model_name="syllabusversion",
            constraint=models.CheckConstraint(condition=(models.Q(outline_scope="local", expected_entries__isnull=True) | models.Q(outline_scope="reviewed_complete", expected_entries__isnull=False, expected_entries__gte=1, expected_entries__lte=500)), name="readiness_outline_scope")),
    ]
