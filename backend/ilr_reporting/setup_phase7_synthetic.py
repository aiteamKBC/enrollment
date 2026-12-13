"""Build unmanaged source tables only inside the identity-checked disposable PG18 DB.

Invoke as `python -m ilr_reporting.setup_phase7_synthetic` with the isolated
settings and marker environment. Never use with a normal settings module.
"""
import os

import django
django.setup()

from django.conf import settings  # noqa: E402
from django.db import connections  # noqa: E402
from learner_api.models import EnrolmentUser, ApprenticeshipAgreement, IlrDocument, TrainingPlanDocument  # noqa: E402
from enrolment_api.models import ExtendedIlr, WizardIlrLearnerDetails, WizardPersonalDetails, WizardPlr  # noqa: E402


def main():
    allowed = {'ilr_reporting.postgres_phase7_settings',
               'ilr_reporting.postgres_phase8b_settings'}
    if settings.SETTINGS_MODULE not in allowed or os.environ.get('ILR_DISPOSABLE_POSTGRES_APPROVED') != '1':
        raise RuntimeError('Only the approved disposable settings can create synthetic source tables')
    if settings.SETTINGS_MODULE.endswith('postgres_phase8b_settings') and (
            os.environ.get('ILR_PHASE8B_REPORTING') != '0' or
            os.environ.get('ILR_PHASE8B_ALLOCATOR') != '0'):
        raise RuntimeError('Phase 8B source setup requires all ILR gates disabled')
    connection = connections['default']
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), current_setting('server_version_num'), marker "
                       "FROM public.ilr_rehearsal_identity WHERE id = 1")
        database_name, version, marker = cursor.fetchone()
        if (database_name, int(version) // 10000, marker) != (
                'ilr_phase2b_disposable', 18, os.environ['ILR_DISPOSABLE_POSTGRES_MARKER']):
            raise RuntimeError('Refusing unmanaged fixture outside the disposable PG18 database')
        cursor.execute('CREATE SCHEMA IF NOT EXISTS enrolment')
    models = (EnrolmentUser, ExtendedIlr, WizardIlrLearnerDetails, WizardPersonalDetails, WizardPlr,
              ApprenticeshipAgreement, IlrDocument, TrainingPlanDocument)
    with connection.schema_editor() as editor:
        for model in models:
            with connection.cursor() as cursor:
                cursor.execute('SELECT to_regclass(%s)', [f'"{model._meta.db_table}"'])
                exists = cursor.fetchone()[0] is not None
            if not exists:
                editor.create_model(model)
    with connection.cursor() as cursor:
        cursor.execute('SELECT 1 FROM enrolment."Created_users" WHERE id = 900001')
        if cursor.fetchone() is None:
            cursor.execute('INSERT INTO enrolment."Created_users" '
                           '(id, uuid, "Username", "Email", "Learner_type", "Reference_number", "Free_courses") '
                           "VALUES (900001, gen_random_uuid(), %s, %s, %s, %s, '[]'::jsonb)",
                           ['Synthetic legacy collision', 'legacy-synthetic@example.invalid',
                            'apprenticeship', 'KBC777777777'])
    print('Synthetic unmanaged source tables and unregistered legacy collision ready')


if __name__ == '__main__':
    main()
