"""Reproduce legacy SQLite harness failures or run with complete test wiring.

Only in-memory test databases; no dotenv, network, migrations on live targets,
or replacement of workspace files. --baseline loads original HEAD modules.
"""
import importlib.abc
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import types

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
os.environ['CURRICULUM_WARM'] = '0'
os.environ['ENGLAND_HOLIDAY_AUTO_SYNC'] = '0'
baseline = '--baseline' in sys.argv

if baseline:
    class Original(importlib.abc.MetaPathFinder, importlib.abc.Loader):
        names = {'enrollment_service.settings_test', 'enrolment_api.urls', 'programme_suitability.urls',
                 'enrollment_service.urls', 'enrolment_api.extended_ilr', 'programme_suitability.modules_configuration',
                 'enrolment_api.skills_radar.catalogue', 'enrolment_api.skills_radar.service',
                 'enrolment_api.skills_radar.module_impact', 'programme_suitability.modules_views',
                 'programme_suitability.your_modules'}

        def find_spec(self, fullname, path, target=None):
            return importlib.util.spec_from_loader(fullname, self) if fullname in self.names else None

        def create_module(self, spec):
            return None

        def exec_module(self, module):
            relative = 'backend/' + module.__name__.replace('.', '/') + '.py'
            module.__file__ = str(ROOT / relative)
            source = subprocess.check_output(['git', 'show', 'HEAD:' + relative], cwd=ROOT).decode()
            exec(compile(source, module.__file__, 'exec'), module.__dict__)

    sys.meta_path.insert(0, Original())

os.environ['DJANGO_SETTINGS_MODULE'] = 'enrolment_api.skills_radar.test_settings'
import django
django.setup()
from django.conf import settings
from enrolment_api.skills_radar.test_runner import RadarRunner
assert all(db['ENGINE'].endswith('sqlite3') for db in settings.DATABASES.values())

if baseline:
    labels = [
        'enrolment_api.skills_radar.test_screening.ScreeningSettingTests.test_http_permissions_and_conflict',
        'enrolment_api.skills_radar.test_screening.ScreeningSettingTests.test_platform_admin_can_save_and_reload_setting',
        'enrolment_api.skills_radar.test_catalogue.VersionAndApiTests.test_legacy_per_step_answers_are_recovered_when_a_partial_json_draft_has_other_sections_only',
    ]
else:
    # Existing screening tests resolve absolute application URLs; the legacy
    # radar settings configure only the programme-suitability subtree.
    settings.ROOT_URLCONF = 'enrollment_service.urls'
    from enrolment_api.skills_radar.test_catalogue import VersionAndApiTests
    VersionAndApiTests.databases = {'default', 'enrolment'}
    labels = ['enrolment_api.skills_radar.test_catalogue', 'enrolment_api.skills_radar.test_screening',
              'enrolment_api.skills_radar.test_module_impact']

raise SystemExit(RadarRunner(verbosity=1).run_tests(labels))
