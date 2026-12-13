"""Run historical PostgreSQL suites without creating or reversing the UAT DB.

The caller provisions a fresh disposable database and migrates it to the
requested historical leaf. This runner never creates, drops or migrates a DB.
"""
import argparse
import os
import sys
import unittest

import django


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('group', choices=('template', 'learner'))
    group = parser.parse_args().group
    if (os.environ.get('DJANGO_SETTINGS_MODULE') !=
            'ilr_reporting.postgres_legacy_test_settings'):
        raise RuntimeError('Legacy tests require their dedicated disposable settings')
    django.setup()

    from django.db import connection
    from django.test.utils import setup_test_environment, teardown_test_environment

    # Current catalogue models include relationships introduced through 0036.
    # Even the 0032 template tests need those empty related tables for ORM
    # delete collection; the migration-reversal test runs last in that group.
    expected = '0036_learner_ilr_child_integrity'
    with connection.cursor() as cursor:
        cursor.execute("SELECT name FROM django_migrations "
                       "WHERE app='programme_suitability' ORDER BY applied DESC LIMIT 1")
        row = cursor.fetchone()
        if row is None or row[0] != expected:
            raise RuntimeError(f'Expected historical migration leaf {expected}')
        cursor.execute("SELECT count(*) FROM django_migrations "
                       "WHERE app='programme_suitability' AND name LIKE '0037_%'")
        if cursor.fetchone()[0]:
            raise RuntimeError('Legacy tests cannot run after learner-reference guards')

    names = (
        ('ilr_reporting.test_template_persistence_postgres.PostgreSqlTemplatePersistenceTests',
         'ilr_reporting.test_template_migration_rehearsal_postgres.PostgreSqlTemplateMigrationRehearsal')
        if group == 'template' else
        ('ilr_reporting.test_learner_phase3a_postgres.LearnerIlrPostgresTests',
         'ilr_reporting.test_learner_phase3a_postgres.LearnerIlrEmptyMigrationReversal')
    )
    setup_test_environment()
    try:
        suite = unittest.TestLoader().loadTestsFromNames(names)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    finally:
        teardown_test_environment()
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
