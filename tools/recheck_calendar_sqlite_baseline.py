"""Reproduce the thirteen failures with original HEAD settings and fixtures.

No production settings, dotenv, credentials or network access are used.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import types
import importlib.abc
import importlib.util

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
original = subprocess.check_output(['git', 'show', 'HEAD:backend/enrollment_service/settings_test.py'], cwd=ROOT).decode()
module = types.ModuleType('calendar_original_sqlite_settings')
module.__file__ = str(ROOT / 'backend/enrollment_service/settings_test.py')
exec(compile(original, module.__file__, 'exec'), module.__dict__)
assert 'personal_calendar' not in module.INSTALLED_APPS
assert all(value['ENGINE'].endswith('sqlite3') for value in module.DATABASES.values())
sys.modules[module.__name__] = module


class OriginalRoutes(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Load original URL modules too, excluding added feature imports entirely."""
    names = {'enrolment_api.urls', 'programme_suitability.urls', 'enrollment_service.urls'}

    def find_spec(self, fullname, path, target=None):
        return importlib.util.spec_from_loader(fullname, self) if fullname in self.names else None

    def create_module(self, spec):
        return None

    def exec_module(self, loaded):
        relative = 'backend/' + loaded.__name__.replace('.', '/') + '.py'
        loaded.__file__ = str(ROOT / relative)
        content = subprocess.check_output(['git', 'show', 'HEAD:' + relative], cwd=ROOT).decode()
        exec(compile(content, loaded.__file__, 'exec'), loaded.__dict__)


sys.meta_path.insert(0, OriginalRoutes())
os.environ['DJANGO_SETTINGS_MODULE'] = module.__name__
os.environ['CURRICULUM_WARM'] = '0'
os.environ['ENGLAND_HOLIDAY_AUTO_SYNC'] = '0'
import django
django.setup()
from programme_suitability.test_runner import SuitabilityRunner


class Baseline(SuitabilityRunner):
    def suite_result(self, suite, result, **kwargs):
        output = {'originalHeadSettings': True, 'sqliteOnly': True, 'testsRun': result.testsRun,
                  'failures': [{'test': test.id(), 'sqliteLock': 'database is locked' in trace} for test, trace in result.failures],
                  'errors': [{'test': test.id(), 'missingCvColumn': 'no such column: enrolment.Wizard_Cv_Job.id' in trace} for test, trace in result.errors]}
        (ROOT / 'private/personal-calendar-baseline-recheck.json').write_text(json.dumps(output, indent=2))
        return super().suite_result(suite, result, **kwargs)


Baseline(verbosity=1).run_tests([
    'programme_suitability.test_rpl_http_integration',
    'programme_suitability.test_allocation_service.CatalogueAllocationTests.test_concurrent_final_seat_submissions_do_not_overbook',
])
