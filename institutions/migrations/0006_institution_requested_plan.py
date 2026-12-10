from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('institutions', '0005_institution_access_constraints')]
    operations = [
        migrations.AddField(model_name='institution', name='requested_plan', field=models.CharField(blank=True, default='', max_length=20, choices=[('starter', 'Starter'), ('growth', 'Growth'), ('professional', 'Professional'), ('enterprise', 'Enterprise')])),
        migrations.AddConstraint(model_name='institution', constraint=models.CheckConstraint(condition=models.Q(requested_plan__in=['', 'starter', 'growth', 'professional', 'enterprise']), name='institution_valid_requested_plan')),
    ]
