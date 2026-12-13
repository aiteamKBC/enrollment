"""Synthetic whole-learner revision contracts; no database or real identities."""
import copy
import unittest

from .reporting_revisions import ReportingRevisionError, canonical_snapshot


PROVIDER = '00000000-0000-4000-8000-000000000010'
LEARNER = '00000000-0000-4000-8000-000000000011'
EPISODE1 = '00000000-0000-4000-8000-000000000012'
EPISODE2 = '00000000-0000-4000-8000-000000000013'
P1 = '00000000-0000-4000-8000-000000000001'
C1 = '00000000-0000-4000-8000-000000000002'
P2 = '00000000-0000-4000-8000-000000000003'
C2 = '00000000-0000-4000-8000-000000000004'


def snapshot():
    return {'provider': PROVIDER, 'collection_year': '2026-27',
            'learner': {'learner_uuid': LEARNER, 'learn_ref_number': 'SYN001'},
            'employment_records': [{'id': 'synthetic-status', 'date_from': '2026-09-01', 'code': '10'}],
            'learner_fam_records': [],
            'provider_learner_monitoring_records': [],
            'health_records': [],
            'prior_attainment': None,
            'source_manifest': {},
            'episodes': [{'episode_id': EPISODE1, 'episode_number': 1, 'aims': [
                {'logical_aim_id': C1, 'swsup_aim_id': C1, 'aim_seq_number': 2,
                 'aim_type': '3', 'parent_id': P1, 'completion_status': '1',
                 'fam_records': [{'id': 'synthetic-b', 'type': 'SOF', 'code': '105'},
                                 {'id': 'synthetic-a', 'type': 'ACT', 'code': '1'}]},
                {'logical_aim_id': P1, 'swsup_aim_id': P1, 'aim_seq_number': 1,
                 'aim_type': '1', 'parent_id': None, 'completion_status': '1',
                 'financial_records': []},
            ]}]}


def add_episode(row):
    row['episodes'].append({'episode_id': EPISODE2, 'episode_number': 2,
                            'restart_of_id': EPISODE1, 'aims': [
        {'logical_aim_id': P2, 'swsup_aim_id': P2, 'aim_seq_number': 3,
         'aim_type': '1', 'parent_id': None, 'completion_status': '1', 'restart_of_id': P1},
        {'logical_aim_id': C2, 'swsup_aim_id': C2, 'aim_seq_number': 4,
         'aim_type': '3', 'parent_id': P2, 'completion_status': '1', 'restart_of_id': C1},
    ]})


class ReportingRevisionContractTests(unittest.TestCase):
    def test_requires_one_valid_learner_reporting_identity(self):
        for change in (
            lambda row: row.pop('learner'),
            lambda row: row['learner'].update(learner_uuid='invalid'),
            lambda row: row['learner'].update(learn_ref_number=''),
            lambda row: row.update(collection_year='2026-29'),
        ):
            row = snapshot()
            change(row)
            with self.subTest(row=row), self.assertRaises(ReportingRevisionError):
                canonical_snapshot(row)

    def test_canonical_hash_ignores_episode_aim_and_child_input_order(self):
        first = snapshot()
        add_episode(first)
        reordered = copy.deepcopy(first)
        reordered['episodes'].reverse()
        for episode in reordered['episodes']:
            episode['aims'].reverse()
        component = next(
            aim for episode in reordered['episodes'] for aim in episode['aims']
            if aim['logical_aim_id'] == C1
        )
        component['fam_records'].reverse()
        self.assertEqual(canonical_snapshot(first), canonical_snapshot(reordered))
        self.assertEqual(first['episodes'][0]['aims'][0]['logical_aim_id'], C1)

    def test_two_episodes_one_learner_and_lifecycle_change(self):
        previous = snapshot()
        current = copy.deepcopy(previous)
        current['episodes'][0]['aims'][0]['completion_status'] = '2'
        current['employment_records'][0]['code'] = '11'
        current['learner_fam_records'].append({'id': 'synthetic-monitor', 'type': 'NLM', 'code': '18'})
        add_episode(current)
        payload, digest = canonical_snapshot(current, previous)
        self.assertEqual(payload.count('"episode_id"'), 2)
        self.assertIn('"completion_status":"2"', payload)
        self.assertIn('"code":"11"', payload)
        self.assertEqual(len(digest), 64)
        self.assertNotEqual(digest, canonical_snapshot(previous)[1])

    def test_cross_episode_sequence_and_software_ids_are_unique(self):
        row = snapshot()
        add_episode(row)
        row['episodes'][1]['aims'][0]['aim_seq_number'] = 2
        with self.assertRaisesRegex(ReportingRevisionError, 'Duplicate logical aim or sequence'):
            canonical_snapshot(row)
        row['episodes'][1]['aims'][0]['aim_seq_number'] = 3
        row['episodes'][1]['aims'][0]['swsup_aim_id'] = P1
        with self.assertRaisesRegex(ReportingRevisionError, 'Software aim ID belongs'):
            canonical_snapshot(row)

    def test_same_year_cannot_remove_required_aim_or_reuse_identity(self):
        previous = snapshot()
        add_episode(previous)
        current = copy.deepcopy(previous)
        current['episodes'].pop()
        with self.assertRaisesRegex(ReportingRevisionError, 'required previously reported aim'):
            canonical_snapshot(current, previous)
        current = copy.deepcopy(previous)
        current['episodes'][1]['aims'][0]['aim_seq_number'] = 5
        with self.assertRaisesRegex(ReportingRevisionError, 'Continuing aim identity'):
            canonical_snapshot(current, previous)

    def test_reviewed_removal_only_exempts_the_identified_missing_aim(self):
        previous = snapshot()
        previous['episodes'][0]['aims'].append({
            'logical_aim_id': P2, 'swsup_aim_id': P2, 'aim_seq_number': 3,
            'aim_type': '3', 'parent_id': P1, 'completion_status': '1',
        })
        current = copy.deepcopy(previous)
        current['episodes'][0]['aims'] = [row for row in current['episodes'][0]['aims']
                                        if row['logical_aim_id'] != P2]
        with self.assertRaisesRegex(ReportingRevisionError, 'required previously reported aim'):
            canonical_snapshot(current, previous)
        canonical_snapshot(current, previous, approved_removed_aim_ids={P2})
        with self.assertRaisesRegex(ReportingRevisionError, 'Approved aim removal'):
            canonical_snapshot(current, previous, approved_removed_aim_ids={C1})
        current['episodes'][0]['aims'] = [row for row in current['episodes'][0]['aims']
                                        if row['logical_aim_id'] != C1]
        with self.assertRaisesRegex(ReportingRevisionError, 'Funded standard episode needs'):
            canonical_snapshot(current, previous, approved_removed_aim_ids={P2})

    def test_cross_year_continuity_requires_obligation_basis(self):
        previous = snapshot()
        current = copy.deepcopy(previous)
        current['collection_year'] = '2027-28'
        with self.assertRaisesRegex(ReportingRevisionError, 'reviewed required-aim set'):
            canonical_snapshot(current, previous)
        canonical_snapshot(current, previous, required_previous_aim_ids={P1, C1})
        add_episode(current)
        with self.assertRaisesRegex(ReportingRevisionError, 'sequence registry'):
            canonical_snapshot(current, previous, required_previous_aim_ids={P1, C1})
        canonical_snapshot(current, previous, required_previous_aim_ids={P1, C1}, registry_max_sequence=2)

    def test_reference_change_requires_explicit_reconciliation(self):
        previous = snapshot()
        current = copy.deepcopy(previous)
        current['learner']['learn_ref_number'] = 'SYN002'
        with self.assertRaisesRegex(ReportingRevisionError, 'authorised reconciliation'):
            canonical_snapshot(current, previous)
        canonical_snapshot(current, previous, reference_change_approved=True)

    def test_new_logical_episode_survives_next_whole_learner_revision(self):
        first = snapshot()
        second = copy.deepcopy(first)
        add_episode(second)
        third = copy.deepcopy(second)
        third['episodes'][1]['aims'][0]['completion_status'] = '6'
        third['employment_records'][0]['code'] = '11'
        canonical_snapshot(second, first)
        payload, digest = canonical_snapshot(third, second)
        self.assertIn(f'"episode_id":"{EPISODE2}"', payload)
        self.assertIn(f'"logical_aim_id":"{C2}"', payload)
        self.assertNotEqual(digest, canonical_snapshot(second)[1])

    def test_transfer_can_reuse_component_without_duplicate_delivery(self):
        previous = snapshot()
        current = copy.deepcopy(previous)
        current['episodes'].append({
            'episode_id': EPISODE2, 'episode_number': 2, 'transfer_of_id': EPISODE1,
            'continuing_component_ids': [C1],
            'aims': [{'logical_aim_id': P2, 'swsup_aim_id': P2, 'aim_seq_number': 3,
                      'aim_type': '1', 'parent_id': None, 'completion_status': '1'}],
        })
        payload, _ = canonical_snapshot(current, previous)
        self.assertEqual(payload.count(f'"logical_aim_id":"{C1}"'), 1)
        self.assertIn(f'"continuing_component_ids":["{C1}"]', payload)
        invalid = copy.deepcopy(current)
        invalid['episodes'][1]['continuing_component_ids'] = [P1]
        with self.assertRaisesRegex(ReportingRevisionError, 'Continuing component link'):
            canonical_snapshot(invalid, previous)

    def test_transfer_can_move_continuing_component_when_origin_episode_closes(self):
        previous = snapshot()
        current = copy.deepcopy(previous)
        old_component = current['episodes'][0]['aims'].pop(0)
        current['episodes'][0]['aims'][0]['completion_status'] = '3'
        old_component['parent_id'] = P2
        current['episodes'].append({
            'episode_id': EPISODE2, 'episode_number': 2, 'transfer_of_id': EPISODE1,
            'aims': [
                {'logical_aim_id': P2, 'swsup_aim_id': P2, 'aim_seq_number': 3,
                 'aim_type': '1', 'parent_id': None, 'completion_status': '1'},
                old_component,
            ],
        })
        payload, _ = canonical_snapshot(current, previous)
        self.assertEqual(payload.count(f'"logical_aim_id":"{C1}"'), 1)
        invalid = copy.deepcopy(current)
        invalid['episodes'][1].pop('transfer_of_id')
        with self.assertRaisesRegex(ReportingRevisionError, 'without transfer'):
            canonical_snapshot(invalid, previous)

    def test_rejects_duplicate_episode_number_and_invalid_predecessor(self):
        row = snapshot()
        add_episode(row)
        row['episodes'][1]['episode_number'] = 1
        with self.assertRaisesRegex(ReportingRevisionError, 'episode number'):
            canonical_snapshot(row)
        row['episodes'][1]['episode_number'] = 2
        row['episodes'][1]['restart_of_id'] = EPISODE2
        with self.assertRaisesRegex(ReportingRevisionError, 'precede itself'):
            canonical_snapshot(row)

    def test_existing_episode_number_and_link_are_immutable(self):
        previous = snapshot()
        add_episode(previous)
        current = copy.deepcopy(previous)
        current['episodes'][1]['episode_number'] = 3
        with self.assertRaisesRegex(ReportingRevisionError, 'Continuing episode identity'):
            canonical_snapshot(current, previous)
        current = copy.deepcopy(previous)
        current['episodes'][1].pop('restart_of_id')
        with self.assertRaisesRegex(ReportingRevisionError, 'Continuing episode identity'):
            canonical_snapshot(current, previous)

    def test_rejects_duplicate_learner_and_aim_child_ids_and_floats(self):
        row = snapshot()
        row['employment_records'].append(copy.deepcopy(row['employment_records'][0]))
        with self.assertRaisesRegex(ReportingRevisionError, 'distinct stable IDs'):
            canonical_snapshot(row)
        row['employment_records'].pop()
        row['episodes'][0]['aims'][0]['fam_records'].append(copy.deepcopy(row['episodes'][0]['aims'][0]['fam_records'][0]))
        with self.assertRaisesRegex(ReportingRevisionError, 'distinct stable IDs'):
            canonical_snapshot(row)
        row['episodes'][0]['aims'][0]['fam_records'].pop()
        row['episodes'][0]['aims'][0]['hours_records'] = [{'id': 'synthetic-hours', 'amount': 10.5}]
        with self.assertRaisesRegex(ReportingRevisionError, 'floating-point'):
            canonical_snapshot(row)
