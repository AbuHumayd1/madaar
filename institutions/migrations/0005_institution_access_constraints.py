from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('institutions', '0004_institution_access')]
    operations = [
        migrations.AddConstraint(model_name='institution', constraint=models.CheckConstraint(condition=models.Q(plan__in=['', 'starter', 'growth', 'professional', 'enterprise']), name='institution_valid_plan')),
        migrations.AddConstraint(model_name='institution', constraint=models.CheckConstraint(condition=models.Q(access_state__in=['legacy', 'pending', 'active', 'suspended']), name='institution_valid_access_state')),
        migrations.AddConstraint(model_name='institution', constraint=models.CheckConstraint(condition=~models.Q(access_state='active') | ~models.Q(plan=''), name='institution_active_requires_plan')),
    ]
