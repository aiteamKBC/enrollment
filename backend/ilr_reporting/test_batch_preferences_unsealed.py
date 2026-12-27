"""Batch preferences are audited independently of immutable export candidates."""
import inspect
import json
import uuid
from contextlib import nullcontext
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import RequestFactory, SimpleTestCase

from .phase4b_service import batch_preview
from .phase4b_views import learner_batch_decision


class UnsealedBatchPreferenceTests(SimpleTestCase):
    def test_missing_profile_previews_normal_batch_without_creating_records(self):
        request = RequestFactory().get('/batch-decisions/')
        learner = MagicMock()
        learner.using.return_value.filter.return_value.exists.return_value = True
        with patch('ilr_reporting.phase4b_views._gate', return_value=None), \
             patch('ilr_reporting.phase4b_views.EnrolmentUser.all_learners', learner), \
             patch('ilr_reporting.phase4b_views.IlrLearnerReportingProfile.objects.filter') as profiles, \
             patch('ilr_reporting.phase4b_views.global_batch_decision', return_value=None), \
             patch('ilr_reporting.phase4b_views.create_profile') as create:
            profiles.return_value.first.return_value = None
            response = inspect.unwrap(learner_batch_decision)(request, 42, '2026-27')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)['learner_intent'], 'default')
        create.assert_not_called()

    def test_missing_current_year_profile_restores_global_exclusion_without_writes(self):
        request = RequestFactory().get('/batch-decisions/')
        learner = MagicMock()
        learner.using.return_value.filter.return_value.exists.return_value = True
        saved = SimpleNamespace(decision='exclude', collection_year='2025-26')
        with patch('ilr_reporting.phase4b_views._gate', return_value=None), \
             patch('ilr_reporting.phase4b_views.EnrolmentUser.all_learners', learner), \
             patch('ilr_reporting.phase4b_views.IlrLearnerReportingProfile.objects.filter') as profiles, \
             patch('ilr_reporting.phase4b_views.global_batch_decision', return_value=saved), \
             patch('ilr_reporting.phase4b_views.create_profile') as create:
            profiles.return_value.first.return_value = None
            response = inspect.unwrap(learner_batch_decision)(request, 42, '2026-27')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)['learner_intent'], 'exclude')
        create.assert_not_called()

    def test_preview_restores_unsealed_learner_decision(self):
        profile = SimpleNamespace(id=uuid.uuid4(), learner_id=42, collection_year='2026-27', history_state='new_confirmed')
        decisions = [SimpleNamespace(episode_id=None, aim_id=None, decision='force', collection_year='2026-27')]
        with patch('ilr_reporting.phase4b_service._profile', return_value=profile), \
             patch('ilr_reporting.phase4b_service.IlrReportingRevision.objects.filter') as revisions, \
             patch('ilr_reporting.phase4b_service.IlrBatchDecision.objects.filter') as saved, \
             patch('ilr_reporting.phase4b_service.global_batch_decision', return_value=decisions[0]):
            revisions.return_value.order_by.return_value.first.return_value = None
            saved.return_value.order_by.return_value = decisions
            result = batch_preview(profile.id)
        self.assertEqual(result['learner_intent'], 'force')
        self.assertEqual(result['items'], [])
        self.assertIsNone(result['candidate_id'])
        self.assertEqual(result['collection_year'], '2026-27')

    def test_first_batch_decision_reuses_profile_creation_and_audit_path(self):
        key = uuid.uuid4()
        provider = uuid.uuid4()
        profile = SimpleNamespace(id=uuid.uuid4())
        request = RequestFactory().post('/batch-decisions/', data=json.dumps({
            'request_key': str(key), 'episode_id': None, 'aim_id': None,
            'decision': 'exclude', 'reason': 'Synthetic Admin choice',
        }), content_type='application/json')
        request.user = SimpleNamespace(is_authenticated=True, is_superuser=True)
        learner = MagicMock()
        learner.using.return_value.filter.return_value.exists.return_value = True
        with patch('ilr_reporting.phase4b_views._gate', return_value=None), \
             patch('ilr_reporting.phase4b_views.EnrolmentUser.all_learners', learner), \
             patch('ilr_reporting.phase4b_views.IlrLearnerReportingProfile.objects.filter') as profiles, \
             patch('ilr_reporting.phase4b_views.IlrLearnerEpisode.objects.filter') as episodes, \
             patch('ilr_reporting.phase4b_views.IlrProviderIdentity.objects.filter') as providers, \
             patch('ilr_reporting.phase4b_views._approved_sources', return_value={'start': date(2026, 12, 30)}), \
             patch('ilr_reporting.phase4b_views.create_profile', return_value=profile) as create, \
             patch('ilr_reporting.phase4b_views.decide_batch', return_value=SimpleNamespace(id=uuid.uuid4(), decision='exclude')) as decide, \
             patch('ilr_reporting.phase4b_views._actor', return_value='synthetic-admin'), \
             patch('ilr_reporting.phase4b_views.transaction.atomic', return_value=nullcontext()):
            profiles.return_value.first.return_value = None
            episodes.return_value.exists.return_value = True
            providers.return_value.values_list.return_value.first.return_value = provider
            response = inspect.unwrap(learner_batch_decision)(request, 42, '2026-27')
        self.assertEqual(response.status_code, 201)
        create.assert_called_once_with(42, provider_id=provider, year='2026-27',
            reporting_date='2026-12-30', actor='synthetic-admin',
            reason='Synthetic Admin choice', request_key=key)
        decide.assert_called_once_with(profile.id, episode_id=None, aim_id=None,
            decision='exclude', reason='Synthetic Admin choice',
            request_key=key, actor='synthetic-admin')

    def test_missing_approved_sources_cannot_create_profile(self):
        request = RequestFactory().post('/batch-decisions/', data=json.dumps({
            'request_key': str(uuid.uuid4()), 'episode_id': None, 'aim_id': None,
            'decision': 'force', 'reason': 'Synthetic Admin choice',
        }), content_type='application/json')
        request.user = SimpleNamespace(is_authenticated=True, is_superuser=True)
        learner = MagicMock()
        learner.using.return_value.filter.return_value.exists.return_value = True
        with patch('ilr_reporting.phase4b_views._gate', return_value=None), \
             patch('ilr_reporting.phase4b_views.EnrolmentUser.all_learners', learner), \
             patch('ilr_reporting.phase4b_views.IlrLearnerReportingProfile.objects.filter') as profiles, \
             patch('ilr_reporting.phase4b_views._approved_sources', return_value=None), \
             patch('ilr_reporting.phase4b_views.create_profile') as create, \
             patch('ilr_reporting.phase4b_views.transaction.atomic', return_value=nullcontext()):
            profiles.return_value.first.return_value = None
            response = inspect.unwrap(learner_batch_decision)(request, 42, '2026-27')
        self.assertEqual(response.status_code, 409)
        create.assert_not_called()
