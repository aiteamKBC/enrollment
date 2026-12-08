"""Approved, bounded Enrolment migration and real LMS schedule activation.

Default mode only inspects. --apply requires the inspected exact migration plan;
--sync writes only the feature's Enrolment-owned tables. LMS stays READ ONLY.
"""
import argparse
import copy
import hashlib
import json
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
os.environ['DJANGO_SETTINGS_MODULE'] = 'enrollment_service.settings'
os.environ['CURRICULUM_WARM'] = '0'
os.environ['ENGLAND_HOLIDAY_AUTO_SYNC'] = '0'
import django
django.setup()
from django.db import connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.operations.models import CreateModel
from django.db.models import Count
from programme_suitability import catalog_models as catalogue
from programme_delivery_sessions import service, source
from programme_delivery_sessions.models import DeliverySession

TARGET = ('programme_delivery_sessions', '0001_initial')
EXPECTED_HOST = 'ep-delicate-lab-aqejxa89-pooler.c-8.us-east-1.aws.neon.tech'
DIRECT_HOST = EXPECTED_HOST.replace('-pooler.', '.')
MIGRATION = ROOT / 'backend/programme_delivery_sessions/migrations/0001_initial.py'
AUDIT = ROOT / 'private/delivery-dates-activation-inspection.json'
PROTECTED = (catalogue.CatalogProgramme, catalogue.CatalogCohort, catalogue.CatalogGroup,
             catalogue.CatalogModule, catalogue.CatalogModuleRevision, catalogue.CatalogDelivery,
             catalogue.CatalogKsb, catalogue.CatalogSourceLink)


def target_connection():
    original = connections['default'].settings_dict
    assert original['ENGINE'] == 'django.db.backends.postgresql'
    assert original['HOST'] in (EXPECTED_HOST, DIRECT_HOST) and original['NAME'] == 'neondb', 'Enrolment target mismatch.'
    assert urlsplit(os.environ['LMS_READONLY_DATABASE_URL']).hostname not in (EXPECTED_HOST, DIRECT_HOST)
    configuration = copy.deepcopy(original)
    configuration['HOST'] = DIRECT_HOST
    configuration['OPTIONS'].pop('pool', None)
    configuration['CONN_MAX_AGE'] = 0
    connections.databases['delivery_activation'] = configuration
    connection = connections['delivery_activation']
    with connection.cursor() as cursor:
        cursor.execute('SELECT current_database()')
        assert cursor.fetchone()[0] == 'neondb'
    return connection


def protected_fingerprints(connection):
    result = {}
    with connection.cursor() as cursor:
        for model in PROTECTED:
            table = connection.ops.quote_name(model._meta.db_table)
            pk = connection.ops.quote_name(model._meta.pk.column)
            cursor.execute(f"SELECT count(*),md5(coalesce(string_agg(md5(row_to_json(t)::text),'' ORDER BY t.{pk}),'')) FROM {table} t")
            count, digest = cursor.fetchone()
            result[model._meta.label] = {'count': count, 'digest': digest}
    return result


def inspect(connection):
    executor = MigrationExecutor(connection)
    plan = executor.migration_plan([TARGET])
    assert [(m.app_label, m.name, backwards) for m, backwards in plan] in ([], [(TARGET[0], TARGET[1], False)]), 'Unrelated prerequisite migrations found; stop.'
    migration = executor.loader.graph.nodes[TARGET]
    assert all(isinstance(op, CreateModel) for op in migration.operations)
    assert {op.name for op in migration.operations} == {'DeliverySession', 'ProgrammeScheduleSync'}
    assert ('programme_suitability', '0031_programme_standard_custom_fields') in executor.loader.applied_migrations
    result = {'target': 'Enrolment Corner', 'database': 'neondb', 'directEndpointVerified': True,
              'lmsIsSeparate': True, 'migration': '.'.join(TARGET),
              'migrationSha256': hashlib.sha256(MIGRATION.read_bytes()).hexdigest(),
              'alreadyApplied': not bool(plan), 'plan': [(m.app_label, m.name) for m, _ in plan],
              'operations': [op.name for op in migration.operations],
              'protected': protected_fingerprints(connection)}
    return executor, plan, result


def diagnose(programme, raw):
    modules = {m['module_catalogue_id']: m for m in raw['modules']}
    deliveries = list(service.deliveries(programme))
    from enrollment_service.lms_catalogue_source import SOURCE_PROJECT_ID, SOURCE_BRANCH_ID
    links = {str(l.local_record_id): l.source_entity_id for l in catalogue.CatalogSourceLink.objects.filter(
        source_system='lms', source_project_id=SOURCE_PROJECT_ID, source_branch_id=SOURCE_BRANCH_ID,
        local_entity_type='module_delivery', source_entity_type='module_delivery', local_record_id__in=[d.pk for d in deliveries])}
    summaries = []
    for delivery in deliveries:
        sid = links.get(str(delivery.pk)) or delivery.external_id or delivery.module.external_id
        module = modules.get(sid)
        issues = []
        if not module:
            issues.append({'reason': 'source_module_missing', 'sourceModuleId': sid or None})
        elif module['status'] in ('archived', 'deleted', 'inactive'):
            issues.append({'reason': 'source_module_inactive', 'status': module['status']})
        elif module['programme_id'] != programme.external_id:
            issues.append({'reason': 'source_programme_mismatch'})
        elif not delivery.group.cohort.external_id or not delivery.group.external_id:
            issues.append({'reason': 'local_group_or_cohort_has_no_lms_identity',
                           'cohortSourceId': delivery.group.cohort.external_id or None, 'groupSourceId': delivery.group.external_id or None})
        elif (module['cohort_id'], module['group_id']) != (delivery.group.cohort.external_id, delivery.group.external_id):
            issues.append({'reason': 'source_placement_mismatch',
                           'moduleCohortId': module['cohort_id'], 'moduleGroupId': module['group_id'],
                           'deliveryCohortId': delivery.group.cohort.external_id, 'deliveryGroupId': delivery.group.external_id})
        stored = service.get_schedule(delivery)
        expected = [(w, c) for w in delivery.module_revision.source_curriculum.get('weeks', [])
                    for c in w.get('components', []) if c.get('type') in ('live_session', 'live-session')]
        dated = 0
        placement_invalid = bool(issues)
        for week, component in expected:
            attached = [r for r in stored['records'] if r['component_id'] == component['id'] and r['week_id'] == week['id']]
            if any(r['delivery_date'] for r in attached):
                dated += 1
                continue
            if placement_invalid:
                continue
            candidates = [c for c in raw['components'] if c['module_catalogue_id'] == sid
                          and (c['id'] == component['id'] or c.get('copied_from_id') == component['id'])]
            if attached:
                reason = 'lms_date_missing_or_invalid'
            elif not candidates:
                reason = 'pinned_live_component_not_in_current_lms_source'
            elif all(c['status'] in ('archived', 'deleted', 'inactive') for c in candidates):
                reason = 'source_component_inactive'
            else:
                reason = 'pinned_week_identity_or_source_week_not_active'
            issues.append({'reason': reason, 'week': week['week'], 'componentId': component['id']})
        if not expected:
            issues.append({'reason': 'no_live_components_in_pinned_curriculum'})
        summaries.append({'programme': programme.code, 'programmeId': str(programme.pk),
            'cohort': delivery.group.cohort.name, 'cohortId': str(delivery.group.cohort_id),
            'group': delivery.group.name, 'groupId': str(delivery.group_id),
            'module': delivery.module.name, 'deliveryId': str(delivery.pk), 'revisionId': str(delivery.module_revision_id),
            'pinnedLiveComponents': len(expected), 'datedPinnedComponents': dated, 'storedRecords': len(stored['records']),
            'unlinkedOccurrences': sum(not r['component_id'] for r in stored['records']),
            'issues': issues})
    return summaries


def synchronise():
    assert service.ready(), 'Required migration is not available on the application connection.'
    result = {'programmes': [], 'deliveries': []}
    programmes = catalogue.CatalogProgramme.objects.filter(source_system='lms').order_by('code')
    for programme in programmes:
        response = service.refresh_for_sync(programme)
        entry = {'programme': programme.code, 'id': str(programme.pk), **response}
        result['programmes'].append(entry)
        print(json.dumps({'sync': entry}, default=str), flush=True)
        if response['state'] == 'ready':
            raw = source.read(programme.external_id)
            result['deliveries'].extend(diagnose(programme, raw))
    result['totalRows'] = DeliverySession.objects.count()
    result['duplicateIdentities'] = DeliverySession.objects.values('delivery_id', 'curriculum_revision_id', 'source_key').annotate(n=Count('id')).filter(n__gt=1).count()
    assert result['duplicateIdentities'] == 0
    (ROOT / 'private/delivery-dates-live-sync.json').write_text(json.dumps(result, indent=2, default=str), encoding='utf-8')
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--sync', action='store_true')
    args = parser.parse_args()
    connection = target_connection()
    env_before = hashlib.sha256((ROOT / 'backend/.env').read_bytes()).hexdigest()
    try:
        with transaction.atomic(using=connection.alias):
            with connection.cursor() as cursor: cursor.execute('SET TRANSACTION READ ONLY')
            executor, plan, result = inspect(connection)
        if not args.apply and not args.sync:
            AUDIT.write_text(json.dumps(result, indent=2), encoding='utf-8')
            print(json.dumps({key: value for key, value in result.items() if key != 'protected'}))
            return
        saved = json.loads(AUDIT.read_text(encoding='utf-8'))
        assert saved['migrationSha256'] == result['migrationSha256'], 'Migration changed since inspection.'
        if args.apply:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_try_advisory_lock(hashtext('enrolment-delivery-dates-activation'))")
                assert cursor.fetchone()[0], 'Another activation is running.'
            try:
                executor, plan, result = inspect(connection)
                if plan: executor.migrate([TARGET], plan=plan)
            finally:
                with connection.cursor() as cursor: cursor.execute("SELECT pg_advisory_unlock(hashtext('enrolment-delivery-dates-activation'))")
            assert service.ready()
            result['applied'] = True
            print(json.dumps({'migration': '.'.join(TARGET), 'applied': True, 'target': 'Enrolment Corner'}), flush=True)
        if args.sync:
            synchronise()
        after = protected_fingerprints(connection)
        assert after == saved['protected'], 'Existing catalogue data changed; review audit before further actions.'
        assert env_before == hashlib.sha256((ROOT / 'backend/.env').read_bytes()).hexdigest()
        result.update(protectedCatalogueUnchanged=True, originalEnvUnchanged=True)
        (ROOT / 'private/delivery-dates-live-activation.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    finally:
        connection.close()


if __name__ == '__main__': main()
