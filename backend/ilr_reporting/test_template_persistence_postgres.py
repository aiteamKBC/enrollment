"""Prepared synthetic PostgreSQL acceptance tests; run only on approved target."""
import copy
import importlib
import os
import threading
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.db import DatabaseError, IntegrityError, connection, connections, transaction
from django.test import TransactionTestCase
from django.utils import timezone

from programme_suitability.catalog_models import CatalogProgramme
from programme_suitability.ilr_template_models import IlrProgrammeTemplateVersion, IlrTemplateAim, IlrTemplateEvent

from .template_repository import load_template, load_version, publish_template, save_draft, select_effective_version
from .template_rules import publication_snapshot
from .template_workflow import TemplateConflict, TemplateInvalid
from .test_template_rules import synthetic_template


@unittest.skipUnless(os.environ.get('ILR_LEGACY_POSTGRES_APPROVED') == '1', 'Separate legacy PostgreSQL target required')
class PostgreSqlTemplatePersistenceTests(TransactionTestCase):
    @classmethod
    def setUpClass(cls):
        if os.environ.get('ILR_LEGACY_POSTGRES_APPROVED') != '1':
            raise RuntimeError('These tests require the approved disposable PostgreSQL target')
        configured = connection.settings_dict
        if (configured['ENGINE'], configured['HOST'], str(configured['PORT']), configured['NAME']) != (
            'django.db.backends.postgresql', '127.0.0.1', '55552', 'ilr_phase2b_disposable',
        ):
            raise RuntimeError('Refusing to run ILR persistence tests outside the disposable target')
        super().setUpClass()

    def setUp(self):
        self.programme = CatalogProgramme.objects.create(
            name='Synthetic ILR test programme', code=f'ILR-TEST-{uuid.uuid4().hex[:12]}',
            level=4, total_cost=Decimal('10000.00'), epa_cost=Decimal('2000.00'), status='active',
        )
        self.template = synthetic_template()

    def _publish(self, revision=1, key=None):
        _, reviewed_hash = publication_snapshot(self.template)
        return publish_template(self.programme.pk, '2026-27', expected_revision=revision,
                                reviewed_hash=reviewed_hash, publication_key=key or uuid.uuid4(), actor='test:admin')

    def test_draft_reload_incomplete_and_invalid(self):
        incomplete = {'collection_year': '2026-27', 'component_aims': []}
        saved = save_draft(self.programme.pk, '2026-27', expected_revision=0, template=incomplete, actor='test:editor')
        self.assertEqual(saved['revision'], 1)
        self.assertEqual(load_template(self.programme.pk, '2026-27')['draft']['template'], incomplete)
        with self.assertRaises(TemplateInvalid):
            self._publish()
        invalid = copy.deepcopy(self.template)
        invalid['funding_model'] = '70'
        with self.assertRaises(TemplateInvalid):
            save_draft(self.programme.pk, '2026-27', expected_revision=1, template=invalid, actor='test:editor')

    def test_publication_snapshot_idempotency_and_immutability(self):
        self.template['delivery_monitoring_defaults'] = [{
            'type': 'LDM', 'code': '356', 'scope': 'programme',
            'initiative_evidence': 'Synthetic evidence: own employees',
        }]
        save_draft(self.programme.pk, '2026-27', expected_revision=0, template=self.template, actor='test:editor')
        key = uuid.uuid4()
        result = self._publish(key=key)
        self.assertFalse(result['replayed'])
        self.assertTrue(self._publish(key=key)['replayed'])
        loaded = load_version(self.programme.pk, result['id'])
        snapshot, digest = publication_snapshot(self.template)
        self.assertEqual(loaded['snapshot'], snapshot)
        self.assertEqual(loaded['snapshot_sha256'], digest)
        self.assertEqual(loaded['snapshot']['source_of_funding'], '105')
        self.assertEqual(loaded['snapshot']['programme_aim']['fam_defaults'][0]['type'], 'ACT')
        self.assertEqual(loaded['snapshot']['delivery_monitoring_defaults'][0]['type'], 'LDM')
        self.assertEqual(len(loaded['aims']), 2)
        version = IlrProgrammeTemplateVersion.objects.get(pk=result['id'])
        with self.assertRaises(DatabaseError), transaction.atomic():
            version.snapshot = {'changed': True}
            version.save(update_fields=('snapshot',))
        with self.assertRaises(DatabaseError), transaction.atomic():
            IlrTemplateAim.objects.create(version=version, aim_type='3', parent_aim_id=loaded['aims'][0]['id'],
                                          learn_aim_ref='SYNTH001', display_order=2)
        event = IlrTemplateEvent.objects.get(version=version)
        with self.assertRaises(DatabaseError), transaction.atomic():
            event.delete()
        with self.assertRaises(DatabaseError), transaction.atomic():
            event.actor = 'test:tampered'
            event.save(update_fields=('actor',))

    def test_failed_publication_rolls_back_version_aims_and_event(self):
        save_draft(self.programme.pk, '2026-27', expected_revision=0,
                   template=self.template, actor='test:editor')
        with patch('ilr_reporting.template_repository.IlrTemplateEvent.objects.create',
                   side_effect=RuntimeError('synthetic audit failure')):
            with self.assertRaisesRegex(RuntimeError, 'synthetic audit failure'):
                self._publish()
        self.assertFalse(IlrProgrammeTemplateVersion.objects.filter(catalog_programme=self.programme).exists())
        self.assertFalse(IlrTemplateAim.objects.exists())
        self.assertEqual(IlrTemplateEvent.objects.filter(draft__catalog_programme=self.programme).count(), 1)

    def test_cross_version_parent_and_missing_components_are_rejected(self):
        save_draft(self.programme.pk, '2026-27', expected_revision=0, template=self.template, actor='test:editor')
        published = IlrProgrammeTemplateVersion.objects.get(pk=self._publish()['id'])
        parent = published.aims.get(aim_type='1')
        with self.assertRaises(DatabaseError), transaction.atomic():
            published.pk = uuid.uuid4()
            published.number = 2
            published.source_draft_revision = 2
            published.publication_key = uuid.uuid4()
            published.sealed_at = None
            published.save(force_insert=True)
            IlrTemplateAim.objects.create(version=published, parent_aim=parent, aim_type='3',
                                          learn_aim_ref='SYNTH001', display_order=1)
        with self.assertRaises(DatabaseError), transaction.atomic():
            published.pk = uuid.uuid4()
            published.number = 2
            published.publication_key = uuid.uuid4()
            published.save(force_insert=True)
            IlrProgrammeTemplateVersion.objects.filter(pk=published.pk).update(sealed_at=timezone.now())

    def test_populated_migration_reverse_guard_refuses_history_loss(self):
        from types import SimpleNamespace
        from django.apps import apps
        migration = importlib.import_module('programme_suitability.migrations.0032_programme_ilr_templates')
        save_draft(self.programme.pk, '2026-27', expected_revision=0,
                   template=self.template, actor='test:editor')
        with self.assertRaises(RuntimeError):
            migration.refuse_populated_reverse(apps, SimpleNamespace(connection=connection))

    def test_catalogue_archive_keeps_published_history(self):
        save_draft(self.programme.pk, '2026-27', expected_revision=0,
                   template=self.template, actor='test:editor')
        version_id = self._publish()['id']
        self.programme.status = CatalogProgramme.Status.ARCHIVED
        self.programme.archived_at = timezone.now()
        self.programme.save(update_fields=('status', 'archived_at', 'updated_at'))
        self.assertTrue(IlrProgrammeTemplateVersion.objects.filter(pk=version_id).exists())
        with self.assertRaises(ValueError):
            save_draft(self.programme.pk, '2026-27', expected_revision=1,
                       template=self.template, actor='test:editor')
        # Current ORM delete collection walks later-phase relations that do
        # not exist at this historical migration leaf. The database FK is the
        # durable protection this test needs to establish.
        with self.assertRaises(IntegrityError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute('DELETE FROM programme_suitability_catalogprogramme '
                               'WHERE id = %s', [str(self.programme.pk)])

    def test_revision_conflict_and_duplicate_publication(self):
        save_draft(self.programme.pk, '2026-27', expected_revision=0, template=self.template, actor='test:editor')
        with self.assertRaises(TemplateConflict):
            save_draft(self.programme.pk, '2026-27', expected_revision=0, template=self.template, actor='test:editor')
        self._publish()
        with self.assertRaises(DatabaseError):
            self._publish(key=uuid.uuid4())

    def test_concurrent_draft_saves_have_one_winner(self):
        barrier = threading.Barrier(2)

        def worker(_):
            try:
                barrier.wait(timeout=10)
                return save_draft(self.programme.pk, '2026-27', expected_revision=0,
                                  template=self.template, actor='test:editor')['revision']
            except TemplateConflict:
                return 'conflict'
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(worker, range(2)))
        self.assertEqual(sorted(map(str, results)), ['1', 'conflict'])

    def test_concurrent_publication_retries_and_effective_selection(self):
        save_draft(self.programme.pk, '2026-27', expected_revision=0,
                   template=self.template, actor='test:editor')
        key = uuid.uuid4()
        barrier = threading.Barrier(2)

        def worker(_):
            try:
                barrier.wait(timeout=10)
                return self._publish(key=key)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(worker, range(2)))
        self.assertEqual(results[0]['id'], results[1]['id'])
        self.assertEqual({row['replayed'] for row in results}, {False, True})
        first_id = results[0]['id']
        next_template = copy.deepcopy(self.template)
        next_template['effective_to'] = '2027-07-01'
        save_draft(self.programme.pk, '2026-27', expected_revision=1,
                   template=next_template, actor='test:editor')
        _, reviewed_hash = publication_snapshot(next_template)
        second = publish_template(self.programme.pk, '2026-27', expected_revision=2,
                                  reviewed_hash=reviewed_hash, publication_key=uuid.uuid4(), actor='test:admin')
        self.assertEqual(select_effective_version(self.programme.pk, '2026-27', date(2026, 9, 1)).pk, uuid.UUID(second['id']))
        self.assertTrue(IlrProgrammeTemplateVersion.objects.filter(pk=first_id, sealed_at__isnull=False).exists())
