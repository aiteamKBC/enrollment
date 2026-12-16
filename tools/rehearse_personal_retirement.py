"""Retire the legacy table on an isolated restore of the current Enrolment subset.

Consumes a private pg_dump archive, never a remote URL. Only the existing verified
loopback cluster can be written. Unrelated foreign keys/roles from the larger
database are omitted during this scoped rehearsal, not altered on the source.
"""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys
from urllib.parse import unquote, urlparse
from uuid import uuid4

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--source-dump', required=True)
args = parser.parse_args()
source = Path(args.source_dump).resolve()
if not source.is_relative_to((ROOT / 'private').resolve()) or not source.is_file():
    raise SystemExit('The source must be an existing private local pg_dump archive.')
config = json.loads((ROOT / 'private/enrollment_rehearsal.json').read_text(encoding='utf-8'))
parsed = urlparse(config['url'])
if parsed.hostname != '127.0.0.1' or parsed.port != 55439:
    raise SystemExit('Only the existing isolated loopback PostgreSQL cluster is permitted.')
database = 'personal_restore_' + uuid4().hex
with psycopg.connect(config['url'], autocommit=True) as control:
    directory = control.execute('SHOW data_directory').fetchone()[0]
    if Path(directory).resolve() != (ROOT / 'private/postgres-data').resolve():
        raise SystemExit('Unexpected local PostgreSQL data directory.')
    control.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(database)))

env = {**os.environ, 'PGHOST': '127.0.0.1', 'PGPORT': '55439', 'PGDATABASE': database,
       'PGUSER': unquote(parsed.username), 'PGPASSWORD': unquote(parsed.password), 'PGSSLMODE': 'disable'}
env.pop('PGOPTIONS', None)
restore = str(ROOT / 'private/pgsql/bin/pg_restore.exe')
selection = ROOT / '.cache/identity-restore-selection.txt'
result_path = ROOT / '.cache/identity-restored-results.json'
try:
    listing = subprocess.run([restore, '--list', str(source)], capture_output=True, check=True).stdout.decode('utf-8')
    selection.write_text('\n'.join(line for line in listing.splitlines() if ' FK CONSTRAINT ' not in line), encoding='utf-8')
    with psycopg.connect(**{'host': '127.0.0.1', 'port': 55439, 'dbname': database,
                           'user': unquote(parsed.username), 'password': unquote(parsed.password)}, autocommit=True) as db:
        db.execute('CREATE SCHEMA enrolment')
    private_sql = ROOT / 'private/identity-retirement-local-restore.sql'
    subprocess.run([restore, '--file', str(private_sql), '--no-owner', '--no-privileges',
        '--use-list', str(selection), str(source)], env=env, capture_output=True, check=True, timeout=120)
    lines = private_sql.read_text(encoding='utf-8').splitlines()
    neon_option = re.compile(r'ALTER TABLE ONLY enrolment\."[A-Za-z_]+" ALTER COLUMN "[A-Za-z_]+" SET \(pg_attver=[0-9]+\);')
    excluded_options = sum(bool(neon_option.fullmatch(line.strip())) for line in lines)
    restored_sql = '\n'.join(line for line in lines if not neon_option.fullmatch(line.strip()))
    functions = json.loads((source.parent / 'identity-retirement-functions.json').read_text(encoding='utf-8'))
    trigger = re.search(r'^CREATE (?:CONSTRAINT )?TRIGGER ', restored_sql, re.MULTILINE)
    position = trigger.start() if trigger else len(restored_sql)
    function_sql = ';\n'.join(definition.strip().rstrip(';') for definition in functions) + ';\n'
    restored_sql = restored_sql[:position] + function_sql + restored_sql[position:]
    private_sql.write_text(restored_sql, encoding='utf-8')
    restore_result = subprocess.run([str(ROOT / 'private/pgsql/bin/psql.exe'), '-X', '--dbname', database,
        '--set', 'ON_ERROR_STOP=1', '--file', str(private_sql)], env=env, capture_output=True, timeout=120)
    if restore_result.returncode:
        (ROOT / 'private/identity-restore-errors.txt').write_bytes(restore_result.stderr)
        raise RuntimeError('Isolated restore failed; private diagnostics retained.')
    sys.path.insert(0, str(ROOT / 'backend'))
    os.environ.update(CURRICULUM_WARM='0', ENGLAND_HOLIDAY_AUTO_SYNC='0')
    from django.conf import settings
    from enrollment_service import settings_test
    options = {key: getattr(settings_test, key) for key in dir(settings_test) if key.isupper()}
    db = {'ENGINE': 'django.db.backends.postgresql', 'HOST': '127.0.0.1', 'PORT': 55439, 'NAME': database,
          'USER': unquote(parsed.username), 'PASSWORD': unquote(parsed.password)}
    options.update(DATABASES={alias: dict(db) for alias in ('default', 'enrolment')},
                   DATABASE_ROUTERS=['learner_api.routers.EnrolmentRouter'])
    settings.configure(**options)
    import django
    django.setup()
    from django.db import connections
    from enrolment_api.personal_retirement import archive_and_retire, inspect
    connection = connections['enrolment']
    tables = ('Created_users', 'Wizard_Ilr_Learner_Details', 'Wizard_Form_Layouts')
    def fingerprints():
        result = {}
        with connection.cursor() as cursor:
            for table in tables:
                cursor.execute(f'SELECT to_jsonb(t)::text FROM enrolment."{table}" t ORDER BY t.id')
                encoded = '\n'.join(row[0] for row in cursor.fetchall()).encode()
                cursor.execute('SELECT %s::regclass::oid', [f'enrolment."{table}"'])
                result[table] = {'sha256': hashlib.sha256(encoded).hexdigest(), 'oid': cursor.fetchone()[0]}
        return result
    before = fingerprints()
    source_counts = inspect()
    with connection.cursor() as cursor:
        cursor.execute('SELECT to_jsonb(p)::text FROM enrolment."Wizard_Personal_Details" p ORDER BY p.id')
        originals = [json.loads(row[0]) for row in cursor.fetchall()]
    first = archive_and_retire()
    second = archive_and_retire()
    assert first['archived'] == second['archived'] == len(originals)
    assert fingerprints() == before, 'An unrelated table or signed history changed during archival.'
    dropped = archive_and_retire(drop=True)
    assert dropped['dropped'] and not inspect()['table_exists']
    with connection.cursor() as cursor:
        for original in originals:
            cursor.execute('''SELECT "Wizard_draft"->'_retiredPersonalDetails'->%s FROM enrolment."Extended_ILR"
                WHERE "Learner_kind"=%s AND "Learner_id"=%s''',
                [str(original['id']), original['Learner_kind'], original['Learner_id']])
            value = cursor.fetchone()[0]
            assert (json.loads(value) if isinstance(value, str) else value) == original
    assert fingerprints() == before, 'An unrelated table or signed history changed after retirement.'
    outcome = {'restored_source': source_counts, 'exact_originals_preserved': len(originals),
               'idempotent_archive': True, 'legacy_table_dropped_only_in_isolation': True,
               'created_users_unchanged': True, 'signed_ilr_records_unchanged': True,
               'layout_versions_unchanged': True, 'unrelated_table_oids_unchanged': True,
               'local_only_neon_column_options_excluded': excluded_options,
               'source_database_writes': 0}
    result_path.write_text(json.dumps(outcome, indent=2), encoding='utf-8')
    print(json.dumps(outcome))
finally:
    if 'connections' in globals():
        connections.close_all()
    with psycopg.connect(config['url'], autocommit=True) as control:
        control.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(database)))
