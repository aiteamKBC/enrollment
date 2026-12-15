"""Evidence gates for staff-entered reporting child records; no database needed."""
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from .learner_child_repository import _prepared
from .learner_repository import LearnerIlrError


class ChildEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.aim = SimpleNamespace(
            episode=SimpleNamespace(collection_year='2026-27'),
            start_date=date(2026, 9, 10), funding_model='36', programme_type='25',
            aim_type='1', completion_status='2',
        )

    def test_financial_and_actual_hours_require_distinct_evidence(self):
        cases = (
            ('financial', {'type': 'TNP', 'code': '1', 'date': '2026-09-10', 'amount': 3000},
             'negotiated_price_evidence_required'),
            ('financial', {'type': 'TNP', 'code': '2', 'date': '2026-09-10', 'amount': 500},
             'negotiated_price_evidence_required'),
            ('financial', {'type': 'PMR', 'code': '1', 'date': '2026-10-10', 'amount': 300},
             'payment_evidence_required'),
            ('financial', {'type': 'RIP', 'code': '1', 'date': '2026-09-10', 'amount': 100},
             'price_reduction_evidence_required'),
            ('hours', {'type': 'HRS', 'code': '3', 'amount': 190},
             'actual_hours_evidence_required'),
        )
        with patch('ilr_reporting.learner_child_repository.code_status', return_value={'selectable': True}):
            for kind, fields, code in cases:
                with self.subTest(kind=kind, code=fields['code']):
                    with self.assertRaises(LearnerIlrError) as raised:
                        _prepared(kind, fields, self.aim)
                    self.assertEqual(raised.exception.code, code)
                    result = _prepared(kind, {**fields, 'evidence': 'Synthetic approved source record'}, self.aim)
                    self.assertEqual(result['evidence'], 'Synthetic approved source record')
