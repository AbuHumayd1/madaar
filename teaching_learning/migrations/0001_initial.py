import uuid
import django.core.validators
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = [
        ('institutions', '0003_institutional_core'),
        ('subjects', '0002_content_ownership'),
        ('questions', '0005_content_ownership'),
        ('groups', '0001_initial'),
    ]
    operations = [
        migrations.CreateModel(
            name='CurriculumVersion',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('family', models.UUIDField(default=uuid.uuid4, editable=False)),
                ('revision', models.PositiveIntegerField(default=1, validators=[django.core.validators.MinValueValidator(1)])),
                ('title', models.CharField(max_length=200)),
                ('status', models.CharField(choices=[('draft', 'Draft'), ('published', 'Published')], default='draft', max_length=16)),
                ('published_at', models.DateTimeField(blank=True, editable=False, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('institution', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='institutions.institution')),
                ('subject', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='subjects.subject')),
            ],
            options={'ordering': ('title', '-revision', 'pk'), 'constraints': [
                models.UniqueConstraint(fields=('family', 'revision'), name='curriculum_family_revision'),
                models.CheckConstraint(condition=models.Q(revision__gte=1), name='curriculum_revision_positive'),
                models.CheckConstraint(condition=models.Q(status='draft', published_at__isnull=True) |
                    models.Q(status='published', published_at__isnull=False), name='curriculum_publish_shape'),
            ]},
        ),
        migrations.CreateModel(
            name='CurriculumObjective',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('code', models.CharField(max_length=64)),
                ('title', models.CharField(max_length=200)),
                ('description', models.TextField(blank=True)),
                ('topic_name', models.CharField(blank=True, editable=False, max_length=160)),
                ('position', models.PositiveIntegerField(validators=[django.core.validators.MinValueValidator(1)])),
                ('institution', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='institutions.institution')),
                ('curriculum', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='objectives', to='teaching_learning.curriculumversion')),
                ('topic', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to='questions.topic')),
            ],
            options={'ordering': ('position', 'pk'), 'constraints': [
                models.UniqueConstraint(fields=('curriculum', 'code'), name='curriculum_objective_code'),
                models.UniqueConstraint(fields=('curriculum', 'position'), name='curriculum_objective_order'),
            ]},
        ),
        migrations.CreateModel(
            name='CurriculumAllocation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('period_key', models.PositiveBigIntegerField(default=0, editable=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('institution', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='institutions.institution')),
                ('curriculum', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='allocations', to='teaching_learning.curriculumversion')),
                ('session', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='institutions.academicsession')),
                ('period', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to='institutions.academicperiod')),
                ('group', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='groups.group')),
            ],
            options={'constraints': [
                models.UniqueConstraint(fields=('curriculum', 'session', 'group', 'period_key'), name='curriculum_allocation_unique'),
                models.CheckConstraint(condition=models.Q(period__isnull=True, period_key=0) |
                    models.Q(period__isnull=False, period_key=models.F('period')), name='curriculum_period_key'),
            ]},
        ),
    ]
