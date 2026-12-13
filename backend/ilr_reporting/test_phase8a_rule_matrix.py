"""Pin the Phase 8A inventory to the official release and Phase 7 baseline."""
import csv
import unittest

from .phase8a_rule_matrix import NEW_EXACT, ROOT


def rows(path):
    with path.open(newline='', encoding='utf-8-sig') as handle:
        return list(csv.DictReader(handle))


class Phase8aRuleMatrixTests(unittest.TestCase):
    def test_all_official_ids_and_baseline_are_preserved(self):
        official = rows(ROOT / 'ilr-reference/2026-27/validation-rules-v5.csv')
        baseline = rows(ROOT / 'ILR_PHASE_7_RULE_COVERAGE.csv')
        current = rows(ROOT / 'ILR_PHASE_8A_RULE_COVERAGE.csv')
        remaining = rows(ROOT / 'ILR_PHASE_8A_REMAINING_APPLICABLE.csv')
        self.assertEqual(len(official), len(baseline), 910)
        self.assertEqual(len(current), 910)
        self.assertEqual({row['Name'] for row in official},
                         {row['official_rule_id'] for row in current})
        self.assertEqual([row['official_rule_id'] for row in baseline],
                         [row['official_rule_id'] for row in current])
        self.assertEqual(len(remaining), 910 - 40 - 130)
        self.assertEqual({row['official_rule_id'] for row in remaining},
            {row['official_rule_id'] for row in current
             if row['phase8a_coverage'] not in {'local_exact_rule', 'implemented', 'non_applicable'}})
        self.assertTrue(set(NEW_EXACT) <= {row['official_rule_id'] for row in current
                         if row['phase8a_coverage'] == 'local_exact_rule'})
        counts = {status: sum(row['phase7_coverage'] == status for row in baseline)
                  for status in ('implemented', 'local_exact_rule', 'partially_implemented',
                                 'non_applicable', 'return_level', 'deferred')}
        self.assertEqual(counts, {'implemented': 12, 'local_exact_rule': 7,
                                  'partially_implemented': 10, 'non_applicable': 96,
                                  'return_level': 17, 'deferred': 768})


if __name__ == '__main__':
    unittest.main()
