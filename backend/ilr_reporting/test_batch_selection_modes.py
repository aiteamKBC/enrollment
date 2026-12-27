"""Exercise the live diagnostic preview and generation selection gates."""
import inspect
import json
import uuid
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from . import phase7_batch
from .phase4b_service import Phase4bError


class BatchSelectionModeTests(SimpleTestCase):
    def setUp(self):
        self.provider = SimpleNamespace(pk=uuid.uuid4(), ukprn=12345678)
        self.profile = SimpleNamespace(id=uuid.uuid4(), learner_id=42,
            provider_id=self.provider.pk, collection_year='2026-27',
            initial_reference=SimpleNamespace(value='SYNTHETIC'))
        self.revision = SimpleNamespace(id=uuid.uuid4(), snapshot_sha256='a' * 64,
            canonical_snapshot=json.dumps({'episodes': [{'aims': [{}]}]}))
        self.entries = [{'profile_id': str(self.profile.id),
            'candidate_id': str(self.revision.id),
            'candidate_sha256': self.revision.snapshot_sha256}]

    def _read(self, decision=None, *, eligible=True):
        gate = {'eligible': eligible, 'blockers': [] if eligible else ['Mandatory validation failed.'],
                'human_qa_required': False, 'validation': {'counts': {'error': int(not eligible)}}}
        return {self.profile.id: {'profile': self.profile, 'revision': self.revision,
            'latest_decision': decision, 'export_gate': gate,
            'snapshot': {'episodes': [{'aims': [{}]}]}}}

    def _mocks(self, stack, reads):
        profile_model = stack.enter_context(patch.object(phase7_batch, 'IlrLearnerReportingProfile'))
        query = profile_model.objects.filter.return_value
        query.select_related.return_value = [self.profile]
        query.values_list.return_value = [self.profile.learner_id]
        query.select_for_update.return_value.order_by.return_value.select_related.return_value = [self.profile]
        provider_model = stack.enter_context(patch.object(phase7_batch, 'IlrProviderIdentity'))
        provider_model.objects.get.return_value = self.provider
        provider_model.objects.select_for_update.return_value.get.return_value = self.provider
        stack.enter_context(patch.object(phase7_batch, '_management_profile_reads', return_value=reads))
        stack.enter_context(patch.object(phase7_batch, 'qa_state', return_value={}))
        stack.enter_context(patch.object(phase7_batch, '_period_issues', return_value=[]))
        stack.enter_context(patch.object(phase7_batch, 'batch_identity_issues', return_value=[]))
        stack.enter_context(patch.object(phase7_batch, '_lock_learners'))
        stack.enter_context(patch.object(phase7_batch, '_aliases'))
        batches = stack.enter_context(patch.object(phase7_batch, 'IlrBatch'))
        batches.objects.filter.return_value.first.return_value = None
        return batches

    def test_latest_learner_wide_mode_is_read_across_reporting_years(self):
        older = SimpleNamespace(decision='force', collection_year='2025-26',
            profile=SimpleNamespace(learner_id=42))
        latest = SimpleNamespace(decision='exclude', collection_year='2026-27',
            profile=SimpleNamespace(learner_id=42))
        with patch.object(phase7_batch, 'IlrBatchDecision') as decisions:
            query = decisions.objects.filter.return_value.select_related.return_value.order_by.return_value
            query.__iter__.return_value = iter([older, latest])
            result = phase7_batch._global_batch_decisions([42])
        self.assertIs(result[42], latest)
        decisions.objects.filter.assert_called_once_with(
            profile__learner_id__in=[42], episode__isnull=True, aim__isnull=True)

    def test_preview_applies_normal_force_year_and_mandatory_validation(self):
        cases = (
            ('normal', None, True, True),
            ('force_matching_year', SimpleNamespace(decision='force', collection_year='2026-27'), True, True),
            ('force_other_year', SimpleNamespace(decision='force', collection_year='2025-26'), True, False),
            ('force_with_validation_error', SimpleNamespace(decision='force', collection_year='2026-27'), False, False),
            ('exclude_other_year', SimpleNamespace(decision='exclude', collection_year='2025-26'), True, False),
        )
        for name, decision, mandatory_valid, expected in cases:
            with self.subTest(name=name), ExitStack() as stack:
                self._mocks(stack, self._read(decision, eligible=mandatory_valid))
                result = phase7_batch.preview_batch(provider_id=self.provider.pk,
                    year='2026-27', period='R01', export_type='diagnostic_filtered',
                    entries=self.entries)
                self.assertEqual(result['eligible'], expected)
                self.assertEqual(result['learners'][0]['eligible'], expected)
                if name == 'exclude_other_year':
                    self.assertIn('excluded from all new batches', ' '.join(result['blockers']))
                if name == 'force_other_year':
                    self.assertIn('another Schema Year', ' '.join(result['blockers']))

    def test_generation_rechecks_exclusion_saved_after_an_earlier_preview(self):
        with ExitStack() as stack:
            reads = self._read()
            batches = self._mocks(stack, reads)
            preview = phase7_batch.preview_batch(provider_id=self.provider.pk,
                year='2026-27', period='R01', export_type='diagnostic_filtered',
                entries=self.entries)
            self.assertTrue(preview['eligible'])
            reads[self.profile.id]['latest_decision'] = SimpleNamespace(
                decision='exclude', collection_year='2025-26')
            with self.assertRaises(Phase4bError) as raised:
                inspect.unwrap(phase7_batch.generate_batch)(provider_id=self.provider.pk,
                    year='2026-27', period='R01', export_type='diagnostic_filtered',
                    entries=self.entries, reason='Synthetic diagnostic run',
                    request_key=uuid.uuid4(), actor='synthetic-admin')
            self.assertEqual(raised.exception.code, 'batch_blocked')
            batches.objects.create.assert_not_called()
    def test_generation_rejects_force_include_for_another_schema_year(self):
        with ExitStack() as stack:
            decision = SimpleNamespace(decision='force', collection_year='2025-26')
            batches = self._mocks(stack, self._read(decision))
            with self.assertRaises(Phase4bError) as raised:
                inspect.unwrap(phase7_batch.generate_batch)(provider_id=self.provider.pk,
                    year='2026-27', period='R01', export_type='diagnostic_filtered',
                    entries=self.entries, reason='Synthetic diagnostic run',
                    request_key=uuid.uuid4(), actor='synthetic-admin')
            self.assertEqual(raised.exception.code, 'batch_blocked')
            batches.objects.create.assert_not_called()
