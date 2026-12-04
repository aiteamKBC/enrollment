from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('programme_suitability', '0028_alter_cataloggroup_accept_new_learners_and_more')]
    operations = [migrations.CreateModel(
        name='CatalogProgrammeReviews',
        fields=[
            ('programme', models.OneToOneField(primary_key=True, serialize=False, related_name='review_definitions', on_delete=django.db.models.deletion.CASCADE, to='programme_suitability.catalogprogramme')),
            ('source_programme_id', models.CharField(max_length=200)),
            ('source_project_id', models.CharField(max_length=100)),
            ('source_branch_id', models.CharField(max_length=100)),
            ('source_branch_name', models.CharField(max_length=100)),
            ('snapshot', models.JSONField(default=dict)),
            ('fingerprint', models.CharField(max_length=64)),
            ('last_synced_at', models.DateTimeField()),
        ],
    )]
