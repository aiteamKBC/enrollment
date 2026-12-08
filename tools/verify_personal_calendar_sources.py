"""Audit the LOCAL Programme Structure source. Never connects to LMS."""
import hashlib
import json
from pathlib import Path
import activate_delivery_session_dates as target
from django.db import transaction, connections
from django.db.migrations.executor import MigrationExecutor
from django.db.models import Count
from programme_suitability.catalog_models import CatalogProgramme
from programme_delivery_sessions.models import DeliverySession, ProgrammeScheduleSync
from personal_calendar.models import LearningCalendar, LearningCalendarRevision, ProgrammeSessionSnapshot

ROOT = Path(__file__).resolve().parents[1]
owner = target.target_connection()
env_hash = hashlib.sha256((ROOT / 'backend/.env').read_bytes()).hexdigest()
with transaction.atomic(using=owner.alias):
    with owner.cursor() as cursor:
        cursor.execute('SET TRANSACTION READ ONLY')
    assert not MigrationExecutor(owner).migration_plan([('personal_calendar', '0001_initial')])
    tables = set(owner.introspection.table_names())
    assert all(model._meta.db_table in tables for model in (LearningCalendar, LearningCalendarRevision, ProgrammeSessionSnapshot))
result = {'target': 'Enrolment Corner', 'calendarMigrationApplied': True, 'source': 'local_programme_structure',
          'directLmsConnectionUsed': False, 'programmes': [], 'mutationsExecuted': False}
with transaction.atomic():
    with connections['default'].cursor() as cursor:
        cursor.execute('SET TRANSACTION READ ONLY')
    result['duplicateSessionIdentities'] = DeliverySession.objects.values('delivery_id', 'curriculum_revision_id', 'source_key').annotate(n=Count('id')).filter(n__gt=1).count()
    assert result['duplicateSessionIdentities'] == 0
    for programme in CatalogProgramme.objects.filter(source_system='lms', archived_at__isnull=True):
        rows = DeliverySession.objects.filter(programme=programme)
        state = ProgrammeScheduleSync.objects.filter(programme=programme).first()
        result['programmes'].append({'code': programme.code, 'records': rows.count(),
            'dated': rows.filter(delivery_date__isnull=False).count(),
            'dateOnly': rows.filter(delivery_date__isnull=False, start_at__isnull=True).count(),
            'missingDates': rows.filter(delivery_date__isnull=True).count(),
            'synced': bool(state and state.last_success_at), 'lastError': state.last_error if state else None})
assert env_hash == hashlib.sha256((ROOT / 'backend/.env').read_bytes()).hexdigest()
result['originalEnvUnchanged'] = True
(ROOT / 'private/personal-calendar-local-source-audit.json').write_text(json.dumps(result, indent=2))
print(json.dumps(result))
owner.close()
