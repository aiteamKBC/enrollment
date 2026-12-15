"""Synthetic Phase 3A acceptance tests, refused outside the approved local target."""
import os
import json
import threading
import unittest
import uuid
from inspect import unwrap
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

from django.db import DatabaseError, connection, connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import RequestFactory, TransactionTestCase
from django.utils import timezone
from django.views.decorators.csrf import csrf_protect

from programme_suitability.catalog_models import CatalogCohort, CatalogProgramme
from programme_suitability.ilr_template_models import IlrProgrammeTemplateVersion
from programme_suitability.learner_ilr_models import (IlrAimFam, IlrAimFinancialRecord, IlrAimHoursRecord,
    IlrAimProviderMonitoring, IlrLearnerEpisode, IlrLearnerEvent, IlrLearningDelivery)
from programme_suitability.models import Assessment, SuitabilityRplReport, SuitabilityRplReduction

from .learner_repository import (LearnerIlrError, add_draft_component, edit_draft_aim,
                                 instantiate_episode, remove_draft_component, load_episode)
from .template_repository import publish_template, save_draft
from .template_rules import publication_snapshot
from .test_template_rules import synthetic_template
from .learner_views import learner_episodes, learner_aim
from .learner_child_repository import mutate_child
from .learner_views import learner_aim_children
from .reconciliation import preview as reconciliation_preview, apply_selected as apply_reconciliation


def _local_only():
    cfg = connection.settings_dict
    if os.environ.get('ILR_LEGACY_POSTGRES_APPROVED') != '1' or (
        cfg['ENGINE'], cfg['HOST'], str(cfg['PORT']), cfg['NAME']
    ) != ('django.db.backends.postgresql', '127.0.0.1', '55552', 'ilr_phase2b_disposable'):
        raise RuntimeError('Refusing Phase 3A tests outside approved disposable PostgreSQL')


@unittest.skipUnless(os.environ.get('ILR_LEGACY_POSTGRES_APPROVED') == '1', 'Separate legacy PostgreSQL target required')
class LearnerIlrPostgresTests(TransactionTestCase):
    @classmethod
    def setUpClass(cls):
        _local_only()
        super().setUpClass()

    def setUp(self):
        self.learner_id = uuid.uuid4().int % 1_000_000_000 + 1000
        self.programme = CatalogProgramme.objects.create(
            name='Synthetic reporting programme', code=f'SYN-{uuid.uuid4().hex[:10]}',
            level=4, total_cost=Decimal('10000.00'), epa_cost=Decimal('2000.00'), status='active',
        )
        self.cohort = CatalogCohort.objects.create(
            programme=self.programme, name='Synthetic cohort', start_date=date(2026, 9, 1),
            training_end_date=date(2027, 9, 1), epa_unit='months',
        )
        self.assessment = Assessment.objects.create(
            learner_id=self.learner_id, learner_kind='apprenticeship',
            configuration_version=1, configuration={'programmes': [
                {'id': 'SYNTH', 'level': 4, 'catalogueId': str(self.programme.pk), 'title': self.programme.name},
            ]}, pathway='synthetic', selected_programme='SYNTH',
            review={'programmeAssignment': {'status': 'APPLIED', 'cohortId': str(self.cohort.pk)}},
            confirmed_at=timezone.now(), selection_confirmed_at=timezone.now(),
        )
        with connection.cursor() as cursor:
            cursor.execute('INSERT INTO enrolment."Created_users" '
                           '(id, uuid, "Learner_type", "Programme", "Cohort") '
                           'VALUES (%s, %s, %s, %s, %s)',
                           [self.learner_id, str(uuid.uuid4()), 'apprenticeship',
                            self.programme.name, self.cohort.name])
        self.template = synthetic_template()
        save_draft(self.programme.pk, '2026-27', expected_revision=0,
                   template=self.template, actor='test:synthetic-editor')
        self.version_id = uuid.UUID(publish_template(
            self.programme.pk, '2026-27', expected_revision=1,
            reviewed_hash=publication_snapshot(self.template)[1],
            publication_key=uuid.uuid4(), actor='test:synthetic-publisher',
        )['id'])

    def tearDown(self):
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM enrolment."Created_users" WHERE id = %s', [self.learner_id])
        super().tearDown()

    def _instantiate(self, *, key=None, start='2026-09-10', version=None):
        return instantiate_episode(
            self.learner_id, collection_year='2026-27', learning_start_date=start,
            idempotency_key=key or uuid.uuid4(), history_basis='no_prior_return_confirmed',
            history_note='Synthetic prior-return check completed', actor='test:synthetic-admin',
            template_version_id=version, actual_commencement_confirmed=True,
        )

    def test_approved_hours_reconciliation_is_selective_idempotent_and_audited(self):
        episode = self._instantiate()
        aim = episode['aims'][0]
        report = SuitabilityRplReport.objects.create(
            learner_kind='apprenticeship', learner_id=self.learner_id,
            context_key=f'synthetic:{self.learner_id}', report_reference=f'SYN-{uuid.uuid4().hex}',
            status='finalised', source_snapshot_hash='synthetic-source-hash',
            source_versions={'planApplication': {'planHash': 'synthetic-plan-hash',
                'plan': [{'moduleId': 'synthetic-module', 'hours': '200'}]}},
        )
        SuitabilityRplReduction.objects.create(report=report, module_id='synthetic-module',
            module_title='Synthetic training', planned_hours=Decimal('210'),
            reduced_hours=Decimal('10'), evidence='Synthetic assessed evidence')
        self.assessment.review = {**self.assessment.review,
            'trainingPlanApproval': {'status': 'approved', 'reportId': report.pk,
                                     'reportVersion': 1, 'planHash': 'synthetic-plan-hash'}}
        self.assessment.save(update_fields=['review'])
        with connection.cursor() as cursor:
            cursor.execute('INSERT INTO enrolment."Training_Plan_Documents" '
                '(id, "Learner_kind", "Learner_id", "Status", "Fully_signed", "Otjh", '
                '"Learning_plan", "Created_at", "Updated_at") VALUES '
                '(%s, %s, %s, %s, true, %s::jsonb, %s::jsonb, now(), now())',
                [str(uuid.uuid4()), 'apprenticeship', self.learner_id, 'active',
                 json.dumps({'plannedTotal': 200}),
                 json.dumps([{'moduleId': 'synthetic-module', 'plannedOtjHours': 200}])])
        reviewed = reconciliation_preview(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(aim['id']))
        self.assertEqual({row['code']: row['proposed'] for row in reviewed['candidates']}, {'1': 200, '4': 10}, reviewed)
        self.assertTrue(all(row['status'] == 'missing' for row in reviewed['candidates']))
        key = uuid.uuid4()
        applied = apply_reconciliation(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(aim['id']),
            expected_revision=aim['revision'], review_hash=reviewed['review_hash'],
            codes=['1', '4'], request_key=key, actor='test:synthetic-admin',
            reason='Reviewed signed plan and approved RPL')
        self.assertEqual({row['code']: row['amount'] for row in applied['aim']['hours_records']}, {'1': 200, '4': 10})
        self.assertTrue(apply_reconciliation(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(aim['id']),
            expected_revision=aim['revision'], review_hash=reviewed['review_hash'],
            codes=['1', '4'], request_key=key, actor='test:synthetic-admin',
            reason='Retry')['replayed'])
        self.assertEqual(IlrLearnerEvent.objects.filter(event_type='source_reconciled').count(), 1)
        with self.assertRaisesRegex(LearnerIlrError, 'revision changed'):
            apply_reconciliation(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(aim['id']),
                expected_revision=aim['revision'], review_hash=reviewed['review_hash'],
                codes=['1'], request_key=uuid.uuid4(), actor='test:synthetic-admin', reason='Stale')
        current = applied['aim']
        hours = next(row for row in current['hours_records'] if row['code'] == '1')
        changed = mutate_child(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(aim['id']),
            'hours', operation='edit', fields={'type': 'HRS', 'code': '1', 'amount': 190,
                'evidence': 'Synthetic draft correction'}, record_id=uuid.UUID(hours['id']),
            expected_revision=current['revision'], actor='test:synthetic-admin',
            reason='Review draft discrepancy')['aim']
        discrepancy = reconciliation_preview(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(aim['id']))
        self.assertEqual(next(row for row in discrepancy['candidates'] if row['code'] == '1')['status'], 'discrepancy')
        report.source_snapshot_hash = 'changed-source-hash'
        report.save(update_fields=['source_snapshot_hash'])
        with self.assertRaisesRegex(LearnerIlrError, 'Source evidence'):
            apply_reconciliation(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(aim['id']),
                expected_revision=changed['revision'], review_hash=discrepancy['review_hash'],
                codes=['1'], request_key=uuid.uuid4(), actor='test:synthetic-admin', reason='Stale source')
        fresh = reconciliation_preview(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(aim['id']))
        corrected = apply_reconciliation(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(aim['id']),
            expected_revision=changed['revision'], review_hash=fresh['review_hash'],
            codes=['1'], request_key=uuid.uuid4(), actor='test:synthetic-admin',
            reason='Approved evidence supersedes draft hours')
        self.assertEqual(next(row for row in corrected['aim']['hours_records'] if row['code'] == '1')['amount'], 200)
        self.assertEqual(IlrLearnerEvent.objects.filter(event_type='source_reconciled').count(), 2)
        latest_hours = next(row for row in corrected['aim']['hours_records'] if row['code'] == '1')
        changed_again = mutate_child(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(aim['id']),
            'hours', operation='edit', fields={'type': 'HRS', 'code': '1', 'amount': 190,
                'evidence': 'Synthetic concurrent correction'}, record_id=uuid.UUID(latest_hours['id']),
            expected_revision=corrected['aim']['revision'], actor='test:synthetic-admin',
            reason='Concurrent review')['aim']
        concurrent_preview = reconciliation_preview(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(aim['id']))
        barrier = threading.Barrier(2)
        def reconcile_worker():
            try:
                barrier.wait(timeout=10)
                try:
                    apply_reconciliation(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(aim['id']),
                        expected_revision=changed_again['revision'], review_hash=concurrent_preview['review_hash'],
                        codes=['1'], request_key=uuid.uuid4(), actor='test:synthetic-admin',
                        reason='Reviewed concurrent evidence')
                    return 'applied'
                except LearnerIlrError as exc:
                    return exc.code
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: reconcile_worker(), range(2)))
        self.assertEqual(sorted(outcomes), ['applied', 'revision_conflict'])
        self.assertEqual(IlrAimHoursRecord.objects.filter(aim_id=aim['id'], hours_code='1').count(), 1)
        IlrLearnerEpisode.objects.filter(pk=episode['id']).update(status='reported')
        protected = reconciliation_preview(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(aim['id']))
        self.assertTrue(all(row['status'] == 'protected' for row in protected['candidates']))
        with self.assertRaisesRegex(LearnerIlrError, 'historical correction'):
            apply_reconciliation(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(aim['id']),
                expected_revision=protected['aim_revision'], review_hash=protected['review_hash'],
                codes=['1'], request_key=uuid.uuid4(), actor='test:synthetic-admin',
                reason='Protected history test')

    def test_instantiation_idempotency_and_relationships(self):
        key = uuid.uuid4()
        first = self._instantiate(key=key, version=self.version_id)
        self.assertEqual(self._instantiate(key=key)['id'], first['id'])
        self.assertEqual(self._instantiate()['id'], first['id'])
        self.assertEqual([aim['aim_seq_number'] for aim in first['aims']], [1, 2])
        self.assertEqual(first['aims'][1]['parent_aim_id'], first['aims'][0]['id'])
        self.assertEqual(first['aims'][0]['swsup_aim_id'], first['aims'][0]['id'])
        self.assertEqual(first['template_version_id'], str(self.version_id))
        self.assertEqual(first['template_version_number'], 1)
        self.assertTrue(first['template_version_published_at'])
        self.assertEqual(first['aims'][0]['learn_aim_title'], 'Generic code to identify ILR programme aims')
        self.assertEqual(first['aims'][0]['requiredness']['planned_end_date'], 'required')
        self.assertTrue(all(row['state'] == 'proposed' for aim in first['aims'] for row in aim['fam_records']))
        self.assertEqual(IlrLearnerEpisode.objects.count(), 1)
        self.assertEqual(IlrLearningDelivery.objects.count(), 2)
        self.assertEqual(IlrLearnerEvent.objects.filter(event_type='episode_instantiated').count(), 1)
        self.assertTrue(IlrLearnerEpisode.objects.get(pk=first['id']).source_placement['actual_commencement_confirmed'])

    def test_actual_commencement_is_required_before_episode_creation(self):
        with self.assertRaisesRegex(LearnerIlrError, 'actually commenced'):
            instantiate_episode(
                self.learner_id, collection_year='2026-27', learning_start_date='2026-09-10',
                idempotency_key=uuid.uuid4(), history_basis='no_prior_return_confirmed',
                history_note='Synthetic prior-return check completed', actor='test:synthetic-admin',
                actual_commencement_confirmed=False,
            )
        with self.assertRaisesRegex(LearnerIlrError, 'cannot be in the future'):
            self._instantiate(start=(timezone.localdate() + timedelta(days=1)).isoformat())
        self.assertFalse(IlrLearnerEpisode.objects.exists())

    def test_missing_confirmation_history_and_template_are_refused_without_writes(self):
        with self.assertRaisesRegex(LearnerIlrError, 'no-prior-return'):
            instantiate_episode(self.learner_id, collection_year='2026-27',
                                learning_start_date='2026-09-10', idempotency_key=uuid.uuid4(),
                                history_basis='', history_note='', actor='test:admin',
                                actual_commencement_confirmed=True)
        self.assessment.selection_confirmed_at = None
        self.assessment.save(update_fields=('selection_confirmed_at',))
        with self.assertRaisesRegex(LearnerIlrError, 'Confirm the learner programme'):
            self._instantiate()
        self.assessment.selection_confirmed_at = timezone.now()
        self.assessment.save(update_fields=('selection_confirmed_at',))
        with self.assertRaisesRegex(LearnerIlrError, 'No eligible published'):
            self._instantiate(start='2026-08-10')
        self.assertFalse(IlrLearnerEpisode.objects.exists())

    def test_multiple_episodes_keep_pinned_versions_and_learner_sequences(self):
        first = self._instantiate()
        revised = dict(self.template, effective_from='2026-09-15')
        save_draft(self.programme.pk, '2026-27', expected_revision=1,
                   template=revised, actor='test:synthetic-editor')
        second_version = publish_template(
            self.programme.pk, '2026-27', expected_revision=2,
            reviewed_hash=publication_snapshot(revised)[1],
            publication_key=uuid.uuid4(), actor='test:synthetic-publisher',
        )['id']
        second = self._instantiate(start='2026-10-01')
        self.assertEqual(first['template_version_id'], str(self.version_id))
        self.assertEqual(second['template_version_id'], second_version)
        self.assertEqual(second['episode_number'], 2)
        self.assertEqual([aim['aim_seq_number'] for aim in second['aims']], [3, 4])
        self.assertEqual(IlrProgrammeTemplateVersion.objects.count(), 2)

    def test_concurrent_requests_have_one_episode(self):
        barrier = threading.Barrier(2)
        key = uuid.uuid4()

        def worker(_):
            try:
                barrier.wait(timeout=10)
                return self._instantiate(key=key)['id']
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(worker, range(2)))
        self.assertEqual(results[0], results[1])
        self.assertEqual(IlrLearnerEpisode.objects.count(), 1)
        self.assertEqual(IlrLearningDelivery.objects.count(), 2)

    def test_aim_edit_add_remove_and_reported_protection(self):
        episode = self._instantiate()
        component = episode['aims'][1]
        revised = edit_draft_aim(
            self.learner_id, uuid.UUID(episode['id']), uuid.UUID(component['id']),
            expected_revision=1, changes={'planned_end_date': '2027-06-30',
                                          'completion_status': '1'},
            actor='test:synthetic-editor', reason='Synthetic learner plan review',
        )
        self.assertEqual(revised['aim']['revision'], 2)
        self.assertEqual(revised['aim']['planned_end_date'], '2027-06-30')
        with self.assertRaisesRegex(LearnerIlrError, 'revision has changed'):
            edit_draft_aim(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(component['id']),
                           expected_revision=1, changes={'outcome': '1'},
                           actor='test:editor', reason='stale')
        added = add_draft_component(
            self.learner_id, uuid.UUID(episode['id']), fields={
                'learn_aim_ref': '60075879', 'start_date': '2026-09-10',
                'planned_end_date': '2027-06-30', 'completion_status': '1',
            }, actor='test:synthetic-editor', reason='Synthetic additional learning aim',
        )
        self.assertEqual(added['aim']['aim_seq_number'], 3)
        with self.assertRaisesRegex(LearnerIlrError, 'Remove later draft aims first'):
            remove_draft_component(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(component['id']),
                                   expected_revision=2, actor='test:editor', reason='synthetic')
        removed = remove_draft_component(
            self.learner_id, uuid.UUID(episode['id']), uuid.UUID(added['aim']['id']),
            expected_revision=1, actor='test:synthetic-editor', reason='Synthetic plan changed',
        )
        self.assertEqual(removed['removed_aim_id'], added['aim']['id'])
        self.assertEqual(IlrLearningDelivery.objects.count(), 2)
        protected = IlrLearningDelivery.objects.create(
            episode=IlrLearnerEpisode.objects.get(pk=episode['id']), learner_id=self.learner_id,
            parent_aim_id=episode['aims'][0]['id'], aim_type='3', aim_seq_number=3,
            learn_aim_ref='60075879', funding_model='36', programme_type='25',
            standard_code='1', start_date=date(2026, 9, 10), previously_reported=True,
            created_by='test:history', updated_by='test:history',
        )
        with self.assertRaisesRegex(LearnerIlrError, 'Previously reported aims'):
            edit_draft_aim(self.learner_id, uuid.UUID(episode['id']), protected.pk,
                           expected_revision=1, changes={'outcome': '1'},
                           actor='test:editor', reason='synthetic')

    def test_database_guards_and_reverse_refusal(self):
        episode = self._instantiate()
        programme_aim = IlrLearningDelivery.objects.get(pk=episode['aims'][0]['id'])
        component = IlrLearningDelivery.objects.get(pk=episode['aims'][1]['id'])
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute('UPDATE ilr_learner_episode SET template_version_id = %s WHERE id = %s',
                               [str(uuid.uuid4()), episode['id']])
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute('UPDATE ilr_learning_delivery SET aim_seq_number = 42 WHERE id = %s',
                               [str(component.pk)])
        with self.assertRaises(DatabaseError), transaction.atomic():
            IlrLearningDelivery.objects.create(
                episode=programme_aim.episode, learner_id=self.learner_id,
                parent_aim=component, aim_type='3', aim_seq_number=3,
                learn_aim_ref='60075879', funding_model='36', programme_type='25',
                standard_code='1', start_date=date(2026, 9, 10),
                created_by='test:invalid', updated_by='test:invalid',
            )
        event = IlrLearnerEvent.objects.first()
        with self.assertRaises(DatabaseError), transaction.atomic():
            event.delete()
        migration = __import__('programme_suitability.migrations.0033_learner_ilr_phase3a', fromlist=['x'])
        from django.apps import apps
        from types import SimpleNamespace
        with self.assertRaises(RuntimeError):
            migration.refuse_populated_reverse(apps, SimpleNamespace(connection=connection))

    def test_api_permissions_gate_revision_and_audit_history(self):
        factory = RequestFactory()
        # Provider-scope tables arrive in 0044. At this historical 0036 leaf,
        # exercise the inner permission/revision view and retain CSRF checking.
        legacy_episodes = unwrap(learner_episodes)
        legacy_aim = csrf_protect(unwrap(learner_aim))
        path = f'/enrolment_api/learners/{self.learner_id}/ilr/episodes/'
        request = factory.get(path)
        request.user = SimpleNamespace(is_authenticated=True, is_staff=False,
                                       is_superuser=False, pk='synthetic-reader')
        # Provider scoping now hides unauthorised learner identity before the
        # older endpoint permission gate runs.
        self.assertEqual(learner_episodes(request, learner_id=self.learner_id).status_code, 404)
        self.assertEqual(legacy_episodes(request, learner_id=self.learner_id).status_code, 403)
        request.user = SimpleNamespace(is_authenticated=True, is_staff=True,
                                       is_superuser=True, pk='synthetic-admin')
        # The historical 0036 schema predates provider grants, so current
        # routes must deny it even for a staff user; only the unwrapped
        # historical endpoint is exercised against this old migration leaf.
        self.assertEqual(learner_episodes(request, learner_id=self.learner_id).status_code, 403)
        self.assertEqual(legacy_episodes(request, learner_id=self.learner_id).status_code, 200)
        created = self._instantiate()
        aim = created['aims'][1]
        url = path + f'{created["id"]}/aims/{aim["id"]}/'
        request = factory.patch(url, data=json.dumps({'changes': {'planned_end_date': '2027-06-30'},
                                                        'reason': 'Synthetic review'}),
                                content_type='application/json')
        request.user = SimpleNamespace(is_authenticated=True, is_staff=True,
                                       is_superuser=True, pk='synthetic-admin')
        self.assertEqual(legacy_aim(request, learner_id=self.learner_id,
                                     episode_id=uuid.UUID(created['id']),
                                     aim_id=uuid.UUID(aim['id'])).status_code, 403)
        request._dont_enforce_csrf_checks = True
        self.assertEqual(legacy_aim(request, learner_id=self.learner_id,
                                     episode_id=uuid.UUID(created['id']),
                                     aim_id=uuid.UUID(aim['id'])).status_code, 428)
        request = factory.patch(url, data=json.dumps({'changes': {'planned_end_date': '2027-06-30'},
                                                        'reason': 'Synthetic review'}),
                                content_type='application/json', HTTP_IF_MATCH='"1"')
        request.user = SimpleNamespace(is_authenticated=True, is_staff=True,
                                       is_superuser=True, pk='synthetic-admin')
        request._dont_enforce_csrf_checks = True
        response = legacy_aim(request, learner_id=self.learner_id,
                               episode_id=uuid.UUID(created['id']), aim_id=uuid.UUID(aim['id']))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)['aim']['planned_end_date'], '2027-06-30')
        request = factory.get(path)
        request.user = SimpleNamespace(is_authenticated=True, is_staff=True,
                                       is_superuser=True, pk='synthetic-admin')
        history = json.loads(legacy_episodes(request, learner_id=self.learner_id).content)['episodes'][0]['history']
        self.assertEqual(history[0]['event_type'], 'aim_edited')
        self.assertEqual(history[0]['actor'], 'django:synthetic-admin')

    def test_reported_episode_blocks_direct_aim_and_fam_writes(self):
        episode = self._instantiate()
        episode_row = IlrLearnerEpisode.objects.get(pk=episode['id'])
        component = IlrLearningDelivery.objects.get(pk=episode['aims'][1]['id'])
        fam = IlrAimFam.objects.filter(aim=component).first()
        episode_row.status = 'reported'
        episode_row.save(update_fields=('status', 'updated_at'))
        with self.assertRaises(DatabaseError), transaction.atomic():
            IlrLearningDelivery.objects.filter(pk=component.pk).update(planned_end_date=date(2027, 7, 1))
        with self.assertRaises(DatabaseError), transaction.atomic():
            IlrLearningDelivery.objects.create(
                episode=episode_row, learner_id=self.learner_id,
                parent_aim_id=episode['aims'][0]['id'], aim_type='3', aim_seq_number=3,
                learn_aim_ref='60075879', funding_model='36', programme_type='25',
                standard_code='1', start_date=date(2026, 9, 10),
                created_by='test:invalid', updated_by='test:invalid',
            )
        with self.assertRaises(DatabaseError), transaction.atomic():
            IlrAimFam.objects.filter(pk=fam.pk).update(fam_code='999')
        with self.assertRaises(RuntimeError):
            migration = __import__('programme_suitability.migrations.0034_learner_ilr_reported_guard',
                                   fromlist=['x'])
            migration.remove(None, SimpleNamespace(connection=connection))

    def test_reported_aim_blocks_direct_fam_insert(self):
        episode = self._instantiate()
        protected = IlrLearningDelivery.objects.create(
            episode_id=episode['id'], learner_id=self.learner_id,
            parent_aim_id=episode['aims'][0]['id'], aim_type='3', aim_seq_number=3,
            learn_aim_ref='60075879', funding_model='36', programme_type='25',
            standard_code='1', start_date=date(2026, 9, 10), previously_reported=True,
            created_by='test:history', updated_by='test:history',
        )
        with self.assertRaises(DatabaseError), transaction.atomic():
            IlrAimFam.objects.create(aim=protected, fam_type='SOF', fam_code='105')


    def test_child_financial_hours_fam_and_provider_persistence(self):
        episode = self._instantiate()
        aim = episode['aims'][0]
        def write(kind, fields, operation='add', record_id=None):
            nonlocal aim
            result = mutate_child(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(aim['id']),
                                  kind, operation=operation, fields=fields, record_id=record_id,
                                  expected_revision=aim['revision'], actor='test:synthetic-editor',
                                  reason='Synthetic reporting review')
            aim = result['aim']
            return result
        write('financial', {'type': 'TNP', 'code': '1', 'date': '2026-09-10', 'amount': 5000,
                            'evidence': 'Synthetic learner-specific training price approval'})
        write('financial', {'type': 'TNP', 'code': '2', 'date': '2026-09-10', 'amount': 1000,
                            'evidence': 'Synthetic learner-specific assessment price approval'})
        write('financial', {'type': 'PMR', 'code': '2', 'date': '2026-10-10', 'amount': 250,
                            'evidence': 'Synthetic payment receipt'})
        write('financial', {'type': 'RIP', 'code': '1', 'date': '2026-09-10', 'amount': 300,
                            'evidence': 'Synthetic approved price reduction decision'})
        first = next(row for row in aim['financial_records'] if row['type'] == 'TNP' and row['code'] == '1')
        write('financial', {'type': 'TNP', 'code': '1', 'date': '2026-09-10', 'amount': 5100,
                            'evidence': 'Synthetic amended learner-specific price approval'},
              'edit', uuid.UUID(first['id']))
        write('hours', {'type': 'HRS', 'code': '1', 'amount': 200})
        write('hours', {'type': 'HRS', 'code': '4', 'amount': 25})
        first_hours = next(row for row in aim['hours_records'] if row['code'] == '1')
        write('hours', {'type': 'HRS', 'code': '1', 'amount': 210, 'evidence': 'Revised synthetic plan'},
              'edit', uuid.UUID(first_hours['id']))
        aim = edit_draft_aim(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(aim['id']),
            expected_revision=aim['revision'], changes={'planned_end_date': '2027-07-01',
                'completion_status': '2', 'actual_end_date': '2027-06-01', 'outcome': '8'},
            actor='test:synthetic-editor', reason='Synthetic training completed')['aim']
        write('hours', {'type': 'HRS', 'code': '3', 'amount': 160,
                        'evidence': 'Synthetic delivered-hours record at practical period end'})
        write('provider_monitoring', {'occurrence': 'A', 'value': 'SYNTHETIC'})
        provider = aim['provider_monitoring_records'][0]
        write('provider_monitoring', {'occurrence': 'A', 'value': 'REVIEWED'},
              'edit', uuid.UUID(provider['id']))
        write('fam', {'type': 'LSF', 'code': '1', 'date_from': '2026-09-10',
                      'date_to': '2026-10-10', 'evidence': 'Synthetic support review'})
        lsf = next(row for row in aim['fam_records'] if row['type'] == 'LSF')
        write('fam', {'type': 'LSF', 'code': '1', 'date_from': '2026-09-10',
                      'date_to': '2026-11-10', 'evidence': 'Revised synthetic support review'},
              'edit', uuid.UUID(lsf['id']))
        self.assertEqual(len(aim['financial_records']), 4)
        self.assertEqual(len(aim['hours_records']), 3)
        reloaded = load_episode(self.learner_id, uuid.UUID(episode['id']))['aims'][0]
        self.assertEqual(reloaded['provider_monitoring_records'][0]['value'], 'REVIEWED')
        self.assertEqual(next(row for row in reloaded['hours_records'] if row['code'] == '1')['amount'], 210)
        self.assertEqual(next(row for row in reloaded['fam_records'] if row['type'] == 'LSF')['date_to'], '2026-11-10')
        self.assertEqual(next(row for row in reloaded['financial_records'] if row['type'] == 'TNP' and row['code'] == '1')['amount'], 5100)
        self.assertEqual(IlrAimFinancialRecord.objects.count(), 4)
        self.assertEqual(IlrAimHoursRecord.objects.count(), 3)
        self.assertEqual(IlrAimProviderMonitoring.objects.count(), 1)
        self.assertEqual(IlrLearnerEvent.objects.filter(event_type='financial_add').count(), 4)

    def test_child_invalid_combinations_revisions_and_permissions(self):
        episode = self._instantiate()
        aim = episode['aims'][0]
        eid, aid = uuid.UUID(episode['id']), uuid.UUID(aim['id'])
        def attempt(kind, fields, target=aim):
            return mutate_child(self.learner_id, eid, uuid.UUID(target['id']), kind,
                                operation='add', fields=fields, record_id=None,
                                expected_revision=target['revision'], actor='test:editor', reason='Synthetic check')
        with self.assertRaises(LearnerIlrError):
            attempt('financial', {'type': 'ADP', 'code': '1', 'date': '2026-09-10', 'amount': 1})
        with self.assertRaises(LearnerIlrError):
            attempt('financial', {'type': 'RIP', 'code': '1', 'date': '2026-09-10', 'amount': 2})
        with self.assertRaises(LearnerIlrError):
            attempt('financial', {'type': 'PMR', 'code': '2', 'date': '2026-09-10', 'amount': 1})
        with self.assertRaisesRegex(LearnerIlrError, 'learner-specific negotiated price'):
            attempt('financial', {'type': 'TNP', 'code': '1', 'date': '2026-09-10', 'amount': 5000})
        with self.assertRaisesRegex(LearnerIlrError, 'price reduction decision'):
            attempt('financial', {'type': 'RIP', 'code': '1', 'date': '2026-09-10', 'amount': 100})
        with self.assertRaises(LearnerIlrError):
            attempt('hours', {'type': 'HRS', 'code': '3', 'amount': 10})
        with self.assertRaises(LearnerIlrError):
            attempt('fam', {'type': 'LSF', 'code': '1', 'date_from': '2026-09-10'})
        with self.assertRaises(LearnerIlrError):
            attempt('fam', {'type': 'ACT', 'code': '1', 'date_from': '2026-09-10'}, episode['aims'][1])
        with self.assertRaises(LearnerIlrError):
            attempt('provider_monitoring', {'occurrence': '1', 'value': 'INVALID'})
        revised = attempt('hours', {'type': 'HRS', 'code': '3', 'amount': 120,
                                    'evidence': 'Synthetic practical-period end confirmed'})['aim']
        with self.assertRaisesRegex(LearnerIlrError, 'revision changed'):
            attempt('hours', {'type': 'HRS', 'code': '4', 'amount': 20})
        with self.assertRaises(LearnerIlrError):
            attempt('hours', {'type': 'HRS', 'code': '3', 'amount': 120,
                              'evidence': 'Synthetic practical-period end confirmed'}, revised)
        factory = RequestFactory()
        url = f'/enrolment_api/learners/{self.learner_id}/ilr/episodes/{eid}/aims/{aid}/children/hours/'
        request = factory.post(url, data=json.dumps({'fields': {'type': 'HRS', 'code': '4', 'amount': 20},
                                                      'reason': 'Synthetic review'}), content_type='application/json',
                               HTTP_IF_MATCH=f'"{revised["revision"]}"')
        request.user = SimpleNamespace(is_authenticated=True, is_staff=False, is_superuser=False,
                                       has_perm=lambda _: False, pk='reader')
        request._dont_enforce_csrf_checks = True
        legacy_children = unwrap(learner_aim_children)
        self.assertEqual(learner_aim_children(request, self.learner_id, eid, aid, 'hours').status_code, 404)
        self.assertEqual(legacy_children(request, self.learner_id, eid, aid, 'hours').status_code, 403)
        request.user = SimpleNamespace(is_authenticated=True, is_staff=True, is_superuser=True, pk='editor')
        response = legacy_children(request, self.learner_id, eid, aid, 'hours')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(json.loads(response.content)['aim']['hours_records']), 2)

    def test_child_direct_sql_guards_and_cross_aim_relationships(self):
        episode = self._instantiate()
        aim, component = episode['aims']
        financial = mutate_child(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(aim['id']),
            'financial', operation='add', fields={'type': 'TNP', 'code': '1', 'date': '2026-09-10', 'amount': 5000,
                                                  'evidence': 'Synthetic learner-specific price approval'},
            record_id=None, expected_revision=aim['revision'], actor='test:editor', reason='Synthetic price')['aim']['financial_records'][0]
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute('UPDATE ilr_aim_financial_record SET aim_id = %s WHERE id = %s',
                               [component['id'], financial['id']])
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute('INSERT INTO ilr_aim_hours_record (id, aim_id, hours_type, hours_code, amount, state, source, evidence, revision, created_by, updated_by, created_at, updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,now(),now())',
                               [str(uuid.uuid4()), component['id'], 'HRS', '1', 200, 'draft', 'staff_entry', '', 1, 'test', 'test'])
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute('UPDATE ilr_aim_financial_record SET financial_type = %s WHERE id = %s',
                               ['ADP', financial['id']])
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute('INSERT INTO ilr_aim_financial_record (id, aim_id, financial_type, financial_code, record_date, amount, state, source, evidence, revision, created_by, updated_by, created_at, updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,now(),now())',
                               [str(uuid.uuid4()), aim['id'], 'TNP', '1', '2026-09-10', 5000, 'draft', 'staff_entry', '', 1, 'test', 'test'])
        fam = IlrAimFam.objects.get(aim_id=aim['id'], fam_type='SOF')
        IlrAimFam.objects.filter(pk=fam.pk).update(state='confirmed')
        with self.assertRaises(DatabaseError), transaction.atomic():
            IlrAimFam.objects.filter(pk=fam.pk).update(fam_code='107')
        with self.assertRaises(DatabaseError), transaction.atomic():
            IlrAimFam.objects.filter(pk=fam.pk).delete()
        hours = IlrAimHoursRecord.objects.create(aim_id=aim['id'], hours_type='HRS', hours_code='1',
            amount=200, created_by='test', updated_by='test')
        provider = IlrAimProviderMonitoring.objects.create(aim_id=aim['id'], occurrence='A',
            value='SYNTHETIC', created_by='test', updated_by='test')
        IlrLearnerEpisode.objects.filter(pk=episode['id']).update(status='reported')
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute('UPDATE ilr_aim_financial_record SET amount = 999 WHERE id = %s', [financial['id']])
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute('DELETE FROM ilr_aim_financial_record WHERE id = %s', [financial['id']])
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute('INSERT INTO ilr_aim_provider_monitoring (id, aim_id, occurrence, value, state, source, evidence, revision, created_by, updated_by, created_at, updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,now(),now())',
                               [str(uuid.uuid4()), aim['id'], 'B', 'NEW', 'draft', 'staff_entry', '', 1, 'test', 'test'])
        for model, row, changes in (
            (IlrAimHoursRecord, hours, {'amount': 201}),
            (IlrAimProviderMonitoring, provider, {'value': 'CHANGED'}),
            (IlrAimFam, fam, {'evidence': 'changed'}),
        ):
            with self.assertRaises(DatabaseError), transaction.atomic():
                model.objects.filter(pk=row.pk).update(**changes)
            with self.assertRaises(DatabaseError), transaction.atomic():
                model.objects.filter(pk=row.pk).delete()
        with self.assertRaises(DatabaseError), transaction.atomic():
            IlrAimHoursRecord.objects.create(aim_id=aim['id'], hours_type='HRS', hours_code='4',
                amount=10, created_by='test', updated_by='test')
        with self.assertRaises(DatabaseError), transaction.atomic():
            IlrAimFam.objects.create(aim_id=aim['id'], fam_type='LSF', fam_code='1',
                date_from=date(2026, 9, 10), date_to=date(2026, 10, 10))
        with self.assertRaises(DatabaseError), transaction.atomic():
            IlrAimFinancialRecord.objects.create(aim_id=aim['id'], financial_type='TNP', financial_code='2',
                record_date=date(2026, 9, 10), amount=1000, created_by='test', updated_by='test')
        migration = __import__('programme_suitability.migrations.0035_learner_ilr_child_records', fromlist=['x'])
        with self.assertRaises(RuntimeError):
            migration.remove(None, SimpleNamespace(connection=connection))
        migration = __import__('programme_suitability.migrations.0036_learner_ilr_child_integrity', fromlist=['x'])
        with self.assertRaises(RuntimeError):
            migration.remove(None, SimpleNamespace(connection=connection))

    def test_child_concurrent_writes_preserve_one_revision(self):
        episode = self._instantiate()
        aim = episode['aims'][0]
        barrier = threading.Barrier(2)

        def worker(code):
            try:
                barrier.wait(timeout=10)
                try:
                    result = mutate_child(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(aim['id']),
                        'hours', operation='add', fields={'type': 'HRS', 'code': code, 'amount': 200},
                        record_id=None, expected_revision=aim['revision'], actor='test:concurrent',
                        reason='Synthetic concurrent check')
                    return result['aim']['revision']
                except LearnerIlrError as exc:
                    return exc.code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(worker, ('1', '4')))
        self.assertEqual(sorted(map(str, results)), ['2', 'revision_conflict'])
        self.assertEqual(IlrAimHoursRecord.objects.count(), 1)
        self.assertEqual(IlrLearningDelivery.objects.get(pk=aim['id']).revision, 2)

    def test_reported_transition_serializes_with_child_write(self):
        for index, (kind, fields) in enumerate((
            ('hours', {'type': 'HRS', 'code': '1', 'amount': 200}),
            ('financial', {'type': 'TNP', 'code': '1', 'date': '2026-09-10', 'amount': 2000,
                           'evidence': 'Synthetic learner-specific price approval'}),
            ('fam', {'type': 'LSF', 'code': '1', 'date_from': '2026-09-10', 'date_to': '2026-10-10'}),
            ('provider_monitoring', {'occurrence': 'A', 'value': 'SYNTHETIC'}),
        )):
            with self.subTest(kind=kind):
                start = (date(2026, 9, 10) + timedelta(days=index)).isoformat()
                episode = self._instantiate(start=start)
                aim = episode['aims'][0]
                ready, release = threading.Event(), threading.Event()

                def mark_reported():
                    try:
                        with transaction.atomic():
                            IlrLearnerEpisode.objects.select_for_update().get(pk=episode['id'])
                            IlrLearnerEpisode.objects.filter(pk=episode['id']).update(status='reported')
                            ready.set()
                            if not release.wait(timeout=10):
                                raise RuntimeError('Synthetic race test timed out')
                    finally:
                        connections.close_all()

                def add_child():
                    try:
                        if not ready.wait(timeout=10):
                            raise RuntimeError('Synthetic race test did not begin')
                        try:
                            mutate_child(self.learner_id, uuid.UUID(episode['id']), uuid.UUID(aim['id']),
                                kind, operation='add', fields=fields, record_id=None,
                                expected_revision=aim['revision'], actor='test:race', reason='Synthetic race')
                            return 'unexpected_write'
                        except LearnerIlrError as exc:
                            return exc.code
                    finally:
                        connections.close_all()

                with ThreadPoolExecutor(max_workers=2) as pool:
                    reported = pool.submit(mark_reported)
                    child = pool.submit(add_child)
                    self.assertTrue(ready.wait(timeout=10))
                    release.set()
                    reported.result(timeout=10)
                    self.assertEqual(child.result(timeout=10), 'reported_aim')
        self.assertEqual(IlrAimHoursRecord.objects.count(), 0)


@unittest.skipUnless(os.environ.get('ILR_LEGACY_POSTGRES_APPROVED') == '1', 'Separate legacy PostgreSQL target required')
class LearnerIlrEmptyMigrationReversal(TransactionTestCase):
    def test_empty_reverse_and_reapply_preserve_catalogue(self):
        _local_only()
        previous = ('programme_suitability', '0032_programme_ilr_templates')
        current = ('programme_suitability', '0036_learner_ilr_child_integrity')
        self.assertIn(current, MigrationExecutor(connection).loader.applied_migrations)
        count = CatalogProgramme.objects.count()
        MigrationExecutor(connection).migrate([previous])
        with connection.cursor() as cursor:
            cursor.execute("SELECT to_regclass('public.ilr_learner_episode')")
            self.assertIsNone(cursor.fetchone()[0])
            cursor.execute("SELECT to_regclass('public.programme_suitability_catalogprogramme')")
            self.assertIsNotNone(cursor.fetchone()[0])
        MigrationExecutor(connection).migrate([current])
        self.assertEqual(CatalogProgramme.objects.count(), count)
