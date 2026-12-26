from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("assessments", "0005_assessment_show_score_immediately")]

    operations = [
        migrations.AddField(
            model_name="quickexamconfiguration",
            name="require_pin",
            field=models.BooleanField(default=True),
        ),
    ]
