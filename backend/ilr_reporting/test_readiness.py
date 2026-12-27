"""Readiness presentation and diagnostic selection use the live reporting gates."""
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.test import SimpleTestCase

from .phase4b_service import Phase4bError
from .phase7_batch import _check_filters, _filter_result, _matches_placement, _preview_row
from .readiness import validation_issues


class ReadinessTests(SimpleTestCase):
    def test_missing_contract_agreement_links_to_employment_editor(self):
        snapshot = {'episodes': [], 'employment_records': [{'id': 'employment:2026-09-01'}]}
        finding = {'severity': 'review_required', 'code': 'agreement_evidence',
                   'message': 'Enter the employer Agreement ID.', 'path': 'employment_records',
                   'record_id': 'employment:2026-09-01', 'aim_id': None}
        issues = list(validation_issues(snapshot, [finding]))
        self.assertEqual(issues[0]['action'], 'employment_status')
        self.assertEqual(issues[0]['section'], 'Learner reporting identity')

    def test_groups_existing_blockers_preserving_distinct_records(self):
        aim = {'logical_aim_id': 'a', 'aim_seq_number': 1, 'learn_aim_ref': 'ZPROG001',
               'financial_records': [{'id': 'r1', 'type': 'TNP', 'code': '1', 'amount': None, 'date': ''},
                                     {'id': 'r2', 'type': 'TNP', 'code': '2', 'amount': 0, 'date': ''}],
               'hours_records': [{'code': '3'}], 'fam_records': [{'type': 'ACT', 'code': '2'}]}
        snapshot = {'episodes': [{'aims': [aim]}], 'learner': {'uln': 'invalid'}}

        def finding(path, code, severity='error', **extra):
            return dict(path=path, code=code, severity=severity, aim_id='a', message=code, **extra)

        rows = list(validation_issues(snapshot, [
            finding('financial_records.0', 'incomplete'), finding('financial_records.1', 'incomplete'),
            finding('financial_records', 'source_evidence', 'review_required', record_id='r2'),
            finding('fam_records.ACT', 'new_start_code'), finding('hours_records', 'HRSType_01'),
            finding('learner.uln', 'uln_checksum'), finding('learner.sex', 'sex'),
            finding('financial_records', 'AFinType_10', 'warning')]))
        self.assertEqual(len(rows), 7)
        self.assertIn('Record 1', rows[0]['field'])
        self.assertTrue(rows[0]['field'].endswith('Date, amount'))
        self.assertTrue(rows[1]['field'].endswith('Date'))
        self.assertIn('Record 2', rows[2]['field'])
        self.assertEqual([row['status'] for row in rows],
                         ['Missing', 'Missing', 'Not confirmed', 'Invalid', 'Missing', 'Invalid', 'Missing'])
        self.assertEqual([row['section'] for row in rows[2:6]], [
            'Financial records', 'Funding and monitoring', 'Hours records', 'Learner reporting identity'])

    def test_invalid_historical_reference_is_not_counted_again_as_a_missing_aim(self):
        snapshot = {'episodes': [], 'learner': {'learn_ref_number': ''}}
        findings = [
            dict(code='reference', path='learner.learn_ref_number', severity='error', message='Confirm reference.'),
            dict(code='whole_learner', path='episodes', severity='error', message='Invalid learner reference number'),
        ]
        result = list(validation_issues(snapshot, findings))
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['section'], 'Learner reporting identity')
        self.assertEqual(result[0]['status'], 'Missing')

    def test_filters_use_exact_placement_and_reject_invalid_scopes(self):
        filters = {'programmes': ['Level 4', 'Level 6'], 'programme_statuses': ['Withdrawn'], 'readiness': 'ready'}
        _check_filters(filters, 'R14')
        self.assertTrue(_matches_placement({'programme': 'Level 4', 'programme_status': 'Withdrawn'}, filters))
        self.assertFalse(_matches_placement({'programme': 'Level 4', 'programme_status': 'Active'}, filters))
        self.assertFalse(_matches_placement({'programme': 'Level 40', 'programme_status': 'Withdrawn'}, filters))
        for bad in ({**filters, 'readiness': 'force'}, {**filters, 'programmes': 'all'}, {}):
            with self.assertRaises(Phase4bError):
                _check_filters(bad, 'R01')
        with self.assertRaises(Phase4bError):
            _check_filters(filters, 'R15')

    def test_force_cannot_override_scoped_exclusion_period_or_readiness(self):
        provider = SimpleNamespace(pk=uuid4())
        reads, matches = {}, []
        for number, (ready, intent, start) in enumerate([
                (True, 'force', '2026-08-01'), (True, 'exclude', '2026-08-01'),
                (True, 'force', '2026-09-01'), (False, 'force', '2026-08-01')]):
            pk = uuid4()
            reads[pk] = dict(profile=SimpleNamespace(pk=pk, provider_id=provider.pk, collection_year='2026-27'),
                snapshot={'episodes': [{'aims': [{'start_date': start, 'aim_seq_number': 1}]}]},
                batch_intent={'items': [{'decision': 'exclude' if intent == 'exclude' else 'include', 'intent': intent}]},
                revision=SimpleNamespace(id=uuid4(), snapshot_sha256='a' * 64),
                latest_decision=SimpleNamespace(decision='force', collection_year='2026-27'))
            matches.append(_preview_row({'id': number, 'ready': ready}, reads[pk], 'R01'))

        def result():
            return _filter_result(matches, reads, provider, None, '2026-27', 'R01', {'readiness': 'all'})

        with patch('ilr_reporting.phase7_batch.batch_identity_issues', return_value=[]):
            preview = result()
            self.assertEqual(preview['counts'], dict(matching=4, eligible=1, not_ready=1, excluded=1, included=1))
            self.assertEqual(preview['entries'][0]['profile_id'], matches[0]['profile_id'])
            next(iter(reads.values()))['revision'].id = uuid4()
            self.assertNotEqual(preview['preview_digest'], result()['preview_digest'])
        with patch('ilr_reporting.phase7_batch.batch_identity_issues', return_value=[{'index': 0, 'message': 'Duplicate'}]):
            self.assertEqual(result()['entries'], [])
