"""Database-free equivalence checks for the live ILR management ledger."""
import copy
import json
import uuid
from contextlib import ExitStack
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from . import phase7_batch
from . import phase4b_service
from .phase4b_service import _batch_preview_from_rows
from .phase5_qa import _evaluate, qa_state, _validation_digest
from .reconciliation import _approved_rpl_hours


def obj(**values):
    return SimpleNamespace(**values)


class ManagementListEquivalenceTests(SimpleTestCase):
    def setUp(self):
        provider_id = uuid.uuid4()
        self.provider = obj(id=provider_id, pk=provider_id, ukprn=12345678, legal_name='Synthetic Provider')
        self.rows = [dict(id=index, username=f'Learner {index}', reference_number=f'REF-{index}',
                          programme='Programme A' if index % 2 else 'Programme B',
                          cohort='Autumn' if index < 6 else 'Spring',
                          programme_status='' if index == 10 else 'Active' if index % 2 else 'Onboarding',
                          _aptem_programme_status='Withdrawn' if index == 3 else '')
                     for index in range(1, 11)]
        self.profiles = [obj(id=uuid.uuid4(), learner_id=index,
                             provider_id=self.provider.id, provider=self.provider,
                             collection_year='2026-27') for index in range(1, 9)]
        for profile in self.profiles:
            profile.pk = profile.id
        self.profile_by_id = {row.learner_id: row for row in self.profiles}
        self.statuses = {1: ('qa_verified', {'error': 0, 'review_required': 0}),
                         2: ('blocking_validation_errors', {'error': 2, 'review_required': 0}),
                         3: ('review_required', {'error': 0, 'review_required': 1}),
                         4: ('included_in_diagnostic_batch', {'error': 0, 'review_required': 0}),
                         5: ('exclusion_requested', {'error': 0, 'review_required': 0}),
                         6: ('stale_revision', {'error': 1, 'review_required': 0}),
                         7: ('locally_validated', {'error': 0, 'review_required': 0}),
                         8: ('incomplete_records', None),
                         9: ('reporting_not_started', None),
                         10: ('historical_reconciliation_required', None)}
        self.history = [obj(id=uuid.uuid4(), collection_year='2026-27', return_period='R01',
                            export_type='diagnostic_filtered', created_at=datetime(2026, 9, 1,
                            tzinfo=timezone.utc), created_by='synthetic', reason='test',
                            scope_sha256='hash') for _ in range(2)]

    def legacy_expected(self, *, search='', programme='', cohort='', programme_status='', reporting_status='', page=1,
                        page_size=20):
        enriched = []
        for row in copy.deepcopy(self.rows):
            aptem_status = row.pop('_aptem_programme_status')
            row['programme_status'] = 'Withdrawn' if aptem_status == 'Withdrawn' else row['programme_status'] or 'Fresh user'
            profile = self.profile_by_id.get(row['id'])
            status, validation = self.statuses[row['id']]
            enriched.append({**row, 'profile_id': str(profile.id) if profile else None,
                             'status': status, 'validation': validation, 'ready': row['id'] in {1, 7},
                             'candidate': {'id': str(profile.id)} if profile else None,
                             'issues': ([f'Issue {row["id"]}'] if profile else
                                        ['Create a reporting profile.'] if row['id'] == 9 else
                                        ['Historical Aptem identity requires reconciliation.'])})

        def summary(items):
            counts = {}
            for item in items:
                counts[item['status']] = counts.get(item['status'], 0) + 1
            return {'total': len(items), 'locally_eligible': sum(item['ready'] for item in items),
                'validation_errors': sum((item['validation'] or {}).get('error', 0) for item in items),
                'incomplete': sum(item['status'] in {'reporting_not_started', 'incomplete_records'}
                                  for item in items), 'status_counts': counts}

        provider_summary = summary(enriched)
        filtered = [item for item in enriched if
                    (not search or search.casefold() in item['username'].casefold() or
                     search.casefold() in item['reference_number'].casefold()) and
                    (not programme or programme.casefold() in item['programme'].casefold()) and
                    (not cohort or cohort.casefold() in item['cohort'].casefold()) and
                    (not programme_status or programme_status.casefold() == item['programme_status'].casefold()) and
                    (not reporting_status or reporting_status == item['status'])]
        size = min(max(int(page_size), 1), 100)
        pages = max(1, (len(filtered) + size - 1) // size)
        page = max(1, min(int(page), pages))
        return {'learners': filtered[(page - 1) * size:page * size],
                'summary': {'provider': provider_summary, 'filtered': summary(filtered)},
                'counts': provider_summary['status_counts'], 'total': len(filtered),
                'pages': pages, 'page': page,
                'options': {'programmes': ['Programme A', 'Programme B'],
                            'cohorts': ['Autumn', 'Spring'],
                            'programme_statuses': ['Active', 'Fresh user', 'Onboarding', 'Withdrawn']}}

    def run_list(self, approved_providers=None, config_available=True, batch_reads=None, **filters):
        mocks = {name: MagicMock() for name in (
            'IlrProviderIdentity', 'IlrLearnerEpisode', 'EnrolmentUser',
            'IlrLearnerReportingProfile', 'IlrLearnerReference', 'IlrBatch',
            'IlrXmlArtifact', 'IlrBatchMembership')}
        with ExitStack() as stack:
            for name, value in mocks.items():
                stack.enter_context(patch.object(phase7_batch, name, value))
            stack.enter_context(patch.object(phase7_batch, '_aliases'))
            stack.enter_context(patch.object(phase7_batch, 'with_aptem_status', side_effect=lambda queryset: queryset))
            stack.enter_context(patch.object(phase7_batch, '_management_profile_reads',
                return_value=batch_reads if batch_reads is not None else
                    {profile.id: {} for profile in self.profiles}))
            if batch_reads is not None:
                stack.enter_context(patch.object(phase7_batch, '_period_issues', return_value=[]))
                stack.enter_context(patch.object(phase7_batch, 'batch_identity_issues', return_value=[]))
            state_mock = stack.enter_context(patch.object(phase7_batch, '_profile_state'))

            def state(profile, *, reads=None, summary_only=False):
                status, counts = self.statuses[profile.learner_id]
                candidate = {'id': str(profile.id)}
                validation = ({'counts': counts} if summary_only else
                              {'counts': counts, 'issues': []}) if counts else None
                return status, {'candidate': candidate, 'validation': validation,
                                'diagnostic_export_eligible': profile.learner_id in {1, 7}}, (
                    [] if summary_only else [f'Issue {profile.learner_id}'])
            state_mock.side_effect = state
            mocks['IlrProviderIdentity'].objects.filter.return_value.order_by.return_value.__getitem__.return_value = (
                [self.provider] if approved_providers is None else approved_providers)
            stack.enter_context(patch.object(phase7_batch, '_approved_config',
                return_value=obj(id=uuid.uuid4()) if config_available else None,
                side_effect=None if config_available else ValueError('No approved configuration')))
            mocks['IlrLearnerEpisode'].objects.filter.return_value.select_related.return_value.order_by.return_value = []
            mocks['EnrolmentUser'].all_learners.using.return_value.filter.return_value.order_by.return_value.values.return_value = copy.deepcopy(self.rows)
            mocks['IlrLearnerReportingProfile'].objects.filter.return_value.select_related.return_value = self.profiles
            mocks['IlrLearnerReference'].objects.filter.return_value.values_list.return_value = [9]
            mocks['IlrBatch'].objects.filter.return_value.order_by.return_value.__getitem__.return_value = self.history
            mocks['IlrXmlArtifact'].objects.filter.return_value = [obj(batch_id=self.history[0].id,
                artifact_sha256='artifact', filename='synthetic.xml')]
            mocks['IlrBatchMembership'].objects.filter.return_value.values.return_value.annotate.return_value = [
                {'batch_id': self.history[0].id, 'total': 3}]
            result = phase7_batch.management_list(year='2026-27', **filters)
            full = [call.args[0].learner_id for call in state_mock.call_args_list
                    if not call.kwargs.get('summary_only')]
            return result, full

    def test_mixed_status_filters_and_page_boundaries_match_previous_list(self):
        for filters in ({'page': 2, 'page_size': 3},
                        {'reporting_status': 'qa_verified', 'page': 2, 'page_size': 1},
                        {'reporting_status': 'blocking_validation_errors'},
                        {'reporting_status': 'historical_reconciliation_required'},
                        {'programme': 'programme b', 'cohort': 'SPRING'},
                        {'programme_status': 'Onboarding'},
                        {'programme_status': 'Fresh user'},
                        {'programme_status': 'Withdrawn', 'reporting_status': 'review_required'},
                        {'search': 'ref-7'}, {'page': 99, 'page_size': 3},
                        {'page_size': 1, 'reporting_status': 'stale_revision'}):
            with self.subTest(filters=filters):
                result, full = self.run_list(**filters)
                expected = self.legacy_expected(**filters)
                for key, value in expected.items():
                    self.assertEqual(result[key], value, key)
                self.assertEqual(full, [row['id'] for row in expected['learners']
                                        if row['profile_id']])
                self.assertEqual([row['learner_count'] for row in result['history']], [3, 0])
                self.assertEqual([row['filename'] for row in result['history']], ['synthetic.xml', None])

    def test_missing_provider_does_not_hide_existing_or_unstarted_learners(self):
        result, full = self.run_list(approved_providers=[], page=2, page_size=3)
        self.assertIsNone(result['providers'])
        self.assertEqual(result['reporting_setup'], 'provider_missing')
        self.assertEqual(result['summary']['provider']['total'], 10)
        self.assertEqual(result['total'], 10)
        self.assertEqual([row['id'] for row in result['learners']], [4, 5, 6])
        self.assertEqual(full, [4, 5, 6])

    def test_ambiguous_provider_does_not_select_the_first_one(self):
        other = obj(id=uuid.uuid4(), ukprn=87654321, legal_name='Other Provider')
        result, _ = self.run_list(approved_providers=[self.provider, other])
        self.assertIsNone(result['providers'])
        self.assertEqual(result['reporting_setup'], 'provider_ambiguous')

    def test_missing_current_config_keeps_existing_reporting_rows_visible(self):
        result, full = self.run_list(config_available=False, page=1, page_size=3)
        self.assertEqual(result['reporting_setup'], 'config_missing')
        self.assertEqual([row['id'] for row in result['learners']], [1, 2, 3])
        self.assertEqual(full, [1, 2, 3])

    def test_batch_filter_uses_export_year_and_global_mode_for_candidate_entries(self):
        reads = {}
        for profile in self.profiles:
            revision = obj(id=uuid.uuid4(), snapshot_sha256='a' * 64)
            reads[profile.id] = {'profile': profile, 'revision': revision,
                'snapshot': {'episodes': [{'aims': [{}]}]},
                'batch_intent': {'items': [{'decision': 'include'}]},
                'latest_decision': None}
        filters = {'programmes': [], 'programme_statuses': [], 'readiness': 'all'}
        result, _ = self.run_list(batch_reads=reads, batch_filters=filters, period='R01')
        self.assertEqual({row['profile_id'] for row in result['entries']},
                         {str(self.profile_by_id[1].id), str(self.profile_by_id[7].id)})
        first = reads[self.profile_by_id[1].id]
        first['latest_decision'] = obj(decision='force', collection_year='2025-26')
        result, _ = self.run_list(batch_reads=reads, batch_filters=filters, period='R01')
        self.assertEqual({row['profile_id'] for row in result['entries']},
                         {str(self.profile_by_id[7].id)})
        first['latest_decision'] = obj(decision='force', collection_year='2026-27')
        result, _ = self.run_list(batch_reads=reads, batch_filters=filters, period='R01')
        self.assertEqual({row['profile_id'] for row in result['entries']},
                         {str(self.profile_by_id[1].id), str(self.profile_by_id[7].id)})
        first['latest_decision'] = obj(decision='exclude', collection_year='2025-26')
        result, _ = self.run_list(batch_reads=reads, batch_filters=filters, period='R01')
        self.assertEqual({row['profile_id'] for row in result['entries']},
                         {str(self.profile_by_id[7].id)})


class QaReadEquivalenceTests(SimpleTestCase):
    def test_batched_hrs4_evaluation_matches_direct_reconciliation_preview(self):
        episode_id, aim_id = str(uuid.uuid4()), str(uuid.uuid4())
        profile = obj(id=uuid.uuid4(), learner_id=41, provider=obj(ukprn=12345678),
                      initial_reference=obj(value='SYN'), collection_year='2026-27')
        snapshot = {'learner': {'uln': '123'}, 'episodes': [{'episode_id': episode_id,
                    'aims': [{'logical_aim_id': aim_id, 'aim_type': '1',
                              'aim_seq_number': 1, 'learn_aim_ref': 'SYN',
                              'hours_records': [{'type': 'HRS', 'code': '4', 'amount': 13}]}]}]}
        config_id = uuid.uuid4()
        revision = obj(id=uuid.uuid4(), number=1, canonical_snapshot=json.dumps(snapshot),
                       provider_config_id=config_id, source_digest='source',
                       snapshot_sha256='snapshot', schema_release='pin')
        base = {'ready_for_qa': True, 'counts': {'error': 0, 'review_required': 0},
                'issues': []}
        intent = {'blocked': False, 'items': []}
        with patch('ilr_reporting.phase5_qa._source_projection',
                   return_value=({'uln': '123'}, 'source')), \
             patch('ilr_reporting.phase5_qa._approved_config',
                   return_value=obj(id=config_id)), \
             patch('ilr_reporting.phase5_qa._release_pins',
                   return_value={'schema_release': 'pin'}), \
             patch('ilr_reporting.phase5_qa.IlrCorrectionDraft') as drafts, \
             patch('ilr_reporting.phase5_qa.batch_preview', return_value=intent), \
             patch('ilr_reporting.reconciliation.preview', return_value={
                 'candidates': [{'code': '4', 'source': 'approved_rpl_report',
                                 'proposed': 13}]}) as preview, \
             patch('ilr_reporting.phase5_qa.validate_reporting_snapshot',
                   side_effect=lambda *args, **kwargs: copy.deepcopy(base)):
            drafts.objects.filter.return_value.exists.return_value = False
            direct = _evaluate(profile, revision)
            batched = _evaluate(profile, revision, source_pair=({'uln': '123'}, 'source'),
                config_current=True, release_fields={'schema_release': 'pin'},
                open_draft=False, batch_intent=intent, snapshot=snapshot,
                rpl_hours_proposals={(episode_id, aim_id): 13})
        self.assertEqual(direct, batched)
        preview.assert_called_once()

    def test_batch_reads_choose_current_revision_and_its_historical_audit(self):
        provider = obj(id=uuid.uuid4())
        profiles = {number: obj(id=uuid.uuid4(), learner_id=number,
                                provider_id=provider.id, provider=provider)
                    for number in (11, 22)}
        revisions = [obj(id=uuid.uuid4(), profile_id=profile.id, number=2,
                         canonical_snapshot='{"episodes":[]}', provider_config_id=uuid.uuid4())
                     for profile in profiles.values()]
        old_validation = obj(profile_id=profiles[11].id,
                             metadata={'candidate_id': str(uuid.uuid4())})
        current_validation = obj(profile_id=profiles[11].id,
                                 metadata={'candidate_id': str(revisions[0].id)})
        qa = obj(revision_id=revisions[0].id)
        older_decision = obj(profile_id=profiles[11].id, episode_id=None, aim_id=None,
                             decision='include')
        newest_decision = obj(profile_id=profiles[11].id, episode_id=None, aim_id=None,
                              decision='exclude')
        models = {name: MagicMock() for name in ('IlrReportingRevision',
            'IlrReportingAuditEvent', 'IlrCorrectionDraft', 'IlrBatchMembership',
            'IlrBatchDecision', 'IlrLogicalAim')}
        with ExitStack() as stack:
            for name, model in models.items():
                stack.enter_context(patch.object(phase7_batch, name, model))
            stack.enter_context(patch.object(phase7_batch, 'OuterRef', side_effect=lambda value: value))
            stack.enter_context(patch.object(phase7_batch, 'Subquery', side_effect=lambda value: value))
            stack.enter_context(patch.object(phase7_batch, '_management_rpl_hours', return_value={}))
            stack.enter_context(patch.object(phase7_batch, '_global_batch_decisions',
                return_value={11: newest_decision}))
            sources = stack.enter_context(patch.object(phase7_batch,
                '_source_projection_inputs', return_value={11: {}, 22: {}}))
            projection = stack.enter_context(patch.object(phase7_batch,
                '_source_projection', return_value=({'uln': ''}, 'digest')))
            config = stack.enter_context(patch.object(phase7_batch, '_approved_config',
                return_value=obj(id=revisions[0].provider_config_id)))
            pins = stack.enter_context(patch.object(phase7_batch, '_release_pins',
                return_value={'schema_release': 'pin'}))
            stack.enter_context(patch.object(phase7_batch, '_batch_preview_from_rows',
                return_value={'blocked': False, 'items': []}))
            inner, outer = MagicMock(), MagicMock()
            inner.order_by.return_value.values.return_value.__getitem__.return_value = 'latest'
            outer.select_related.return_value = revisions
            models['IlrReportingRevision'].objects.filter.side_effect = [inner, outer]
            validations, qa_query = MagicMock(), [qa]
            validations.order_by.return_value = [old_validation, current_validation]
            models['IlrReportingAuditEvent'].objects.filter.side_effect = [validations, qa_query]
            models['IlrCorrectionDraft'].objects.filter.return_value.values_list.return_value = [profiles[22].id]
            models['IlrBatchMembership'].objects.filter.return_value.values_list.return_value = [
                (profiles[11].id, revisions[0].id)]
            models['IlrBatchDecision'].objects.filter.return_value.order_by.return_value = [
                older_decision, newest_decision]
            models['IlrLogicalAim'].objects.filter.return_value.select_related.return_value = []
            reads = phase7_batch._management_profile_reads('2026-27', profiles)
        self.assertIs(reads[profiles[11].id]['validated'], current_validation)
        self.assertIs(reads[profiles[11].id]['qa'], qa)
        self.assertTrue(reads[profiles[11].id]['included'])
        self.assertIs(reads[profiles[11].id]['latest_decision'], newest_decision)
        self.assertTrue(reads[profiles[22].id]['open_draft'])
        self.assertFalse(reads[profiles[22].id]['config_current'])
        sources.assert_called_once()
        self.assertEqual(projection.call_count, 2)
        config.assert_called_once()
        pins.assert_called_once()

    def test_current_and_historical_validation_results_keep_status_and_gate(self):
        profile = obj(id=uuid.uuid4(), learner_id=1, provider=obj(ukprn=12345678),
                      initial_reference=obj(value='SYN'), collection_year='2026-27')
        revision = obj(id=uuid.uuid4(), number=2, snapshot_sha256='snapshot',
                       source_digest='source', provider_config_id=uuid.uuid4(),
                       provider_config=obj(reporting_scope={'human_qa_required': True}),
                       schema_release='pin')
        current = {'ready_for_qa': True, 'counts': {'error': 0, 'review_required': 0},
                   'issues': []}
        digest = _validation_digest(current)
        for event_digest, qa_digest, expected in ((digest, digest, 'qa_verified'),
                                                   ('old', digest, 'qa_verified'),
                                                   (digest, 'old', 'qa_stale')):
            with self.subTest(event_digest=event_digest, qa_digest=qa_digest):
                validated = obj(metadata={'result': copy.deepcopy(current),
                                          'validation_digest': event_digest})
                qa = obj(event_type='qa_verified', metadata={'validation_digest': qa_digest},
                         actor='reviewer', reason='synthetic', occurred_at=datetime(2026, 9, 1,
                         tzinfo=timezone.utc))
                reads = {'profile': profile, 'revision': revision, 'validated': validated,
                         'qa': qa, 'source_pair': ({}, 'source'), 'config_current': True,
                         'release_fields': {'schema_release': 'pin'}, 'open_draft': False,
                         'batch_intent': {'items': [], 'blocked': False}}
                with patch('ilr_reporting.phase5_qa._evaluate', return_value=copy.deepcopy(current)) as evaluate:
                    summary = qa_state(profile.id, reads=reads, summary_only=True)
                    full = qa_state(profile.id, reads=reads)
                self.assertEqual(summary['status'], expected)
                self.assertEqual(full['status'], expected)
                self.assertEqual(full['diagnostic_export_eligible'],
                                 event_digest == digest and qa_digest == digest)
                self.assertEqual(evaluate.call_count, 1)

    def test_intent_resolution_preserves_scope_precedence_and_historical_blocker(self):
        episode_id, aim_id = uuid.uuid4(), uuid.uuid4()
        profile = obj(history_state='reconciled', collection_year='2026-27')
        latest = obj(id=uuid.uuid4(), snapshot_sha256='snapshot')
        snapshot = {'episodes': [{'episode_id': str(episode_id), 'aims': [
            {'logical_aim_id': str(aim_id)}]}]}
        decisions = [obj(id=uuid.uuid4(), episode_id=None, aim_id=None, decision='include'),
                     obj(id=uuid.uuid4(), episode_id=episode_id, aim_id=None, decision='include'),
                     obj(id=uuid.uuid4(), episode_id=episode_id, aim_id=aim_id, decision='exclude')]
        registry = {aim_id: obj(base_aim=obj(previously_reported=True))}
        result = _batch_preview_from_rows(profile, latest, decisions, registry, snapshot=snapshot)
        self.assertEqual(result['items'][0]['decision_scope'], 'aim')
        self.assertEqual(result['items'][0]['decision_id'], str(decisions[-1].id))
        self.assertTrue(result['items'][0]['blocked'])
        self.assertTrue(result['blocked'])
        self.assertEqual(result['learner_intent'], 'default')

    def test_batched_rpl_hours_uses_approved_report_and_existing_rounding(self):
        episode_id, aim_id, report_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        profile = obj(id=uuid.uuid4(), learner_id=44)
        snapshot = {'episodes': [{'episode_id': str(episode_id), 'aims': [
            {'logical_aim_id': str(aim_id), 'aim_type': '1', 'hours_records': [
                {'type': 'HRS', 'code': '4', 'amount': 13}]}]}]}
        approval = {'status': 'approved', 'reportId': str(report_id),
                    'reportVersion': 3, 'planHash': 'plan-hash'}
        report = {'id': report_id, 'status': 'finalised', 'report_version': 3,
                  'source_versions': {'planApplication': {'planHash': 'plan-hash'}}}
        source = {44: {'assessment': {'id': 9, 'review': {'trainingPlanApproval': approval}},
                       'reports': [report], 'reductions': [
                           {'report_id': report_id, 'reduced_hours': Decimal('12.50')} ]}}
        episodes = [{'id': episode_id, 'learner_id': 44, 'source_assessment_id': 9}]
        aims = [{'id': aim_id, 'episode_id': episode_id, 'aim_type': '1',
                 'funding_model': '36', 'programme_type': '25'}]
        with patch.object(phase7_batch.IlrLearnerEpisode.objects, 'filter') as episode_filter, \
             patch.object(phase7_batch.IlrLearningDelivery.objects, 'filter') as aim_filter, \
             patch.object(phase7_batch.Assessment.objects, 'filter') as assessment_filter:
            episode_filter.return_value.values.return_value = episodes
            aim_filter.return_value.values.return_value = aims
            assessment_filter.return_value.values.return_value = [
                {'id': 9, 'learner_id': 44, 'review': {'trainingPlanApproval': approval}}]
            result = phase7_batch._management_rpl_hours({44: profile}, {profile.id: snapshot}, source)
        self.assertEqual(result[44][(str(episode_id), str(aim_id))], 13)
        self.assertEqual(_approved_rpl_hours(approval, report, [Decimal('12.50')]), 13)
        self.assertIsNone(_approved_rpl_hours({**approval, 'planHash': 'old'}, report,
                                              [Decimal('12.50')]))


class SourceProjectionEquivalenceTests(SimpleTestCase):
    def test_batched_empty_evidence_has_same_projection_and_digest_as_direct_reads(self):
        learner = obj(id=71, uuid=uuid.uuid4(), reference_number='SYN-71',
                      learner_type='apprenticeship', legal_sex='female', date_of_birth=None,
                      current_postcode='AB1 2CD', national_insurance_number='',
                      address_line_1='Example Road', address_line_2='',
                      address_line_3='', address_line_4='', phone_number='', email='')
        prepared = {'learner': learner, 'details': None, 'personal': None,
                    'extended': None, 'plr': None, 'programme_start': None,
                    'assessment': None, 'reports': [], 'reductions': [],
                    'signatures': [], 'documents': {
                        'signed_ilr_document': [], 'signed_agreement': [],
                        'signed_training_plan': []}}
        names = ('WizardIlrLearnerDetails', 'WizardPersonalDetails', 'ExtendedIlr',
                 'WizardPlr', 'IlrLearningDelivery', 'Assessment',
                 'SuitabilityRplReport', 'SuitabilityRplReduction',
                 'SuitabilityRplDocumentSignature', 'IlrDocument',
                 'ApprenticeshipAgreement', 'TrainingPlanDocument')
        mocks = {name: MagicMock() for name in names}
        with ExitStack() as stack:
            for name, value in mocks.items():
                stack.enter_context(patch.object(phase4b_service, name, value))
            stack.enter_context(patch.object(phase4b_service, '_aliases'))
            stack.enter_context(patch.object(phase4b_service, '_table_exists', return_value=True))
            stack.enter_context(patch.object(phase4b_service, '_learner', return_value=learner))
            for name in ('WizardIlrLearnerDetails', 'WizardPersonalDetails', 'ExtendedIlr', 'WizardPlr'):
                qs = mocks[name].objects.using.return_value.filter.return_value
                qs.first.return_value = None
                qs.order_by.return_value.first.return_value = None
            mocks['IlrLearningDelivery'].objects.filter.return_value.order_by.return_value.values_list.return_value.first.return_value = None
            mocks['Assessment'].objects.filter.return_value.values.return_value.first.return_value = None
            for name in ('SuitabilityRplReport', 'SuitabilityRplReduction',
                         'SuitabilityRplDocumentSignature'):
                mocks[name].objects.filter.return_value.order_by.return_value.values.return_value = []
            for name in ('IlrDocument', 'ApprenticeshipAgreement', 'TrainingPlanDocument'):
                mocks[name].objects.using.return_value.filter.return_value.order_by.return_value.values.return_value = []
            direct = phase4b_service._source_projection(71)
            batched = phase4b_service._source_projection(71, prepared=prepared)
        self.assertEqual(batched, direct)
