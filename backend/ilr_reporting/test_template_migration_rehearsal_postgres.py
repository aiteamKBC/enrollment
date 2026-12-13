"""Isolated empty rollback/forward rehearsal; never run on an existing database."""
import os
import unittest

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


@unittest.skipUnless(os.environ.get('ILR_DISPOSABLE_POSTGRES_APPROVED') == '1', 'Disposable PostgreSQL approval required')
class PostgreSqlTemplateMigrationRehearsal(TransactionTestCase):
    def test_0031_baseline_empty_reverse_and_forward(self):
        configured = connection.settings_dict
        if (configured['ENGINE'], configured['HOST'], str(configured['PORT']), configured['NAME']) != (
            'django.db.backends.postgresql', '127.0.0.1', '55550', 'ilr_phase2b_disposable',
        ):
            raise RuntimeError('Refusing migration rehearsal outside the approved disposable target')
        previous = ('programme_suitability', '0031_programme_standard_custom_fields')
        current = ('programme_suitability', '0032_programme_ilr_templates')
        executor = MigrationExecutor(connection)
        applied = executor.loader.applied_migrations
        self.assertIn(previous, applied)
        self.assertIn(current, applied)
        with connection.cursor() as cursor:
            cursor.execute("SELECT to_regclass('public.programme_suitability_catalogprogramme')")
            self.assertIsNotNone(cursor.fetchone()[0])
        executor.migrate([previous])
        with connection.cursor() as cursor:
            cursor.execute("SELECT to_regclass('public.ilr_programme_template_version')")
            self.assertIsNone(cursor.fetchone()[0])
            cursor.execute("SELECT to_regclass('public.programme_suitability_catalogprogramme')")
            self.assertIsNotNone(cursor.fetchone()[0])
        MigrationExecutor(connection).migrate([current])
        with connection.cursor() as cursor:
            cursor.execute("SELECT to_regclass('public.ilr_programme_template_version')")
            self.assertIsNotNone(cursor.fetchone()[0])
