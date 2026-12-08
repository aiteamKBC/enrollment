"""Inspect exact approved calendar migration; --apply performs only that plan."""
import argparse
import hashlib
import json
from pathlib import Path
import activate_delivery_session_dates as target
from django.db import transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.operations.models import CreateModel

ROOT = Path(__file__).resolve().parents[1]
TARGET = ('personal_calendar', '0001_initial')
AUDIT = ROOT / 'private/personal-calendar-activation-inspection.json'
SQL = ROOT / 'private/personal-calendar-activation.sql'
MIGRATION = ROOT / 'backend/personal_calendar/migrations/0001_initial.py'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    connection = target.target_connection()
    with transaction.atomic(using=connection.alias):
        with connection.cursor() as cursor:
            cursor.execute('SET TRANSACTION READ ONLY')
        executor = MigrationExecutor(connection)
        before_applied = set(executor.loader.applied_migrations)
        plan = executor.migration_plan([TARGET])
        assert [(m.app_label, m.name, backwards) for m, backwards in plan] in ([], [(TARGET[0], TARGET[1], False)])
        migration = executor.loader.graph.nodes[TARGET]
        assert len(migration.operations) == 3 and all(isinstance(op, CreateModel) for op in migration.operations)
        assert {op.name for op in migration.operations} == {'ProgrammeSessionSnapshot', 'LearningCalendar', 'LearningCalendarRevision'}
        statements = executor.loader.collect_sql([(migration, False)])
        protected = target.protected_fingerprints(connection)
    sql = '\n'.join(statements)
    digest = hashlib.sha256(MIGRATION.read_bytes()).hexdigest()
    result = {'target': 'Enrolment Corner', 'separateFromLms': True, 'migration': '.'.join(TARGET),
              'plan': [(m.app_label, m.name) for m, _ in plan], 'alreadyApplied': not bool(plan),
              'operations': [op.name for op in migration.operations], 'migrationSha256': digest,
              'sqlSha256': hashlib.sha256(sql.encode()).hexdigest(), 'protected': protected}
    if not args.apply:
        SQL.write_text(sql, encoding='utf-8')
        AUDIT.write_text(json.dumps(result, indent=2), encoding='utf-8')
    else:
        inspected = json.loads(AUDIT.read_text(encoding='utf-8'))
        assert inspected['migrationSha256'] == digest and inspected['sqlSha256'] == result['sqlSha256']
        assert hashlib.sha256(SQL.read_text(encoding='utf-8').encode()).hexdigest() == result['sqlSha256']
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_lock(hashtext('approved-personal-calendar-migration'))")
            assert cursor.fetchone()[0]
        try:
            executor.migrate([TARGET], plan=plan)
            applied = set(MigrationExecutor(connection).loader.applied_migrations)
            assert applied - before_applied == ({TARGET} if plan else set())
            assert target.protected_fingerprints(connection) == protected
            result.update(applied=True, unrelatedMigrationsApplied=False, protectedCatalogueUnchanged=True)
            (ROOT / 'private/personal-calendar-activation-result.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
        finally:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(hashtext('approved-personal-calendar-migration'))")
    print(json.dumps({k: v for k, v in result.items() if k != 'protected'}))
    connection.close()


if __name__ == '__main__':
    main()
