from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('institutions', '0003_institutional_core')]
    operations = [
        migrations.AddField(model_name='institution', name='plan', field=models.CharField(blank=True, default='', max_length=20, choices=[('starter', 'Starter'), ('growth', 'Growth'), ('professional', 'Professional'), ('enterprise', 'Enterprise')])),
        migrations.AddField(model_name='institution', name='access_state', field=models.CharField(default='legacy', max_length=16, choices=[('legacy', 'Existing access — awaiting configuration'), ('pending', 'Awaiting approval'), ('active', 'Active'), ('suspended', 'Suspended')])),
        migrations.AddField(model_name='institution', name='capability_grants', field=models.JSONField(blank=True, default=dict)),
    ]
