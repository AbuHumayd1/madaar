from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("assessments", "0010_shared_hall")]
    operations = [
        migrations.AddField(
            model_name="assessment",
            name="dic_results_held",
            field=models.BooleanField(default=False, editable=False),
        ),
    ]
