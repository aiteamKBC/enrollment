"""Run database-free cases or existing in-memory fixtures with network access blocked."""
import argparse
import os
from pathlib import Path
import socket
import sys

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--unit-only', action='store_true', help='Report and omit database-dependent tests in broad discovery.')
parser.add_argument('--fixtures', choices=('documents', 'plr', 'radar', 'suitability'), help='Use an existing isolated in-memory fixture runner.')
parser.add_argument('--source-root', type=Path, default=ROOT, help='Use a separate checkout for baseline comparison.')
parser.add_argument('--source', action='store_true', help=argparse.SUPPRESS)
parser.add_argument('labels', nargs='*', default=['enrolment_api'])
args = parser.parse_args()
if args.fixtures and args.unit_only:
    parser.error('--fixtures cannot be combined with --unit-only')
ROOT = args.source_root.resolve()
sys.path.insert(0, str(ROOT / 'backend'))
if args.source:
    sys.path.insert(0, str(ROOT.parent / 'backend'))
for key in list(os.environ):
    if any(part in key.upper() for part in ('DATABASE', 'AZURE', 'MICROSOFT', 'OPENAI', 'BKSB', 'LMS_', 'REDIS', 'CACHE_URL')):
        os.environ.pop(key, None)
os.environ['DJANGO_SETTINGS_MODULE'] = {
    'documents': 'enrolment_api.document_templates.test_settings',
    'plr': 'enrolment_api.plr_test_settings',
    'radar': 'enrolment_api.skills_radar.test_settings',
    'suitability': 'programme_suitability.test_settings',
}.get(args.fixtures, 'enrollment_service.settings_test')
os.environ['ENROLMENT_SKIP_LOCAL_ENV'] = '1'
os.environ['CURRICULUM_WARM'] = '0'
os.environ['ENGLAND_HOLIDAY_AUTO_SYNC'] = '0'
os.environ['API_REQUIRE_AUTH'] = '1'


def refused(*args, **kwargs):
    raise AssertionError('External network calls are forbidden in enrollment regression tests.')


socket.create_connection = refused
socket.socket.connect = refused
socket.socket.connect_ex = refused

import psycopg
psycopg.connect = psycopg.Connection.connect = psycopg.AsyncConnection.connect = refused

import django
django.setup()

from django.test import SimpleTestCase
from django.test.runner import DiscoverRunner
from django.test.utils import get_runner
from django.conf import settings
import unittest

if any(value['ENGINE'] != 'django.db.backends.sqlite3' or value['NAME'] != ':memory:' for value in settings.DATABASES.values()):
    raise SystemExit('The regression runner requires in-memory SQLite only.')

if args.fixtures:
    runner = get_runner(settings)(verbosity=1)
    raise SystemExit(int(bool(runner.run_tests(args.labels))))

runner = DiscoverRunner(verbosity=1)
suite = runner.build_suite(args.labels)


def leaves(suite):
    for case in suite:
        if isinstance(case, unittest.TestSuite):
            yield from leaves(case)
        else:
            yield case


cases = list(leaves(suite))
unsafe = [case for case in cases if not isinstance(case, SimpleTestCase) or getattr(case, 'databases', set())]
if unsafe:
    failed_imports = [str(case) for case in unsafe if isinstance(case, unittest.loader._FailedTest)]
    if failed_imports:
        raise SystemExit('Test discovery failed: ' + ', '.join(failed_imports))
    if not args.unit_only:
        raise SystemExit('Database-dependent suites require the separate verified PostgreSQL runner: '
                         + ', '.join(sorted({type(case).__name__ for case in unsafe})))
    print(f'{len(unsafe)} database-dependent tests were discovered and require separate PostgreSQL fixtures.', flush=True)
    cases = [case for case in cases if case not in unsafe]
runner.setup_test_environment()
runner.run_checks(databases=[])
try:
    result = runner.run_suite(unittest.TestSuite(cases))
finally:
    runner.teardown_test_environment()
raise SystemExit(0 if result.wasSuccessful() else 1)
