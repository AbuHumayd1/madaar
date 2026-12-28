import django.db.models.deletion
from django.db import migrations, models


def initialize_budget(apps, schema_editor):
    apps.get_model("exam_readiness","RemoteRecordingBudget").objects.get_or_create(pk=1)


class Migration(migrations.Migration):
    dependencies=[("exam_readiness","0006_supervised_papers")]
    operations=[
        migrations.AddField(model_name="supervisedpaper",name="remote",field=models.BooleanField(default=False)),
        migrations.AddField(model_name="supervisedpaper",name="prompt",field=models.TextField(max_length=6000,blank=True)),
        migrations.CreateModel(name="RemoteRecordingBudget",fields=[
            ("id",models.PositiveSmallIntegerField(primary_key=True,default=1,editable=False,serialize=False)),
        ]),
        migrations.RunPython(initialize_budget,migrations.RunPython.noop),
        migrations.CreateModel(name="SupervisedSubmission",fields=[
            ("id",models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name="ID")),
            ("mark",models.OneToOneField(on_delete=django.db.models.deletion.PROTECT,related_name="submission",to="exam_readiness.supervisedmark")),
            ("started_at",models.DateTimeField()),
            ("expires_at",models.DateTimeField()),
            ("submitted_at",models.DateTimeField(null=True)),
            ("essay",models.TextField(max_length=30000,blank=True)),
            ("recording",models.BinaryField(null=True,editable=False)),
            ("recording_type",models.CharField(max_length=40,blank=True)),
            ("recording_size",models.PositiveIntegerField(default=0)),
        ],options={"constraints":[
            models.CheckConstraint(condition=models.Q(expires_at__gt=models.F("started_at")), name="readiness_remote_timer"),
            models.CheckConstraint(condition=models.Q(submitted_at__isnull=True) | models.Q(submitted_at__gte=models.F("started_at"),submitted_at__lte=models.F("expires_at")), name="readiness_remote_submit_time"),
            models.CheckConstraint(condition=models.Q(recording_size__lte=5242880), name="readiness_remote_recording_limit"),
        ]})
    ]
