from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ('programme_suitability', '0026_cohortgroupallocationevent_and_more'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='catalogcohort', name='catalog_cohort_intake_date_order',
        ),
        migrations.RemoveField(model_name='catalogcohort', name='intake_start_date'),
        migrations.RemoveField(model_name='catalogcohort', name='intake_end_date'),
    ]
