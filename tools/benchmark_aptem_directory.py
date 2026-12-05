"""Compare the original and current Aptem directory projection on synthetic PostgreSQL."""
import argparse
import json
import math
from pathlib import Path
import statistics
import subprocess
import sys
import time
from types import ModuleType

from performance_postgres import PRIVATE, ROOT, install_guards, verified_connection


REVISION = '6419b43b44afd1876f9b1857887f05f6d67f71e6'
TABLE = 'enrolment."Created_users"'
REFERENCE = 'enrollment_reference.aptem_status'
EDGES = [None, '', '  ', '0', '0000', '00000000000000000001', '0000000000000000001',
         '  001  ', '-1', '+1', '٠١', '1.0', '1e0', '\t1', '1\n', '1 0',
         '9223372036854775807', '9223372036854775808', '9999999999999999999', '9' * 1000]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--samples', type=int, default=10)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error('--samples must be positive')
    config = install_guards()
    sys.path.insert(0, str(ROOT / 'backend'))
    import django
    django.setup()
    from django.db import connections
    from learner_api import directory
    from unittest.mock import patch
    from psycopg.errors import QueryCanceled

    source = subprocess.check_output(
        ['git', 'show', f'{REVISION}:backend/learner_api/aptem_status.py'], cwd=ROOT)
    original = ModuleType('original_aptem_status')
    exec(compile(source, str(Path('backend/learner_api/aptem_status.py')), 'exec'), original.__dict__)
    original_overlay = patch.object(directory, 'with_aptem_status', original.with_aptem_status)

    # Compile actual Django PostgreSQL SQL without opening a Django connection.
    from django.conf import settings
    settings.DATABASES['default'].update(ENGINE='django.db.backends.postgresql')
    current_query = directory.learner_directory_queryset()
    with original_overlay:
        original_query = directory.learner_directory_queryset()
    def compile_query(query):
        return query.query.get_compiler(connection=connections['default']).as_sql()
    old, new = compile_query(original_query), compile_query(current_query)

    results = {'baseline_commit': REVISION, 'scales': {}}
    with verified_connection(config) as db:
        # Seed the verified sandbox's empty fixture tables inside a transaction
        # which is always rolled back.
        try:
            with db.cursor() as cur:
                if any(cur.execute(f'SELECT EXISTS(SELECT 1 FROM {table})').fetchone()[0]
                       for table in (TABLE, REFERENCE)):
                    raise RuntimeError('Benchmark requires empty synthetic fixture tables.')
                cur.execute("SET LOCAL statement_timeout = '8s'")
                for count in (1_000, 10_000, 50_000):
                    cur.execute(f'DELETE FROM {TABLE}')
                    cur.execute(f'DELETE FROM {REFERENCE}')
                    cur.execute(f'''INSERT INTO {TABLE}
                        (id, uuid, "Username", "Learner_type", "Programme_status", "Free_courses", aptem_id)
                        SELECT i, gen_random_uuid(), 'Synthetic Learner', 'apprenticeship',
                            'Onboarding', '[]'::jsonb, i::text FROM generate_series(1, %s) i''', [count])
                    cur.execute(f'''INSERT INTO {REFERENCE} ("ID", "Program-Status")
                        SELECT i, CASE WHEN mod(i, 10) = 0 THEN 'Withdrawn' ELSE 'Active' END
                        FROM generate_series(1, %s) i''', [count])
                    cur.execute(f'''INSERT INTO {REFERENCE} ("ID", "Program-Status")
                        VALUES (0, 'Withdrawn'), (9223372036854775807, 'Withdrawn')''')
                    for index, edge in enumerate(EDGES, 1):
                        cur.execute(f'UPDATE {TABLE} SET aptem_id=%s WHERE id=%s', [edge, index])
                    for table in (TABLE, REFERENCE):
                        cur.execute(f'ANALYZE {table}')
                    with original_overlay:
                        old_edges = compile_query(directory.learner_directory_queryset().filter(id__lte=len(EDGES)))
                    new_edges = compile_query(directory.learner_directory_queryset().filter(id__lte=len(EDGES)))
                    assert cur.execute(*old_edges).fetchall() == cur.execute(*new_edges).fetchall()
                    before = None
                    entry = {'edge_cases_equivalent': len(EDGES)}
                    results['scales'][count] = entry
                    for name, query in [('before', old), ('after', new)]:
                        sql, params = query
                        cur.execute('EXPLAIN (FORMAT JSON) ' + sql, params)
                        plan = cur.fetchone()[0]
                        if isinstance(plan, str):
                            plan = json.loads(plan)
                        try:
                            with db.transaction():
                                timings = []
                                rows = None
                                for _ in range(args.samples):
                                    start = time.perf_counter()
                                    rows = cur.execute(sql, params).fetchall()
                                    timings.append(1000 * (time.perf_counter() - start))
                                cur.execute('EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ' + sql, params)
                                actual_plan = cur.fetchone()[0]
                                if isinstance(actual_plan, str):
                                    actual_plan = json.loads(actual_plan)
                        except QueryCanceled:
                            entry[name] = {'timeout_ms': 8000, 'estimated_plan': plan}
                            continue
                        assert rows is not None and len(rows) == count
                        if name == 'before':
                            before = rows
                        elif before is not None:
                            assert rows == before
                            entry['all_rows_equivalent'] = True
                        entry[name] = {'samples': args.samples, 'first_ms': round(timings[0], 3),
                                       'p50_ms': round(statistics.median(timings), 3),
                                       'p95_ms': round(sorted(timings)[math.ceil(.95 * len(timings)) - 1], 3),
                                       'actual_plan': actual_plan}
                    assert 'p50_ms' in entry['after'], 'Optimized projection exceeded the budget'
                    print(count, {k: {key: value for key, value in v.items() if not key.endswith('plan')}
                                  if isinstance(v, dict) else v for k, v in entry.items()}, flush=True)
        finally:
            db.rollback()
    (PRIVATE / 'aptem-directory-comparison.json').write_text(json.dumps(results, indent=2))


if __name__ == '__main__':
    main()
