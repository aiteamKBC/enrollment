"""Historical ILR persistence tests on a separate, identity-checked local PG18."""
import os

from enrollment_service import settings_test as base
from enrollment_service.settings_test import *  # noqa: F401,F403


if os.environ.get('ILR_LEGACY_POSTGRES_APPROVED') != '1':
    raise RuntimeError('Explicit legacy ILR disposable test approval is required')
password = os.environ.get('ILR_LEGACY_POSTGRES_PASSWORD', '')
marker = os.environ.get('ILR_LEGACY_POSTGRES_MARKER', '')
if not password or not marker:
    raise RuntimeError('Legacy ILR test password and identity marker are required')

INSTALLED_APPS = list(base.INSTALLED_APPS)
ROOT_URLCONF = 'ilr_reporting.isolation_urls'
MIDDLEWARE = ['ilr_reporting.isolation_middleware.SyntheticStaffMiddleware']
DATABASE_ROUTERS = []
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': 'ilr_phase2b_disposable',
        'USER': 'ilr_phase2b',
        'PASSWORD': password,
        'HOST': '127.0.0.1',
        'PORT': '55552',
        'OPTIONS': {'connect_timeout': 3, 'options': '-c search_path=public'},
    },
}
ILR_TEMPLATE_PERSISTENCE_ENABLED = True
ILR_LEARNER_PERSISTENCE_ENABLED = True

from django.db.backends.signals import connection_created  # noqa: E402


def _assert_legacy_test_identity(sender, connection, **kwargs):
    if connection.alias != 'default' or connection.vendor != 'postgresql':
        raise RuntimeError('Unexpected database alias in legacy ILR tests')
    with connection.connection.cursor() as cursor:
        cursor.execute('SELECT current_database(), current_user, '
                       "current_setting('server_version_num')")
        database_name, user_name, version_num = cursor.fetchone()
        cursor.execute('SELECT marker FROM public.ilr_rehearsal_identity WHERE id = 1')
        row = cursor.fetchone()
    if (database_name, user_name, int(version_num) // 10000, row[0] if row else None) != (
            'ilr_phase2b_disposable', 'ilr_phase2b', 18, marker):
        connection.close()
        raise RuntimeError('Legacy ILR disposable identity mismatch')


connection_created.connect(_assert_legacy_test_identity, dispatch_uid='ilr_legacy_test_identity')
