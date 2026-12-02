import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('programme_suitability', '0022_skills_radar_screening_rating_bounds')]

    operations = [
        migrations.AddField(
            model_name='catalogcohort', name='source_status',
            field=models.CharField(blank=True, max_length=40),
        ),
        migrations.AddField(
            model_name='cataloggroup', name='source_status',
            field=models.CharField(blank=True, max_length=40),
        ),
        migrations.AlterField(
            model_name='cataloggroup', name='weekday',
            field=models.PositiveIntegerField(
                blank=True, null=True,
                validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(7)],
            ),
        ),
        migrations.AlterField(
            model_name='cataloggroup', name='start_time',
            field=models.TimeField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name='cataloggroup', name='end_time',
            field=models.TimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='catalogmodule', name='source_cohort_external_id',
            field=models.CharField(blank=True, max_length=200),
        ),
        migrations.AddField(
            model_name='catalogmodule', name='source_group_external_id',
            field=models.CharField(blank=True, max_length=200),
        ),
        migrations.AddField(
            model_name='catalogmodule', name='source_status',
            field=models.CharField(blank=True, max_length=40),
        ),
        migrations.AddField(
            model_name='catalogmodule', name='source_relationship',
            field=models.CharField(blank=True, max_length=40),
        ),
        migrations.AddField(
            model_name='catalogmodule', name='lms_source_type',
            field=models.CharField(blank=True, max_length=100),
        ),
        migrations.AddField(
            model_name='catalogmodule', name='lms_source_id',
            field=models.CharField(blank=True, max_length=200),
        ),
        migrations.AddField(
            model_name='catalogmodule', name='scheduled_start_date',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='catalogmodule', name='scheduled_end_date',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='catalogmodulerevision', name='source_curriculum',
            field=models.JSONField(default=dict),
        ),
    ]
