import uuid
import django.core.validators
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


PROTECT = django.db.models.deletion.PROTECT


def base():
    return [('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
        ('institution', models.ForeignKey(on_delete=PROTECT, to='institutions.institution')),
        ('created_at', models.DateTimeField(auto_now_add=True))]


def owned():
    return base() + [('allocation', models.ForeignKey(on_delete=PROTECT, to='teaching_learning.curriculumallocation')),
        ('teacher', models.ForeignKey(on_delete=PROTECT, to='tenants.institutionmembership'))]


class Migration(migrations.Migration):
    dependencies = [('teaching_learning', '0001_initial'), ('tenants', '0003_staff_metadata'), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]

    operations = [
        migrations.CreateModel(name='SchemeOfWork', fields=owned() + [
            ('created_by', models.ForeignKey(on_delete=PROTECT, to=settings.AUTH_USER_MODEL)),
            ('title', models.CharField(max_length=200)),
            ('status', models.CharField(choices=[('draft', 'Draft'), ('ready', 'Ready')], default='draft', max_length=12)),
            ('version', models.PositiveIntegerField(default=1)), ('updated_at', models.DateTimeField(auto_now=True))],
            options={'ordering': ('-pk',), 'indexes': [models.Index(fields=('institution', 'allocation', 'teacher'), name='scheme_scope_teacher')], 'constraints': [
                models.CheckConstraint(condition=models.Q(status__in=('draft', 'ready')), name='scheme_status_valid'),
                models.CheckConstraint(condition=models.Q(version__gte=1), name='scheme_version_positive')]}),
        migrations.CreateModel(name='SchemeItem', fields=base() + [
            ('scheme', models.ForeignKey(on_delete=PROTECT, related_name='items', to='teaching_learning.schemeofwork')),
            ('position', models.PositiveIntegerField(validators=[django.core.validators.MinValueValidator(1)])),
            ('title', models.CharField(max_length=200)), ('target_date', models.DateField(blank=True, null=True)),
            ('notes', models.TextField(blank=True))], options={'ordering': ('position', 'pk'), 'constraints': [
                models.UniqueConstraint(fields=('scheme', 'position'), name='scheme_item_order_unique'),
                models.CheckConstraint(condition=models.Q(position__gte=1), name='scheme_item_order_positive')]}),
        migrations.CreateModel(name='LessonPlan', fields=owned() + [
            ('created_by', models.ForeignKey(on_delete=PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ('family', models.UUIDField(default=uuid.uuid4, editable=False)), ('revision', models.PositiveIntegerField(default=1)),
            ('previous', models.OneToOneField(blank=True, null=True, on_delete=PROTECT, related_name='next_revision', to='teaching_learning.lessonplan')),
            ('revision_by', models.ForeignKey(on_delete=PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ('revision_reason', models.CharField(blank=True, max_length=500)),
            ('scheme_item', models.ForeignKey(blank=True, null=True, on_delete=PROTECT, to='teaching_learning.schemeitem')),
            ('intended_date', models.DateField()), ('title', models.CharField(max_length=200)),
            ('learning_intentions', models.TextField(blank=True)), ('activities', models.TextField(blank=True)),
            ('resource_notes', models.TextField(blank=True)), ('assessment_approach', models.TextField(blank=True)),
            ('status', models.CharField(choices=[('draft', 'Draft'), ('ready', 'Ready')], default='draft', max_length=12)),
            ('version', models.PositiveIntegerField(default=1)), ('ready_at', models.DateTimeField(blank=True, editable=False, null=True)),
            ('updated_at', models.DateTimeField(auto_now=True))], options={'ordering': ('-pk',), 'indexes': [models.Index(fields=('institution', 'allocation', 'intended_date'), name='lesson_plan_scope_date')], 'constraints': [
                models.UniqueConstraint(fields=('family', 'revision'), name='lesson_plan_revision_unique'),
                models.CheckConstraint(condition=models.Q(revision__gte=1, version__gte=1), name='lesson_plan_versions_positive'),
                models.CheckConstraint(condition=models.Q(status='draft', ready_at__isnull=True) | models.Q(status='ready', ready_at__isnull=False), name='lesson_plan_ready_shape'),
                models.CheckConstraint(condition=models.Q(previous__isnull=True, revision=1, revision_reason='') | (models.Q(previous__isnull=False, revision__gt=1) & ~models.Q(revision_reason='')), name='lesson_plan_revision_shape')]}),
        migrations.CreateModel(name='LessonDelivery', fields=owned() + [
            ('recorded_by', models.ForeignKey(on_delete=PROTECT, to=settings.AUTH_USER_MODEL)),
            ('plan', models.ForeignKey(blank=True, null=True, on_delete=PROTECT, related_name='deliveries', to='teaching_learning.lessonplan')),
            ('delivery_date', models.DateField()), ('start_time', models.TimeField(blank=True, null=True)),
            ('end_time', models.TimeField(blank=True, null=True)), ('notes', models.TextField(blank=True)),
            ('reason', models.CharField(blank=True, max_length=500)),
            ('previous', models.OneToOneField(blank=True, null=True, on_delete=PROTECT, related_name='successor', to='teaching_learning.lessondelivery')),
            ('voided', models.BooleanField(default=False))], options={'ordering': ('-delivery_date', '-pk'),
                'indexes': [models.Index(fields=('institution', 'allocation', 'delivery_date'), name='lesson_delivery_scope_date')], 'constraints': [
                    models.CheckConstraint(condition=models.Q(start_time__isnull=True, end_time__isnull=True) | models.Q(start_time__isnull=False, end_time__isnull=False, end_time__gt=models.F('start_time')), name='lesson_delivery_time_order'),
                    models.CheckConstraint(condition=models.Q(previous__isnull=True, voided=False) | ~models.Q(reason=''), name='lesson_delivery_reason_required'),
                    models.CheckConstraint(condition=models.Q(voided=False) | models.Q(previous__isnull=False), name='lesson_void_has_previous')]}),
        migrations.CreateModel(name='SchemeItemObjective', fields=base() + [
            ('objective', models.ForeignKey(on_delete=PROTECT, to='teaching_learning.curriculumobjective')),
            ('item', models.ForeignKey(on_delete=PROTECT, related_name='objective_links', to='teaching_learning.schemeitem'))],
            options={'constraints': [models.UniqueConstraint(fields=('item', 'objective'), name='scheme_item_objective_unique')]}),
        migrations.CreateModel(name='LessonPlanObjective', fields=base() + [
            ('objective', models.ForeignKey(on_delete=PROTECT, to='teaching_learning.curriculumobjective')),
            ('plan', models.ForeignKey(on_delete=PROTECT, related_name='objective_links', to='teaching_learning.lessonplan'))],
            options={'constraints': [models.UniqueConstraint(fields=('plan', 'objective'), name='lesson_plan_objective_unique')]}),
        migrations.CreateModel(name='LessonDeliveryObjective', fields=base() + [
            ('objective', models.ForeignKey(on_delete=PROTECT, to='teaching_learning.curriculumobjective')),
            ('delivery', models.ForeignKey(on_delete=PROTECT, related_name='objective_links', to='teaching_learning.lessondelivery'))],
            options={'constraints': [models.UniqueConstraint(fields=('delivery', 'objective'), name='lesson_delivery_objective_unique')]}),
    ]
