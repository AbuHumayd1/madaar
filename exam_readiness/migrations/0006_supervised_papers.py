import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("exam_readiness","0005_add_nbais_board"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(
            name="SupervisedPaper",
            fields=[
                ("id", models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
                ("board", models.CharField(max_length=8, choices=[("jamb","JAMB"),("waec","WAEC"),("neco","NECO"),("nbais","NBAIS")])),
                ("kind", models.CharField(max_length=9,choices=[("written","Written"),("oral","Oral"),("practical","Practical")])),
                ("name", models.CharField(max_length=150)),
                ("duration_minutes", models.PositiveSmallIntegerField()),
                ("max_marks", models.DecimalField(max_digits=7,decimal_places=2)),
                ("rubric", models.TextField(max_length=6000)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("institution", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,to="institutions.institution")),
                ("subject", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,to="subjects.subject")),
                ("group", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,to="groups.group")),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,related_name="+",to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering":("-pk",),"constraints":[
                models.CheckConstraint(condition=models.Q(board__in=("jamb","waec","neco","nbais")), name="readiness_manual_board"),
                models.CheckConstraint(condition=models.Q(kind__in=("written","oral","practical")), name="readiness_manual_kind"),
                models.CheckConstraint(condition=models.Q(max_marks__gt=0, duration_minutes__gte=1, duration_minutes__lte=1440), name="readiness_manual_bounds"),
            ]}),
        migrations.CreateModel(
            name="SupervisedMark",
            fields=[
                ("id", models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
                ("paper", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,related_name="marks",to="exam_readiness.supervisedpaper")),
                ("candidate", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,to="candidates.candidate")),
                ("candidate_user", models.ForeignKey(null=True,on_delete=django.db.models.deletion.PROTECT,related_name="+",to=settings.AUTH_USER_MODEL)),
                ("max_marks", models.DecimalField(max_digits=7,decimal_places=2)),
                ("score", models.DecimalField(max_digits=7,decimal_places=2,null=True)),
                ("feedback", models.TextField(max_length=2000,blank=True)),
                ("marked_by", models.ForeignKey(null=True,on_delete=django.db.models.deletion.PROTECT,related_name="+",to=settings.AUTH_USER_MODEL)),
                ("released_by", models.ForeignKey(null=True,on_delete=django.db.models.deletion.PROTECT,related_name="+",to=settings.AUTH_USER_MODEL)),
                ("released_at", models.DateTimeField(null=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"ordering":("candidate_id",),"constraints":[
                models.UniqueConstraint(fields=("paper","candidate"), name="readiness_manual_unique_mark"),
                models.CheckConstraint(condition=models.Q(max_marks__gt=0) & (models.Q(score__isnull=True) | models.Q(score__gte=0, score__lte=models.F("max_marks"))), name="readiness_manual_score_bounds"),
                models.CheckConstraint(condition=(models.Q(score__isnull=True, marked_by__isnull=True) | models.Q(score__isnull=False, marked_by__isnull=False)), name="readiness_manual_mark_shape"),
                models.CheckConstraint(condition=(models.Q(released_at__isnull=True, released_by__isnull=True) | (models.Q(released_at__isnull=False, released_by__isnull=False, score__isnull=False, marked_by__isnull=False) & ~models.Q(released_by=models.F("marked_by")))), name="readiness_manual_release_shape"),
            ]}),
    ]
