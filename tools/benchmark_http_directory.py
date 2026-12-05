"""Loopback HTTP transport for the isolated PostgreSQL benchmark."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import math
import socket
from socketserver import ThreadingMixIn
from threading import Thread
import time
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server


class LocalServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *args):
        pass


def run_directory_http(raw_connect, staff, soak_seconds=0, *, users_migration=False, pool_profile=False):
    from django.conf import settings
    from django.core.handlers.wsgi import WSGIHandler
    from django.db import connections
    from django.test import override_settings
    from login.sessions import COOKIE_NAME, issue_session

    session_token, session, _ = issue_session(staff)
    if pool_profile:
        connections.close_all()
    try:
        middleware = ['django.middleware.gzip.GZipMiddleware', 'config.performance.PerformanceTimingMiddleware',
                      *settings.MIDDLEWARE]
        with override_settings(MIDDLEWARE=middleware, PERFORMANCE_DIAGNOSTICS=True):
            with make_server('127.0.0.1', 0, WSGIHandler(), server_class=LocalServer, handler_class=QuietHandler) as server:
                address = server.server_address

                class LocalConnection(HTTPConnection):
                    def connect(self):
                        # The global guard still rejects all other app sockets.
                        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                        self.sock.settimeout(self.timeout)
                        raw_connect(self.sock, address)

                def request(query='', *, authenticated=True, compression=True):
                    connection = LocalConnection(*address, timeout=10)
                    started = time.perf_counter()
                    try:
                        headers = {'Accept-Encoding': 'gzip'} if compression else {}
                        if authenticated:
                            headers['Cookie'] = f'{COOKIE_NAME}={session_token}'
                        connection.request('GET', f'/learner_api/enrolment-users/{query}', headers=headers)
                        response = connection.getresponse()
                        payload = response.read()
                        if response.status == 200:
                            assert 'private' in response.getheader('Cache-Control', '')
                            assert 'no-store' in response.getheader('Cache-Control', '')
                        return {'status': response.status, 'bytes': len(payload), 'encoding': response.getheader('Content-Encoding'),
                                'queries': int(response.getheader('X-DB-Query-Count', '0')),
                                'ms': (time.perf_counter() - started) * 1000}
                    finally:
                        connection.close()

                def summarize(rows, workers, started, cpu):
                    requests = len(rows)
                    elapsed = time.monotonic() - started
                    durations = sorted(r['ms'] for r in rows)
                    errors = sum(r['status'] != 200 for r in rows)
                    assert not errors, 'Authenticated HTTP directory requests failed.'
                    result = {'requests': requests, 'workers': workers, 'error_count': errors, 'seconds': round(elapsed, 3),
                              'requests_per_second': round(requests / elapsed, 2), 'cpu_seconds': round(time.process_time() - cpu, 3),
                              'p50_ms': round(durations[math.ceil(.50 * requests) - 1], 2),
                              'p95_ms': round(durations[math.ceil(.95 * requests) - 1], 2),
                              'query_count_min_max': [min(r['queries'] for r in rows), max(r['queries'] for r in rows)],
                              'gzip_bytes_min_max': [min(r['bytes'] for r in rows), max(r['bytes'] for r in rows)]}
                    if requests >= 1000:
                        result['p99_ms'] = round(durations[math.ceil(.99 * requests) - 1], 2)
                    return result

                def sample(query, workers, requests):
                    started = time.monotonic()
                    cpu = time.process_time()
                    with ThreadPoolExecutor(max_workers=workers) as pool:
                        rows = list(pool.map(lambda _: request(query), range(requests)))
                    return summarize(rows, workers, started, cpu)

                def soak(query, workers, seconds):
                    started, cpu = time.monotonic(), time.process_time()
                    deadline = started + seconds

                    def send_until_deadline(_):
                        samples = []
                        while time.monotonic() < deadline:
                            samples.append(request(query))
                        return samples

                    with ThreadPoolExecutor(max_workers=workers) as pool:
                        samples = [sample for worker in pool.map(send_until_deadline, range(workers)) for sample in worker]
                    return summarize(samples, workers, started, cpu)

                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    assert request(authenticated=False)['status'] == 401
                    if pool_profile:
                        page = '?directory=users&pageSize=8'

                        def pool_stats():
                            return {alias: connections[alias].pool.get_stats() for alias in connections}

                        first = request(page)
                        before = pool_stats()
                        spike = sample(page, 8, 120)
                        after_spike = pool_stats()
                        recovery = sample(page, 1, 40)
                        return {'first_page': first, 'before': before, 'spike': spike, 'after_spike': after_spike,
                                'recovery': recovery, 'after_recovery': pool_stats()}
                    if users_migration:
                        page = '?directory=users&pageSize=8'
                        facets = '?directory=facets'
                        search = f'{page}&search=Synthetic'
                        return {'cache_context': 'Uncached HTTP and fresh connection on every request. PostgreSQL pages warm after seeding.',
                                'first_page': request(page), 'first_facets': request(facets),
                                'uncompressed': {name: request(query, compression=False) for name, query in
                                                 (('legacy', ''), ('page', page), ('facets', facets))},
                                'legacy': sample('', 2, 60), 'page': sample(page, 2, 100),
                                'facets': sample(facets, 2, 60), 'search': sample(search, 2, 100),
                                'page_spike': sample(page, 8, 120), 'page_recovery': sample(page, 1, 60)}
                    paged = '?pageSize=50'
                    metrics = {'uncached_definition': 'First authenticated hit with no application cache priming. PostgreSQL already seeded.',
                               'first_full': request(), 'first_paged': request(paged),
                               'full_uncompressed': request(compression=False), 'paged_uncompressed': request(paged, compression=False),
                               'full': sample('', 2, 60), 'paged': sample(paged, 2, 100),
                               'paged_spike': sample(paged, 8, 120), 'paged_recovery': sample(paged, 1, 60)}
                    if soak_seconds:
                        metrics['paged_soak'] = soak(paged, 4, soak_seconds)
                        metrics['paged_after_soak'] = sample(paged, 1, 40)
                finally:
                    server.shutdown()
                    thread.join(timeout=5)
        return metrics
    finally:
        session.delete()
