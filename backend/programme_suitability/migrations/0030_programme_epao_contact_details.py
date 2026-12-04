from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('programme_suitability', '0029_catalog_programme_reviews')]
    operations = [
        migrations.AddField(model_name='catalogprogramme', name='epao_registration_number', field=models.CharField(blank=True, default='', max_length=100)),
        migrations.AddField(model_name='catalogprogramme', name='epao_address', field=models.TextField(blank=True, default='', max_length=4000)),
        migrations.AddField(model_name='catalogprogramme', name='epao_telephone', field=models.CharField(blank=True, default='', max_length=60)),
        migrations.AddField(model_name='catalogprogramme', name='epao_website', field=models.URLField(blank=True, default='', max_length=500)),
        migrations.AddField(model_name='catalogprogramme', name='description_is_local', field=models.BooleanField(default=False, editable=False)),
    ]
