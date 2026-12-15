"""Pure identity guards for provisional aim reclassification; no database I/O."""
import os
import unittest

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'enrollment_service.settings')

import django  # noqa: E402
django.setup()

from .phase4b_service import Phase4bError, _change_provisional_aim_type  # noqa: E402


class ProvisionalAimTypeTests(unittest.TestCase):
    def test_sealed_aim_type_is_permanent(self):
        aim = {'logical_aim_id': 'registered-id', 'aim_type': '3', 'parent_id': 'programme'}
        with self.assertRaises(Phase4bError) as raised:
            _change_provisional_aim_type(aim, {'aims': [aim]}, '1', 'ZPROG001')
        self.assertEqual(raised.exception.code, 'aim_identity')
        self.assertEqual(aim['parent_id'], 'programme')

    def test_draft_component_needs_the_only_programme_slot(self):
        aim = {'logical_aim_id': 'temp:component', 'aim_type': '3', 'parent_id': 'programme'}
        programme = {'logical_aim_id': 'programme', 'aim_type': '1'}
        with self.assertRaises(Phase4bError) as raised:
            _change_provisional_aim_type(aim, {'aims': [programme, aim]}, '1', 'ZPROG001')
        self.assertEqual(raised.exception.code, 'aim_type')

    def test_draft_reclassification_updates_parent_without_reusing_identity(self):
        aim = {'logical_aim_id': 'temp:aim', 'aim_type': '3', 'parent_id': 'former'}
        _change_provisional_aim_type(aim, {'aims': [aim]}, '1', 'ZPROG001')
        self.assertIsNone(aim['parent_id'])
        self.assertEqual(aim['logical_aim_id'], 'temp:aim')
        programme = {'logical_aim_id': 'programme', 'aim_type': '1'}
        aim['aim_type'] = '1'
        _change_provisional_aim_type(aim, {'aims': [programme, aim]}, '3', 'Z0001946')
        self.assertEqual(aim['parent_id'], 'programme')

    def test_draft_programme_with_existing_children_cannot_become_component(self):
        aim = {'logical_aim_id': 'temp:programme', 'aim_type': '1', 'parent_id': None}
        other = {'logical_aim_id': 'programme', 'aim_type': '1'}
        child = {'logical_aim_id': 'child', 'aim_type': '3', 'parent_id': 'temp:programme'}
        with self.assertRaises(Phase4bError):
            _change_provisional_aim_type(aim, {'aims': [other, aim, child]}, '3', 'Z0001946')
        self.assertIsNone(aim['parent_id'])
