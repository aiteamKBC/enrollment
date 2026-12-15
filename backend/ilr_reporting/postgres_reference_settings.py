"""Disposable-only reference allocator rehearsal with unmanaged learner model."""
import copy

from .postgres_isolated_settings import *  # noqa: F401,F403
from django.db.backends.signals import connection_created

INSTALLED_APPS = [*INSTALLED_APPS, 'read_models', 'coach_api', 'learner_api', 'login', 'enrolment_api']
DATABASES['enrolment'] = copy.deepcopy(DATABASES['default'])
ILR_REFERENCE_ALLOCATION_ENABLED = True


connection_created.disconnect(dispatch_uid='ilr_disposable_identity')


def _assert_reference_identity(sender, connection, **kwargs):
    if connection.alias not in {'default', 'enrolment'} or connection.vendor != 'postgresql':
        raise RuntimeError('Unapproved database alias or engine in reference rehearsal')
    with connection.connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), current_user, current_setting('server_version_num')")
        database_name, user_name, version_num = cursor.fetchone()
        cursor.execute('SELECT marker FROM public.ilr_rehearsal_identity WHERE id = 1')
        row = cursor.fetchone()
    if (database_name != 'ilr_phase2b_disposable' or user_name != 'ilr_phase2b'
            or int(version_num) // 10000 != 18 or row is None or row[0] != marker):
        connection.close()
        raise RuntimeError('Database identity does not match the approved ILR disposable target')


connection_created.connect(_assert_reference_identity, dispatch_uid='ilr_reference_identity')
