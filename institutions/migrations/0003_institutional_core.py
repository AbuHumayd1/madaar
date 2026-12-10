from django.db import migrations, models
import django.db.models.deletion as deletion


def base_fields():
    return [('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('created_at', models.DateTimeField(auto_now_add=True)), ('updated_at', models.DateTimeField(auto_now=True)),
            ('institution', models.ForeignKey(on_delete=deletion.PROTECT, to='institutions.institution'))]


class Migration(migrations.Migration):
    dependencies = [('institutions', '0002_workspace_mode_result_release'), ('candidates', '0001_initial'),
                    ('groups', '0002_remove_groupmembership_unique_active_group_membership_and_more'),
                    ('subjects', '0002_content_ownership'), ('tenants', '0002_remove_institutionmembership_unique_active_institution_membership_and_more')]
    operations = [
        migrations.CreateModel(name='AcademicSession', fields=base_fields() + [
            ('name', models.CharField(max_length=100)), ('start_date', models.DateField()), ('end_date', models.DateField()),
            ('status', models.CharField(choices=[('planned', 'Planned'), ('active', 'Active'), ('closed', 'Closed')], default='planned', max_length=16)),
            ('current_for', models.OneToOneField(blank=True, editable=False, null=True, on_delete=deletion.PROTECT, related_name='current_academic_session', to='institutions.institution'))],
            options={'ordering': ('-start_date', '-pk'), 'constraints': [
                models.UniqueConstraint(fields=('institution', 'name'), name='academic_session_name_unique'),
                models.CheckConstraint(condition=models.Q(end_date__gte=models.F('start_date')), name='academic_session_dates'),
                models.CheckConstraint(condition=models.Q(current_for__isnull=True) | models.Q(current_for=models.F('institution')), name='academic_session_current_owner')]}),
        migrations.CreateModel(name='AcademicPeriod', fields=base_fields() + [
            ('name', models.CharField(max_length=100)), ('position', models.PositiveSmallIntegerField(default=1)),
            ('start_date', models.DateField()), ('end_date', models.DateField()),
            ('session', models.ForeignKey(on_delete=deletion.PROTECT, related_name='periods', to='institutions.academicsession')),
            ('current_for', models.OneToOneField(blank=True, editable=False, null=True, on_delete=deletion.PROTECT, related_name='current_period', to='institutions.academicsession'))],
            options={'ordering': ('session_id', 'position', 'pk'), 'constraints': [
                models.UniqueConstraint(fields=('session', 'name'), name='academic_period_name_unique'),
                models.UniqueConstraint(fields=('session', 'position'), name='academic_period_order_unique'),
                models.CheckConstraint(condition=models.Q(position__gte=1), name='academic_period_positive_order'),
                models.CheckConstraint(condition=models.Q(end_date__gte=models.F('start_date')), name='academic_period_dates'),
                models.CheckConstraint(condition=models.Q(current_for__isnull=True) | models.Q(current_for=models.F('session')), name='academic_period_current_owner')]}),
        migrations.CreateModel(name='Enrolment', fields=base_fields() + [
            ('start_date', models.DateField()), ('end_date', models.DateField(blank=True, null=True)),
            ('status', models.CharField(max_length=16, default='active', choices=[('active', 'Active'), ('completed', 'Completed'), ('transferred', 'Transferred'), ('graduated', 'Graduated'), ('withdrawn', 'Withdrawn')])),
            ('candidate', models.ForeignKey(on_delete=deletion.PROTECT, related_name='enrolments', to='candidates.candidate')),
            ('group', models.ForeignKey(on_delete=deletion.PROTECT, related_name='enrolments', to='groups.group')),
            ('session', models.ForeignKey(on_delete=deletion.PROTECT, related_name='enrolments', to='institutions.academicsession')),
            ('period', models.ForeignKey(blank=True, null=True, on_delete=deletion.PROTECT, related_name='enrolments', to='institutions.academicperiod'))],
            options={'ordering': ('-start_date', '-pk'), 'constraints': [
                models.CheckConstraint(condition=models.Q(end_date__isnull=True) | models.Q(end_date__gte=models.F('start_date')), name='enrolment_dates'),
                models.UniqueConstraint(fields=('candidate', 'session', 'start_date'), name='enrolment_candidate_start_unique')]}),
        migrations.CreateModel(name='TeachingAssignment', fields=base_fields() + [
            ('period_key', models.PositiveBigIntegerField(default=0, editable=False)), ('is_active', models.BooleanField(default=True)),
            ('teacher', models.ForeignKey(on_delete=deletion.PROTECT, related_name='teaching_assignments', to='tenants.institutionmembership')),
            ('subject', models.ForeignKey(on_delete=deletion.PROTECT, related_name='teaching_assignments', to='subjects.subject')),
            ('group', models.ForeignKey(on_delete=deletion.PROTECT, related_name='teaching_assignments', to='groups.group')),
            ('session', models.ForeignKey(on_delete=deletion.PROTECT, related_name='teaching_assignments', to='institutions.academicsession')),
            ('period', models.ForeignKey(blank=True, null=True, on_delete=deletion.PROTECT, to='institutions.academicperiod'))],
            options={'ordering': ('-pk',), 'constraints': [
                models.UniqueConstraint(fields=('teacher', 'subject', 'group', 'session', 'period_key'), name='teaching_assignment_unique'),
                models.CheckConstraint(condition=models.Q(period__isnull=True, period_key=0) | models.Q(period__isnull=False, period_key=models.F('period')), name='teaching_assignment_period_key')]}),
    ]
