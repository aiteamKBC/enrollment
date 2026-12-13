"""Derive the Phase 7 rule map without changing the pinned 910-rule inventory."""
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / 'docs'
EXACT = {
    'PriorAttain_01': 'FM36 prior attainment entity must be evidenced and present.',
    'PriorAttain_03': 'Prior attainment level is checked against the 2026/27 code set.',
    'PriorAttain_10': 'Duplicate prior attainment effective dates are blocked.',
    'NINumber_01': 'Returned NI number character pattern is checked.',
    'NINumber_02': 'NI number is required when an ACT 1 apprenticeship aim is present.',
    'ProvSpecLearnMonOccur_01': 'Learner monitoring occurrence is restricted to A or B.',
    'ProvSpecDelMonOccur_01': 'Delivery monitoring occurrence is restricted to A through D.',
}
LOCAL = {
    'PriorAttain_09': 'Future date versus the actual file preparation date remains for FIS review.',
    'AgreemId_01': 'This 2026/27 rule applies to growth and skills short courses; FM36 agreement evidence has a local review gate.',
}


def main():
    source = ROOT / 'ILR_PHASE_5_RULE_COVERAGE.csv'
    destination = ROOT / 'ILR_PHASE_7_RULE_COVERAGE.csv'
    with source.open(newline='', encoding='utf-8') as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        fields = [*reader.fieldnames, 'phase7_coverage', 'phase7_note']
    if len(rows) != 910 or len({row['official_rule_id'] for row in rows}) != 910:
        raise RuntimeError('Pinned 910-rule inventory is incomplete or duplicated')
    for row in rows:
        name = row['official_rule_id']
        row['phase7_coverage'] = 'local_exact_rule' if name in EXACT else row['phase5_coverage']
        row['phase7_note'] = EXACT.get(name) or LOCAL.get(name) or row['unresolved_dependency']
    with destination.open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(f'{len(rows)} pinned rules; {len(EXACT)} new exact local checks')


if __name__ == '__main__':
    main()
