"""Regression coverage for approved and scheduled LMS catalogue synchronisation."""
from copy import deepcopy
from datetime import date, timedelta
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from django.test import Client

from learner_api.models import StaffUser
from login.models import LoginAccount
from login.sessions import COOKIE_NAME, issue_session

from .catalog_lms import CatalogLmsError, approve_import
from .catalog_models import (CatalogCohort, CatalogDelivery, CatalogGroup, CatalogKsb, CatalogLmsSyncRun,
                             CatalogLmsSyncSetting, CatalogModule, CatalogProgramme)
from .catalog_sync import approve, check, configure, counts, due, get_setting, interval, operation, safe_keys
from .test_catalog_lms import MODULE_COUNTS, PRICING, preview, raw_snapshot, snapshot
from .catalog_lms import normalize_snapshot


class SyncRulesTests(SimpleTestCase):
    def test_minimum_interval_and_safe_changes(self):
        self.assertEqual(interval(15, 'minutes'), timedelta(minutes=15))
        with self.assertRaises(Exception):
            interval(14, 'minutes')
        changes = [
            {'key': 'safe', 'state': 'modified', 'entity_type': 'group', 'fields': [{'field': 'name'}]},
            {'key': 'epa', 'state': 'modified', 'entity_type': 'cohort', 'fields': [{'field': 'epa_period'}]},
            {'key': 'hours', 'state': 'modified', 'entity_type': 'module_template', 'fields': [{'field': 'source_curriculum'}]},
            {'key': 'removed', 'state': 'missing_source', 'entity_type': 'group', 'fields': []},
            {'key': 'new', 'state': 'new', 'entity_type': 'ksb', 'fields': []},
            {'key': 'new-module', 'state': 'new', 'entity_type': 'module_template', 'source_id': 'm2', 'fields': []},
            {'key': 'new-delivery', 'state': 'new', 'entity_type': 'module_delivery', 'source_id': 'm2', 'fields': []},
        ]
        self.assertEqual(safe_keys(changes, {'modules': [{'id': 'm2', 'source_curriculum': {'hours_state': 'available'}}]}),
                         ['safe', 'new', 'new-module'])

    def test_counts_exclude_unchanged_from_changes(self):
        self.assertEqual(counts({'unchanged_count': 7, 'changes': [
            {'state': 'new'}, {'state': 'modified'}, {'state': 'missing_source'}, {'state': 'conflict'},
        ]}), {'new': 1, 'modified': 1, 'unchanged': 7, 'removed': 1, 'conflict': 1})


class SyncPersistenceTests(TestCase):
    def imported(self, source=None):
        normalized = normalize_snapshot(source or raw_snapshot(), programme_id='PROG-ME-L4',
                                        standard_ref='ST0596', standard_version='1.0')
        with patch('programme_suitability.catalog_lms.preview_import', return_value=preview(normalized)):
            result = approve_import('a' * 64, 'PROG-ME-L4', None, 'ST0596', '1.0',
                                    PRICING, '41', module_counts=MODULE_COUNTS)
        return CatalogProgramme.objects.get(pk=result['programme_id'])

    @patch('programme_suitability.catalog_lms.normalize_snapshot')
    @patch('programme_suitability.catalog_lms.read_catalogue_snapshot')
    def test_repeated_unchanged_sync_and_newly_populated_epa_require_approval(self, mocked_read, mocked_normalize):
        raw = raw_snapshot()
        raw['hierarchy'][0]['epa_months'] = None
        raw['hierarchy'][0]['apprenticeship_end_date'] = None
        programme = self.imported(raw)
        cohort = CatalogCohort.objects.get(programme=programme)
        self.assertIsNone(cohort.epa_period)
        self.assertIsNone(cohort.apprenticeship_end_date)
        original_revision = programme.revision
        original_pricing = (programme.total_cost, programme.epa_cost, programme.funding_band_maximum, programme.epao)
        module = CatalogModule.objects.get(programme=programme)
        original_counts = (module.reviews, module.books)
        original_pin = CatalogDelivery.objects.get().module_revision_id
        unchanged = normalize_snapshot(raw, programme_id='PROG-ME-L4', standard_ref='ST0596', standard_version='1.0')
        mocked_read.return_value = {'metrics': {}, 'performance_warnings': []}
        mocked_normalize.return_value = unchanged
        first = check(programme)
        second = check(programme)
        self.assertFalse(first['has_changes'])
        self.assertFalse(second['has_changes'])
        self.assertGreater(second['record_counts']['unchanged'], 0)
        programme.refresh_from_db()
        self.assertEqual(programme.revision, original_revision)
        self.assertEqual(module.revisions.count(), 1)

        changed = deepcopy(unchanged)
        changed['cohorts'][0]['epa_period'] = 5
        changed['cohorts'][0]['apprenticeship_end_date'] = '2028-06-30'
        changed['fingerprint'] = 'b' * 64
        mocked_normalize.return_value = changed
        pending = check(programme)
        self.assertEqual(pending['record_counts']['modified'], 1)
        self.assertEqual(pending['changes'][0]['display_name'], 'Feb 2027')
        self.assertIsNone(pending['changes'][0]['existing_values']['epa_period'])
        self.assertEqual(pending['changes'][0]['incoming_values']['epa_period'], 5)
        cohort.refresh_from_db()
        self.assertIsNone(cohort.epa_period)
        keys = [item['key'] for item in pending['changes']]
        result = approve(
            programme, changed['fingerprint'], keys, '41', programme.revision)
        self.assertEqual(result['applied'], 1)
        cohort.refresh_from_db()
        self.assertEqual(cohort.epa_period, 5)
        self.assertEqual(cohort.apprenticeship_end_date, date(2028, 6, 30))
        programme.refresh_from_db()
        self.assertEqual((programme.total_cost, programme.epa_cost, programme.funding_band_maximum, programme.epao), original_pricing)
        module.refresh_from_db()
        self.assertEqual((module.reviews, module.books), original_counts)
        self.assertEqual(CatalogDelivery.objects.get().module_revision_id, original_pin)
        self.assertEqual(module.revisions.count(), 1)
        self.assertFalse(check(programme)['has_changes'])
        self.assertEqual((CatalogProgramme.objects.count(), CatalogCohort.objects.count(), CatalogModule.objects.count()), (1, 1, 1))

    @patch('programme_suitability.catalog_sync.check_updates')
    def test_failure_retries_without_archiving_and_lease_blocks_overlap(self, mocked_check):
        programme = self.imported()
        setting = configure(programme, enabled=True, interval_value=15, interval_unit='minutes', mode='approval')
        with operation(programme):
            with self.assertRaises(CatalogLmsError):
                check(programme)
        mocked_check.side_effect = CatalogLmsError('Source unavailable', 'lms_unavailable', 503)
        with self.assertRaises(CatalogLmsError):
            check(programme, kind='automatic')
        setting.refresh_from_db()
        self.assertEqual(setting.status, 'error')
        self.assertGreater(setting.next_sync_at, timezone.now())
        self.assertEqual(CatalogCohort.objects.filter(archived_at__isnull=True).count(), 1)
        self.assertEqual(CatalogLmsSyncRun.objects.filter(status='error').count(), 1)

    @patch('programme_suitability.catalog_sync.check')
    def test_due_schedule_respects_disable_and_mode(self, mocked_check):
        programme = self.imported()
        setting = get_setting(programme)
        due()
        mocked_check.assert_not_called()
        configure(programme, enabled=True, interval_value=1, interval_unit='days', mode='safe_auto')
        CatalogLmsSyncSetting.objects.filter(pk=setting.pk).update(next_sync_at=timezone.now() - timedelta(minutes=1))
        due()
        mocked_check.assert_called_once_with(programme, kind='automatic', apply_safe=True)
        configure(programme, enabled=False, interval_value=1, interval_unit='days', mode='approval')
        due()
        self.assertEqual(mocked_check.call_count, 1)

    @patch('programme_suitability.catalog_lms.normalize_snapshot')
    @patch('programme_suitability.catalog_lms.read_catalogue_snapshot')
    def test_safe_automatic_addition_is_idempotent(self, mocked_read, mocked_normalize):
        programme = self.imported()
        changed = deepcopy(snapshot())
        extra = deepcopy(changed['ksbs'][0])
        extra.update({'id': 'new-ksb', 'code': 'B2', 'description': 'Second behaviour'})
        changed['ksbs'].append(extra)
        changed['fingerprint'] = 'c' * 64
        mocked_read.return_value = {'metrics': {}, 'performance_warnings': []}
        mocked_normalize.return_value = changed
        self.assertEqual(check(programme, kind='automatic', apply_safe=True)['record_counts']['new'], 0)
        self.assertEqual(CatalogKsb.objects.filter(programme=programme).count(), 2)
        self.assertEqual(check(programme, kind='automatic', apply_safe=True)['record_counts']['new'], 0)
        self.assertEqual(CatalogKsb.objects.filter(programme=programme).count(), 2)
        self.assertEqual(CatalogLmsSyncRun.objects.filter(applied=1).count(), 1)

    @patch('programme_suitability.catalog_lms.normalize_snapshot')
    @patch('programme_suitability.catalog_lms.read_catalogue_snapshot')
    def test_automatic_modes_apply_safe_metadata_but_hold_epa_for_approval(self, mocked_read, mocked_normalize):
        programme = self.imported()
        cohort = CatalogCohort.objects.get(programme=programme)
        group = CatalogGroup.objects.get(cohort__programme=programme)
        original_revision = programme.revision
        original_pricing = (programme.total_cost, programme.epa_cost, programme.funding_band_maximum, programme.epao)
        original_pin = CatalogDelivery.objects.get().module_revision_id
        changed = deepcopy(snapshot())
        changed['groups'][0]['name'] = 'Updated Group'
        changed['cohorts'][0]['epa_period'] = None
        changed['fingerprint'] = 'e' * 64
        mocked_read.return_value = {'metrics': {}, 'performance_warnings': []}
        mocked_normalize.return_value = changed

        setting = configure(programme, enabled=True, interval_value=15, interval_unit='minutes', mode='approval')
        CatalogLmsSyncSetting.objects.filter(pk=setting.pk).update(next_sync_at=timezone.now() - timedelta(minutes=1))
        due()
        cohort.refresh_from_db()
        group.refresh_from_db()
        setting.refresh_from_db()
        self.assertEqual(cohort.epa_period, 5)
        self.assertEqual(group.name, 'Group 1')
        self.assertEqual(setting.pending_changes, 2)
        self.assertEqual(setting.status, 'pending_approval')
        self.assertEqual(CatalogLmsSyncRun.objects.filter(kind='automatic', applied=0).count(), 1)

        configure(programme, enabled=True, interval_value=15, interval_unit='minutes', mode='safe_auto')
        CatalogLmsSyncSetting.objects.filter(pk=setting.pk).update(next_sync_at=timezone.now() - timedelta(minutes=1))
        due()
        cohort.refresh_from_db()
        group.refresh_from_db()
        setting.refresh_from_db()
        programme.refresh_from_db()
        self.assertEqual(group.name, 'Updated Group')
        self.assertEqual(cohort.epa_period, 5)
        self.assertEqual(setting.pending_changes, 1)
        self.assertEqual(setting.status, 'pending_approval')
        self.assertEqual(CatalogLmsSyncRun.objects.filter(kind='automatic', applied=1).count(), 1)
        self.assertEqual((programme.total_cost, programme.epa_cost, programme.funding_band_maximum, programme.epao), original_pricing)
        self.assertEqual(CatalogDelivery.objects.get().module_revision_id, original_pin)
        self.assertEqual(CatalogModule.objects.get(programme=programme).revisions.count(), 1)
        self.assertEqual(programme.revision, original_revision + 1)

        pending = check(programme)
        self.assertEqual(pending['record_counts']['modified'], 1)
        self.assertEqual(pending['changes'][0]['entity_type'], 'cohort')
        approve(programme, changed['fingerprint'], [pending['changes'][0]['key']], '41', programme.revision)
        cohort.refresh_from_db()
        self.assertIsNone(cohort.epa_period)
        self.assertFalse(check(programme)['has_changes'])

    @patch('programme_suitability.catalog_lms.normalize_snapshot')
    @patch('programme_suitability.catalog_lms.read_catalogue_snapshot')
    def test_hour_change_creates_one_immutable_revision_after_approval(self, mocked_read, mocked_normalize):
        programme = self.imported()
        module = CatalogModule.objects.get(programme=programme)
        original_revision = module.revisions.first()
        changed = deepcopy(snapshot())
        hours = changed['modules'][0]['source_curriculum']
        hours['weeks'][1]['components'][0]['planned_otj_hours'] = '3.50'
        hours['weeks'][1]['planned_otj_hours'] = '3.50'
        hours['planned_otj_hours'] = '3.50'
        changed['fingerprint'] = 'd' * 64
        mocked_read.return_value = {'metrics': {}, 'performance_warnings': []}
        mocked_normalize.return_value = changed
        pending = check(programme)
        self.assertEqual(pending['record_counts']['modified'], 1)
        self.assertEqual(module.revisions.count(), 1)
        keys = [item['key'] for item in pending['changes']]
        approve(programme, changed['fingerprint'], keys, '41', programme.revision)
        module.refresh_from_db()
        self.assertEqual(module.revisions.count(), 2)
        self.assertEqual(module.revisions.first().source_curriculum['planned_otj_hours'], '3.50')
        self.assertEqual(original_revision.source_curriculum['planned_otj_hours'], '2.50')
        self.assertFalse(check(programme)['has_changes'])
        self.assertEqual(module.revisions.count(), 2)

    @override_settings(ROOT_URLCONF='enrollment_service.urls')
    def test_only_administrator_can_enable_safe_auto_and_interval_is_validated(self):
        programme = self.imported()
        staff = StaffUser.objects.create(id=889, username='Sync Staff', access='enrolment')
        account = LoginAccount.objects.create(id=889, subject_type='staff', subject_id=staff.pk,
                                              role='staff', email='sync-staff@example.test', is_active=True)
        client = Client(enforce_csrf_checks=True)
        client.cookies[COOKIE_NAME] = issue_session(account)[0]
        csrf = client.get('/learner_api/enrollment-csrf/').json()['csrfToken']
        url = f'/enrolment_api/programme-structure/catalog/programmes/{programme.pk}/lms/sync-settings/'
        payload = {'enabled': True, 'interval_value': 1, 'interval_unit': 'days', 'mode': 'safe_auto'}
        response = client.patch(url, payload, content_type='application/json', HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(response.status_code, 403)
        staff.access = 'super-admin'
        staff.save(update_fields=['access'])
        account.role = 'admin'
        account.save(update_fields=['role'])
        client.cookies[COOKIE_NAME] = issue_session(account)[0]
        response = client.patch(url, payload | {'interval_value': 1, 'interval_unit': 'minutes'},
                                content_type='application/json', HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(response.status_code, 400, response.content[:500])
        response = client.patch(url, payload, content_type='application/json', HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(response.status_code, 200, response.content[:500])
        self.assertTrue(response.json()['enabled'])
        self.assertEqual(response.json()['mode'], 'safe_auto')
        self.assertIsNotNone(response.json()['next_sync_at'])
        CatalogLmsSyncRun.objects.create(programme=programme, kind='approval', status='success', applied=1)
        response = client.get(url)
        self.assertIsNotNone(response.json()['last_applied_at'])
        self.assertIsNone(response.json()['last_success_at'])
