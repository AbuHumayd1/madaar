from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [("assessments", "0005_assessment_show_score_immediately")]
    operations = [migrations.AddField(model_name="assessment", name="is_combined", field=models.BooleanField(default=False))]
