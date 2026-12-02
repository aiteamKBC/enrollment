"""Restore authoritative cohort values from accepted LMS source links."""
from datetime import date

from django.db import migrations


def backfill(apps, schema_editor):
    Link = apps.get_model('programme_suitability', 'CatalogSourceLink')
    Cohort = apps.get_model('programme_suitability', 'CatalogCohort')
    database = schema_editor.connection.alias
    links = Link.objects.using(database).filter(source_entity_type='cohort', local_entity_type='cohort')
    for link in links.iterator():
        accepted = link.accepted_state or {}
        values = {}
        if 'epa_period' in accepted:
            values['epa_period'] = accepted['epa_period']
        if 'apprenticeship_end_date' in accepted:
            source_date = accepted['apprenticeship_end_date']
            values['source_apprenticeship_end_date'] = date.fromisoformat(source_date) if source_date else None
        if values:
            Cohort.objects.using(database).filter(pk=link.local_record_id, source_system='lms').update(**values)


class Migration(migrations.Migration):
    dependencies = [('programme_suitability', '0024_lms_sync_settings_and_nullable_epa')]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
