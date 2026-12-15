"""Opt-in local PostgreSQL migration rehearsal; cannot address a shared database."""
import os

from enrollment_service.settings_test import *  # noqa: F401,F403


if os.environ.get('ILR_DISPOSABLE_POSTGRES_APPROVED') != '1':
    raise RuntimeError('Explicit ILR disposable PostgreSQL approval flag is required')
password = os.environ.get('ILR_DISPOSABLE_POSTGRES_PASSWORD', '')
marker = os.environ.get('ILR_DISPOSABLE_POSTGRES_MARKER', '')
if not password or not marker:
    raise RuntimeError('Disposable PostgreSQL password and identity marker are required')

INSTALLED_APPS = ['django.contrib.auth', 'django.contrib.contenttypes', 'programme_suitability']
ROOT_URLCONF = 'ilr_reporting.isolation_urls'
MIDDLEWARE = ['ilr_reporting.isolation_middleware.SyntheticStaffMiddleware']
CSRF_TRUSTED_ORIGINS = ['http://127.0.0.1:3002']
TEST_RUNNER = 'django.test.runner.DiscoverRunner'
DATABASE_ROUTERS = []
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': 'ilr_phase2b_disposable',
        'USER': 'ilr_phase2b',
        'PASSWORD': password,
        'HOST': '127.0.0.1',
        'PORT': '55550',
        'OPTIONS': {'connect_timeout': 3, 'options': '-c search_path=public'},
    },
}
ILR_TEMPLATE_PERSISTENCE_ENABLED = True

# This fires on every fresh connection, before migrations, tests or requests can
# issue an application query. The marker is created only in the new container.
from django.db.backends.signals import connection_created  # noqa: E402


def _assert_disposable_identity(sender, connection, **kwargs):
    if connection.alias != 'default' or connection.vendor != 'postgresql':
        raise RuntimeError('Unapproved database alias or engine in ILR rehearsal')
    with connection.connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), current_user, current_setting('server_version_num')")
        database_name, user_name, version_num = cursor.fetchone()
        cursor.execute('SELECT marker FROM public.ilr_rehearsal_identity WHERE id = 1')
        row = cursor.fetchone()
    if (database_name != 'ilr_phase2b_disposable' or user_name != 'ilr_phase2b'
            or int(version_num) // 10000 != 18 or row is None or row[0] != marker):
        connection.close()
        raise RuntimeError('Database identity does not match the approved ILR disposable target')


connection_created.connect(_assert_disposable_identity, dispatch_uid='ilr_disposable_identity')
