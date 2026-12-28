from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("exam_readiness", "0004_objectivepaperspecification")]

    operations = [
        migrations.RemoveConstraint(model_name="preparationassessment", name="readiness_valid_board"),
        migrations.RemoveConstraint(model_name="syllabusversion", name="readiness_syllabus_board"),
        migrations.RemoveConstraint(model_name="mockprogramme", name="readiness_programme_board"),
        migrations.RemoveConstraint(model_name="objectivepaperspecification", name="readiness_spec_board"),
        migrations.AlterField(model_name="preparationassessment", name="board", field=models.CharField(max_length=8, choices=[("jamb", "JAMB"), ("waec", "WAEC"), ("neco", "NECO"), ("nbais", "NBAIS")])),
        migrations.AlterField(model_name="syllabusversion", name="board", field=models.CharField(max_length=8, choices=[("jamb", "JAMB"), ("waec", "WAEC"), ("neco", "NECO"), ("nbais", "NBAIS")])),
        migrations.AlterField(model_name="mockprogramme", name="board", field=models.CharField(max_length=8, choices=[("jamb", "JAMB"), ("waec", "WAEC"), ("neco", "NECO"), ("nbais", "NBAIS")])),
        migrations.AlterField(model_name="objectivepaperspecification", name="board", field=models.CharField(max_length=8, choices=[("jamb", "JAMB"), ("waec", "WAEC"), ("neco", "NECO"), ("nbais", "NBAIS")])),
        migrations.AddConstraint(model_name="preparationassessment", constraint=models.CheckConstraint(condition=models.Q(board__in=("jamb", "waec", "neco", "nbais")), name="readiness_valid_board")),
        migrations.AddConstraint(model_name="syllabusversion", constraint=models.CheckConstraint(condition=models.Q(board__in=("jamb", "waec", "neco", "nbais")), name="readiness_syllabus_board")),
        migrations.AddConstraint(model_name="mockprogramme", constraint=models.CheckConstraint(condition=models.Q(board__in=("jamb", "waec", "neco", "nbais")), name="readiness_programme_board")),
        migrations.AddConstraint(model_name="objectivepaperspecification", constraint=models.CheckConstraint(condition=models.Q(board__in=("jamb", "waec", "neco", "nbais")), name="readiness_spec_board")),
    ]
