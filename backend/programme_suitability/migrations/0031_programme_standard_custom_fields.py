from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('programme_suitability', '0030_programme_epao_contact_details')]
    operations = [
        migrations.AddField(
            model_name='catalogprogramme', name='standard',
            field=models.CharField(blank=True, default='', max_length=500),
        ),
        migrations.AddField(
            model_name='catalogprogramme', name='custom_fields',
            field=models.JSONField(blank=True, default=list),
        ),
    ]
