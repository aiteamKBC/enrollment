"""Synthetic document API baseline and independent-connection PostgreSQL checks.

Provision tools/performance_postgres.py first. No application dotenv or services.
Outputs measurements, never credentials. --baseline permits the known signing race.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import math
from pathlib import Path
import statistics
import subprocess
import sys
import socket
import threading
import time
import tracemalloc
from types import ModuleType, SimpleNamespace
from unittest.mock import patch
import uuid

from performance_postgres import install_guards, verified_connection, PRIVATE, ROOT

BASELINE_REVISION = '6419b43b44afd1876f9b1857887f05f6d67f71e6'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', action='store_true')
    parser.add_argument('--output', default='measurements.json')
    parser.add_argument('--directory-load', action='store_true', help='Run bounded synthetic directory load stages.')
    parser.add_argument('--directory-http', action='store_true', help='Measure authenticated directory requests over loopback HTTP.')
    parser.add_argument('--users-migration', action='store_true', help='Compare the new Users page contract with the full directory read.')
    parser.add_argument('--users-pool-profile', action='store_true',
                        help='Measure pool checkout during an eight-client Users directory burst.')
    parser.add_argument('--http-soak-seconds', type=int, default=0, help='Run a sustained four-client HTTP directory stage.')
    args = parser.parse_args()
    if Path(args.output).name != args.output:
        parser.error('--output must be a filename inside the ignored sandbox directory')
    if args.users_migration and (not args.directory_http or args.http_soak_seconds or args.directory_load or args.baseline):
        parser.error('--users-migration requires --directory-http and uses its own bounded workload')
    if args.users_pool_profile and (not args.directory_http or args.baseline or args.http_soak_seconds or args.users_migration or args.directory_load):
        parser.error('--users-pool-profile requires --directory-http and runs its own stages')
    if not (0 <= args.http_soak_seconds <= 900) or (args.http_soak_seconds and not args.directory_http):
        parser.error('--http-soak-seconds must be 0–900 and a positive duration requires --directory-http')
    raw_connect = socket.socket.connect
    config = install_guards()
    import psycopg
    blocked = []
    for name, attempt in [
        ('external_socket', lambda: socket.create_connection(('example.invalid', 443))),
        ('other_database', lambda: psycopg.connect(**{**config['connection'], 'dbname': 'postgres'})),
        ('other_host', lambda: psycopg.connect(**{**config['connection'], 'host': '192.0.2.1'})),
        ('async_database', lambda: psycopg.AsyncConnection.connect(**config['connection'])),
    ]:
        try:
            attempt()
        except AssertionError:
            blocked.append(name)
        else:
            raise AssertionError(f'Isolation guard did not block {name}')
    sys.path.insert(0, str(ROOT / 'backend'))
    from django.conf import settings
    parameters = config['connection']
    database = {'ENGINE': 'django.db.backends.postgresql', 'NAME': parameters['dbname'],
                'USER': parameters['user'], 'PASSWORD': parameters['password'],
                'HOST': parameters['host'], 'PORT': parameters['port'],
                'CONN_MAX_AGE': 0, 'OPTIONS': {'options': '-c statement_timeout=10000 -c lock_timeout=5000'}}
    if args.users_pool_profile:
        database['OPTIONS']['pool'] = {'min_size': 1, 'max_size': 2, 'timeout': 3}
    settings.DATABASES = {alias: dict(database) for alias in ('default', 'enrolment')}
    settings.DATABASE_ROUTERS = ['learner_api.routers.EnrolmentRouter']
    import django
    django.setup()
    from django.db import connections
    from django.core.cache import cache
    from django.test import RequestFactory
    from enrolment_api import documents, document_tables
    from learner_api.models import EnrolmentUser, StaffUser
    from learner_api.views import enrolment_users
    from login.models import LoginAccount, LoginSession
    if args.baseline:
        # Reproduce the preserved document implementation without checking out
        # files over the user's working tree. Refuse a mixed runtime baseline.
        changed = subprocess.check_output(['git', 'diff', '--name-only', BASELINE_REVISION, '--', 'backend'], cwd=ROOT, text=True).splitlines()
        allowed = lambda path: path == 'backend/enrolment_api/documents.py' or Path(path).name.startswith('test')
        if any(not allowed(path) for path in changed):
            raise RuntimeError('Other backend runtime files changed; use an isolated checkout for the baseline.')
        source = subprocess.check_output(['git', 'show', f'{BASELINE_REVISION}:backend/enrolment_api/documents.py'], cwd=ROOT)
        baseline = ModuleType('enrolment_api.documents_baseline')
        baseline.__package__ = 'enrolment_api'
        exec(compile(source, f'{BASELINE_REVISION}:documents.py', 'exec'), baseline.__dict__)
        documents = baseline

    # Verify both independent Django aliases before any DDL or synthetic INSERT.
    for alias in connections:
        with connections[alias].cursor() as cursor:
            cursor.execute('SELECT marker FROM public.performance_sandbox_identity')
            assert cursor.fetchall() == [(config['marker'],)]
    document_tables.ensure_enrolment_documents_table()
    with connections['enrolment'].cursor() as cursor:
        cursor.execute('CREATE SCHEMA IF NOT EXISTS login')
        cursor.execute((ROOT / 'database' / 'reference-schema.sql').read_text())
    for model in (EnrolmentUser, LoginAccount, StaffUser, LoginSession):
        with connections['enrolment'].cursor() as cursor:
            cursor.execute('SELECT to_regclass(%s)', [connections['enrolment'].ops.quote_name(model._meta.db_table)])
            exists = cursor.fetchone()[0]
        if exists is None:
            with connections['enrolment'].schema_editor() as editor:
                editor.create_model(model)
    ids = [str(uuid.uuid4()) for _ in range(1000)]
    learner_ids = [-90001, *range(9000001, 9001000)]
    with verified_connection(config) as connection:
        with connection.cursor() as cursor:
            cursor.executemany('''INSERT INTO enrolment."Created_users"
                (id, uuid, "Username", "Email", "Learner_type", "Programme_status", "Free_courses", aptem_id)
                VALUES (%s, %s, 'Synthetic Learner', 'synthetic@example.invalid', 'apprenticeship', 'Onboarding', '[]'::jsonb, %s)''',
                [(id, uid, str(id) if id > 0 else '') for id, uid in zip(learner_ids, ids)])
            cursor.executemany('INSERT INTO enrollment_reference.aptem_status ("ID", "Program-Status") VALUES (%s, %s)',
                               [(id, 'Withdrawn' if id % 10 == 0 else 'Active') for id in learner_ids if id > 0])
            cursor.executemany('''INSERT INTO enrolment."Enrolment_Documents"
                (id, "Learner_kind", "Learner_id", "Doc_type", "Doc_name", "Container", "Blob_name", "Doc_path")
                VALUES (%s, 'apprenticeship', -90001, 'apprenticeship-agreement', 'Synthetic.pdf', 'synthetic', %s, '/synthetic')''',
                [(id, id) for id in ids])
            for table in ('enrolment."Created_users"', 'enrolment."Enrolment_Documents"', 'enrollment_reference.aptem_status'):
                cursor.execute(f'ANALYZE {table}')
    actor = SimpleNamespace(is_authenticated=True, is_staff=True, is_superuser=True)

    def request(method='GET', party='learner', signature='data:image/png;base64,SYNTHETIC'):
        factory = RequestFactory()
        result = factory.get('/') if method == 'GET' else factory.post('/', json.dumps(
            {'party': party, 'signature': signature, 'name': 'Synthetic signer'}), content_type='application/json')
        result.user = actor
        return result

    def listing():
        return documents.documents(request(), kind='apprenticeship', learner_id=-90001)

    def directory():
        authenticated = request()
        authenticated.login_account = SimpleNamespace(is_active=True, role='staff', subject_type='staff', subject_id=-90002)
        return enrolment_users(authenticated)

    def directory_page():
        authenticated = RequestFactory().get('/', {'pageSize': '50', 'search': 'Synthetic Learner'})
        authenticated.login_account = SimpleNamespace(is_active=True, role='staff', subject_type='staff', subject_id=-90002)
        return enrolment_users(authenticated)

    def signing(party='learner'):
        return documents.sign_document(request('POST', party), kind='apprenticeship', learner_id=-90001, doc_id=ids[0])

    def measure(call, cold=False, samples=40):
        times, counts, sizes, database_times = [], [], [], []
        tracemalloc.start()
        cpu_start = time.process_time()
        for _ in range(samples):
            if cold:
                cache.clear()
                connections.close_all()
                document_tables._READY = False
            count = 0
            database_ms = 0.0
            def sql(execute, sql, params, many, context):
                nonlocal count, database_ms
                count += 1
                started = time.perf_counter()
                try:
                    return execute(sql, params, many, context)
                finally:
                    database_ms += (time.perf_counter() - started) * 1000
            with ExitStack() as stack:
                for alias in connections:
                    stack.enter_context(connections[alias].execute_wrapper(sql))
                start = time.perf_counter()
                response = call()
                times.append((time.perf_counter() - start) * 1000)
            assert response.status_code == 200, response.content
            counts.append(count)
            sizes.append(len(response.content))
            database_times.append(database_ms)
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        return {'samples': samples, 'p50_ms': round(statistics.median(times), 3),
                'p95_ms': round(sorted(times)[math.ceil(.95 * samples)-1], 3),
                'queries_min_max': [min(counts), max(counts)], 'payload_bytes_min_max': [min(sizes), max(sizes)],
                'database_p50_ms': round(statistics.median(database_times), 3),
                'cpu_seconds': round(time.process_time()-cpu_start, 4), 'python_peak_bytes': peak}

    def authenticated_http():
        from benchmark_http_directory import run_directory_http

        staff = StaffUser.objects.create(username='Synthetic HTTP operator', access='enrolment')
        try:
            account = LoginAccount.objects.create(role='staff', subject_type='staff', subject_id=staff.pk,
                                                  email='performance-http@example.invalid')
            try:
                return run_directory_http(raw_connect, account, args.http_soak_seconds,
                                          users_migration=args.users_migration, pool_profile=args.users_pool_profile)
            finally:
                account.delete()
        finally:
            staff.delete()

    results = {'postgres': '18', 'rows': 1000, 'scope': 'RequestFactory document views; synthetic Django admin; audit sink mocked',
               'document_implementation': BASELINE_REVISION if args.baseline else 'working_tree',
               'fixture': '1000 learners, 999 synthetic Aptem statuses, 1000 documents; ANALYZE after seeding',
               'isolation_checks_blocked': blocked,
               'cold_definition': 'Django cache cleared, DB connection closed, document schema-ready flag reset; NOT PostgreSQL/OS buffer cold'}
    try:
        if args.users_pool_profile or args.users_migration:
            results['scope'] = 'Authenticated synthetic Users directory over loopback HTTP.'
            results['directory_http'] = authenticated_http()
            (PRIVATE / args.output).write_text(json.dumps(results, indent=2))
            print(json.dumps(results, indent=2))
            return
        # Best-effort audit is separately tested; no synthetic impersonation of a real session.
        with patch.object(documents, '_record_document'):
            for label, call in [('list_1000', listing), ('sign', signing), ('learner_directory_1000', directory)]:
                results[label] = {'cold': measure(call, True), 'warm': measure(call)}

            from learner_api.directory import learner_directory_queryset
            sql, parameters = learner_directory_queryset().query.sql_with_params()
            with connections['enrolment'].cursor() as cursor:
                cursor.execute('EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ' + sql, parameters)
                plan = cursor.fetchone()[0]
                results['directory_query_plan'] = json.loads(plan) if isinstance(plan, str) else plan

            learner_request = request('POST', party='employer')
            learner_request.login_account = SimpleNamespace(is_active=True, role='learner', subject_type='learner', subject_id=-90001)
            denied = documents.sign_document(learner_request, kind='apprenticeship', learner_id=-90001, doc_id=ids[0])
            results['learner_employer_sign_status'] = denied.status_code
            if not args.baseline:
                assert denied.status_code == 403

            first_updated = threading.Event()
            second_attempted = threading.Event()
            release_first = threading.Event()
            pids = {}
            def concurrent_sign(party):
                connection = connections['enrolment']
                try:
                    with connection.cursor() as cursor:
                        cursor.execute('SELECT pg_backend_pid()')
                        pids[party] = cursor.fetchone()[0]
                    def interleave(execute, sql, params, many, context):
                        first_update = 'update enrolment."enrolment_documents"' in sql.lower() and '_signature" = ' in sql
                        if first_update and party == 'employer':
                            second_attempted.set()
                        result = execute(sql, params, many, context)
                        if first_update and party == 'learner':
                            first_updated.set()
                            assert release_first.wait(8), 'coordinator did not release first writer'
                        return result
                    with connection.execute_wrapper(interleave):
                        return signing(party).status_code
                finally:
                    connection.close()
            with verified_connection(config) as connection:
                connection.execute('UPDATE enrolment."Enrolment_Documents" SET "Learner_signature"=NULL, "Employer_signature"=NULL, "Signed"=false WHERE id=%s', [ids[0]])
            with ThreadPoolExecutor(max_workers=2) as pool:
                learner = pool.submit(concurrent_sign, 'learner')
                observed_lock_wait = False
                try:
                    assert first_updated.wait(3)
                    employer = pool.submit(concurrent_sign, 'employer')
                    assert second_attempted.wait(3)
                    if args.baseline:
                        assert employer.result(timeout=3) == 200
                    else:
                        with verified_connection(config) as observer:
                            observer.autocommit = True
                            deadline = time.monotonic() + 3
                            while time.monotonic() < deadline:
                                waiting = observer.execute('SELECT wait_event_type FROM pg_stat_activity WHERE pid=%s', [pids['employer']]).fetchone()
                                if waiting and waiting[0] == 'Lock':
                                    observed_lock_wait = True
                                    break
                                time.sleep(.01)
                        assert observed_lock_wait, 'second writer did not wait on the row lock'
                finally:
                    release_first.set()
                statuses = [learner.result(timeout=10), employer.result(timeout=10)]
            with verified_connection(config) as connection:
                row = connection.execute('SELECT "Signed", "Learner_signature" IS NOT NULL, "Employer_signature" IS NOT NULL FROM enrolment."Enrolment_Documents" WHERE id=%s', [ids[0]]).fetchone()
            assert len(set(pids.values())) == 2 and statuses == [200, 200]
            with verified_connection(config) as connection:
                assert connection.execute('SELECT count(*) FROM pg_stat_activity WHERE pid = ANY(%s)', [list(pids.values())]).fetchone() == (0,)
            results['concurrent_sign'] = {'independent_connections': len(set(pids.values())), 'statuses': statuses,
                                         'observed_postgres_lock_wait': observed_lock_wait,
                                         'worker_connections_closed': True,
                                         'summary_and_signatures': row, 'consistent': row == (True, True, True)}
            if not args.baseline:
                assert row == (True, True, True), 'Concurrent signatures left an inconsistent completion flag'
                # A summary failure must roll back the signature statement too.
                from django.db import DatabaseError
                def fail_summary(execute, sql, params, many, context):
                    if 'set "Signed" = ' in sql:
                        raise DatabaseError('Synthetic summary failure')
                    return execute(sql, params, many, context)
                with connections['enrolment'].execute_wrapper(fail_summary):
                    failed = documents.sign_document(request('POST', signature=''), kind='apprenticeship', learner_id=-90001, doc_id=ids[0])
                assert failed.status_code == 502
                with verified_connection(config) as connection:
                    unchanged = connection.execute('SELECT "Signed", "Learner_signature" IS NOT NULL AND "Learner_signature" <> \'\' FROM enrolment."Enrolment_Documents" WHERE id=%s', [ids[0]]).fetchone()
                assert unchanged == (True, True)
                cleared = documents.sign_document(request('POST', signature=''), kind='apprenticeship', learner_id=-90001, doc_id=ids[0])
                assert cleared.status_code == 200 and not json.loads(cleared.content)['signed']
                results['rollback_and_withdrawal'] = {'summary_failure_status': 502, 'rollback_preserved_signature': True, 'withdrawal_recomputed_summary': True}
            barrier = threading.Barrier(4)
            # tracemalloc is process-global: sequential measurement owns it; concurrent
            # run records wall latency and query counts only, without the memory sampler.
            def parallel_read(_):
                try:
                    barrier.wait(timeout=5)
                    start = time.perf_counter()
                    sizes = [len(listing().content) for _ in range(10)]
                    return {'requests': 10, 'total_ms': round((time.perf_counter()-start)*1000, 3), 'payload_bytes': sizes[0]}
                finally:
                    connections.close_all()
            with ThreadPoolExecutor(max_workers=4) as pool:
                results['concurrent_lists'] = list(pool.map(parallel_read, range(4)))
            if args.directory_load:
                results['directory_load'] = {}
                for label, workers, seconds in [('steady', 2, 6), ('spike', 8, 4), ('soak_smoke', 4, 25), ('recovery', 1, 6)]:
                    deadline = time.monotonic() + seconds
                    cpu_start = time.process_time()

                    def hit_directory(_):
                        samples, failures = [], 0
                        try:
                            while time.monotonic() < deadline:
                                started = time.perf_counter()
                                response = directory_page()
                                samples.append((time.perf_counter() - started) * 1000)
                                failures += response.status_code != 200
                        finally:
                            connections.close_all()
                        return samples, failures

                    start = time.monotonic()
                    with ThreadPoolExecutor(max_workers=workers) as pool:
                        samples_and_failures = list(pool.map(hit_directory, range(workers)))
                    elapsed = time.monotonic() - start
                    durations = sorted(value for samples, _ in samples_and_failures for value in samples)
                    failures = sum(count for _, count in samples_and_failures)
                    metrics = {'workers': workers, 'requests': len(durations), 'failures': failures,
                               'requests_per_second': round(len(durations) / elapsed, 2),
                               'cpu_seconds': round(time.process_time() - cpu_start, 3),
                               'p50_ms': round(statistics.median(durations), 3),
                               'p95_ms': round(durations[math.ceil(.95 * len(durations)) - 1], 3)}
                    if len(durations) >= 1000:
                        metrics['p99_ms'] = round(durations[math.ceil(.99 * len(durations)) - 1], 3)
                    assert not failures
                    results['directory_load'][label] = metrics
            if args.directory_http:
                results['directory_http'] = authenticated_http()
        (PRIVATE / args.output).write_text(json.dumps(results, indent=2))
        print(json.dumps({key: value for key, value in results.items() if key != 'directory_query_plan'}, indent=2))
    finally:
        connections.close_all()
        if args.users_pool_profile:
            for database in connections.all():
                database.close_pool()
        with verified_connection(config) as connection:
            connection.execute('DELETE FROM enrolment."Enrolment_Documents" WHERE id = ANY(%s::uuid[])', [ids])
            connection.execute('DELETE FROM enrolment."Created_users" WHERE uuid = ANY(%s::uuid[])', [ids])
            connection.execute('DELETE FROM enrollment_reference.aptem_status WHERE "ID" = ANY(%s)', [learner_ids])


if __name__ == '__main__':
    main()
