"""Refresh only linked Aptem IDs and statuses, without writing to the source."""
import argparse
import json
from pathlib import Path
from urllib.parse import urlparse

import psycopg

from copy_database import EXPECTED_HOST, PRIVATE, ROOT, source_url


def read_statuses(source):
    with source.cursor() as cursor:
        cursor.execute('''SELECT DISTINCT a."ID", a."Program-Status" FROM "LMS"."Aptem_users" a WHERE EXISTS (
            SELECT 1 FROM enrolment."Created_users" u WHERE a."ID"::numeric = CASE
            WHEN btrim(u.aptem_id::text) ~ '^[0-9]{1,19}$' THEN btrim(u.aptem_id::text)::numeric ELSE NULL END)''')
        return cursor.fetchall()


def known_statuses(records):
    statuses = {}
    for identifier, status in records:
        if not status or not status.strip():
            continue
        if identifier in statuses and status != statuses[identifier]:
            raise RuntimeError('Aptem returned conflicting statuses for a linked identifier.')
        statuses[identifier] = status
    return statuses


def update_reference(cursor, statuses):
    """Apply explicit statuses only, leaving absent rows and their age intact."""
    if not statuses:
        return
    cursor.executemany('''INSERT INTO enrollment_reference.aptem_status ("ID", "Program-Status") VALUES (%s,%s)
        ON CONFLICT ("ID") DO UPDATE SET "Program-Status"=excluded."Program-Status", refreshed_at=now()''',
                       statuses.items())
    cursor.execute('SELECT count(*) FROM enrollment_reference.aptem_status WHERE "ID"=ANY(%s)', [list(statuses)])
    if cursor.fetchone()[0] != len(statuses):
        raise RuntimeError('Reference verification failed.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target', type=Path, default=PRIVATE / 'target-database.json')
    parser.add_argument('--schema-only', action='store_true')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    target = json.loads(args.target.read_text())
    local_directory = target.get('verified_local_directory')
    host = (urlparse(target['url']).hostname or '').replace('-pooler', '')
    if host != EXPECTED_HOST and not local_directory:
        raise SystemExit('Wrong reference-cache target.')
    if local_directory and not args.schema_only:
        raise SystemExit('Do not copy real reference rows into the synthetic test database.')
    statuses = {}
    if not args.schema_only:
        with psycopg.connect(source_url(), connect_timeout=20) as source:
            source.read_only = True
            statuses = known_statuses(read_statuses(source))
    with psycopg.connect(target['url'], connect_timeout=20) as connection:
        connection.read_only = not args.apply
        with connection.cursor() as cursor:
            if local_directory:
                cursor.execute('SHOW data_directory')
                if Path(cursor.fetchone()[0]).resolve() != Path(local_directory).resolve():
                    raise SystemExit('Wrong local test server.')
            if args.apply:
                cursor.execute((ROOT / 'database/reference-schema.sql').read_text(encoding='utf-8'))
                update_reference(cursor, statuses)
    print('Reference schema/refresh', 'applied' if args.apply else 'planned', '; rows with known status:', len(statuses))


if __name__ == '__main__':
    main()
