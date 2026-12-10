from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('tenants', '0002_remove_institutionmembership_unique_active_institution_membership_and_more')]
    operations = [
        migrations.AddField(model_name='institutionmembership', name='job_title', field=models.CharField(blank=True, max_length=100)),
        migrations.AddField(model_name='institutionmembership', name='department', field=models.CharField(blank=True, max_length=100)),
    ]
