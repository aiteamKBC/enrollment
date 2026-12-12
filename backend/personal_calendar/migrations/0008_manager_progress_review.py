from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies=[('personal_calendar','0007_outlook_hold_lifecycle')]
    operations=[migrations.AddField('meetingreservation','manager_review',models.JSONField(default=dict))]
