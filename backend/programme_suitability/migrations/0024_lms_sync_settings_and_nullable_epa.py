import uuid
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('programme_suitability', '0023_catalog_lms_curriculum_hours')]

    operations = [
        migrations.AlterField(
            model_name='catalogcohort', name='epa_period',
            field=models.PositiveIntegerField(blank=True, null=True, validators=[MinValueValidator(0), MaxValueValidator(3650)]),
        ),
        migrations.AddField(
            model_name='catalogcohort', name='source_apprenticeship_end_date',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.CreateModel(
            name='CatalogLmsSyncSetting',
            fields=[
                ('programme', models.OneToOneField(primary_key=True, serialize=False, related_name='lms_sync_setting', on_delete=django.db.models.deletion.CASCADE, to='programme_suitability.catalogprogramme')),
                ('enabled', models.BooleanField(default=False)),
                ('interval_value', models.PositiveIntegerField(default=1)),
                ('interval_unit', models.CharField(max_length=7, default='days')),
                ('mode', models.CharField(max_length=20, default='approval')),
                ('last_success_at', models.DateTimeField(blank=True, null=True)),
                ('next_sync_at', models.DateTimeField(blank=True, null=True)),
                ('status', models.CharField(default='idle', max_length=20)),
                ('pending_changes', models.PositiveIntegerField(default=0)),
                ('last_error', models.TextField(blank=True)),
                ('lease_until', models.DateTimeField(blank=True, null=True)),
                ('lease_token', models.UUIDField(blank=True, null=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
        ),
        migrations.CreateModel(
            name='CatalogLmsSyncRun',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('kind', models.CharField(max_length=12)),
                ('status', models.CharField(max_length=20)),
                ('detected', models.JSONField(default=dict)),
                ('applied', models.PositiveIntegerField(default=0)),
                ('error_code', models.CharField(blank=True, max_length=100)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('programme', models.ForeignKey(related_name='lms_sync_runs', on_delete=django.db.models.deletion.CASCADE, to='programme_suitability.catalogprogramme')),
            ],
        ),
    ]
