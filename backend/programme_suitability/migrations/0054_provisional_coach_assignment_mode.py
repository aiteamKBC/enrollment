from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('programme_suitability', '0053_external_first_session_booking'),
    ]

    operations = [
        migrations.AlterField(
            model_name='learnercoachassignment',
            name='mode',
            field=models.CharField(
                max_length=16,
                choices=[('inherit', 'Group default'), ('individual', 'Individual'),
                         ('provisional', 'Automatic provisional'),
                         ('unassigned', 'Explicitly unassigned')],
            ),
        ),
    ]
