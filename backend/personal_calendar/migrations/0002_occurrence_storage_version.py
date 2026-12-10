from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [('personal_calendar', '0001_initial')]
    operations = [migrations.AddField(model_name='learningcalendar', name='occurrence_storage_version', field=models.PositiveSmallIntegerField(default=0))]
