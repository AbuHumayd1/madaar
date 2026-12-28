import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("exam_readiness","0003_syllabus_outline_scope"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ObjectivePaperSpecification",
            fields=[
                ("id", models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
                ("board", models.CharField(max_length=8,choices=[("jamb","JAMB"),("waec","WAEC"),("neco","NECO")])),
                ("edition", models.CharField(max_length=100)),
                ("paper_name", models.CharField(max_length=100)),
                ("source_url", models.URLField(max_length=500)),
                ("source_reference", models.CharField(max_length=300)),
                ("questions", models.PositiveSmallIntegerField()),
                ("minutes", models.PositiveSmallIntegerField()),
                ("options", models.PositiveSmallIntegerField(null=True,blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("institution", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,to="institutions.institution")),
                ("subject", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,to="subjects.subject")),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering":("-created_at","-pk"),"constraints":[
                models.UniqueConstraint(fields=("institution","subject","board","edition","paper_name"),name="readiness_unique_paper_spec"),
                models.CheckConstraint(condition=models.Q(board__in=("jamb","waec","neco")),name="readiness_spec_board"),
                models.CheckConstraint(condition=models.Q(questions__gte=1,questions__lte=1000,minutes__gte=1,minutes__lte=1440),name="readiness_spec_bounds"),
                models.CheckConstraint(condition=models.Q(options__isnull=True)|models.Q(options__gte=2,options__lte=20),name="readiness_spec_options"),
            ]}),
    ]
