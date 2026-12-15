"""Create the Phase 5 coverage inventory from the pinned official v6 CSV."""
import csv
import hashlib
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'docs/ilr-reference/2026-27/validation-rules-v6.csv'
TARGET = ROOT / 'docs/ILR_PHASE_5_RULE_COVERAGE.csv'
SOURCE_SHA = 'e1e5181da3f7bab81de9b79939c4b10181db6a0263afb0742b75e80e0a6987d3'

# Only mark a rule implemented where Phase 5 evaluates that exact condition.
IMPLEMENTED = {'R_07', 'R_30', 'R_31', 'R_43',
               'CompStatus_06', 'Outcome_09', 'StdCode_01',
               'HRSType_18', 'LLDDHealthProb_04', 'LLDDHealthProb_06',
               'LearnPlanEndDate_02', 'LearnPlanEndDate_03'}
PARTIAL = {'R_06', 'AFinType_02', 'AFinType_07', 'AFinType_10',
           'AFinType_13', 'HRSType_01', 'HRSAmount_03',
           'LearnDelFAMType_01', 'LearnDelFAMType_09', 'LearnStartDate_05'}
OUT_OF_SCOPE_EXCLUSIONS = {'CompStatus_05'}
PARTIAL_SCOPE = {
    'R_06': ('conditional_full_return', 'duplicate_reference_across_provider_file',
             'The permanent registry is unique locally; cross-file duplicate learner records require full-return validation.'),
    'AFinType_02': ('applicable', 'financial_code_reference_review',
                    'Apprenticeship price type/code pairing applies; the local catalogue covers only the supported subset.'),
    'AFinType_07': ('applicable', 'assessment_price_condition_review',
                    'End-point assessment price requirement applies where the programme has an assessment price.'),
    'AFinType_10': ('applicable', 'assessment_price_condition_review',
                    'End-point assessment price expectation needs the complete official condition and severity.'),
    'AFinType_13': ('applicable', 'price_effective_date_review',
                    'A programme-start price record applies; effective-date and correction cases need official review.'),
    'HRSType_01': ('applicable', 'planned_hours_condition_review',
                   'Off-the-job planned hours apply to the programme aim; local requiredness covers only the current path.'),
    'HRSAmount_03': ('conditional_restart', 'restart_exclusion_review',
                    'The 187-hour minimum applies to a new programme and excludes qualifying restarts.'),
    'LearnDelFAMType_01': ('applicable', 'funding_source_condition_review',
                           'Source of funding is required; complete official exclusions still need review.'),
    'LearnDelFAMType_09': ('conditional_authority', 'combined_authority_reference_review',
                           'SOF/funding-model pairing applies except the official combined-authority exclusion.'),
    'LearnStartDate_05': ('applicable_when_birth_recorded', 'birth_date_source_review',
                          'Learning start must follow birth date; birth date is not present in every existing source.'),
}


def classify(row):
    name, status, category = row['Name'], row['Status'], row['Category']
    if status == 'Deleted':
        return 'non_applicable', 'Deleted from the pinned v6 release; retain for provenance.'
    if name in OUT_OF_SCOPE_EXCLUSIONS:
        return 'non_applicable', 'Official rule excludes the scoped FM36 apprenticeship standard programme.'
    if name in IMPLEMENTED:
        return 'implemented', 'Exact condition evaluated in the current learner/aim local preflight.'
    if name in PARTIAL:
        return 'partially_implemented', PARTIAL_SCOPE[name][2]
    if category == 'File Level':
        return 'return_level', 'Requires provider file/XML or complete return context; outside individual diagnostic scope.'
    if category == 'HE Rules':
        return 'non_applicable', 'Non-HE FM36 rehearsal only; reopen if a prescribed HE aim enters scope.'
    return 'deferred', 'Not implemented by local validation; applicability remains open before production use.'


def applicability(row, coverage):
    """Conservative scope triage; unknown conditions remain explicit release gaps."""
    if coverage == 'implemented':
        return 'applicable', 'local_exact_check'
    if coverage == 'partially_implemented':
        return PARTIAL_SCOPE[row['Name']][:2]
    if coverage == 'return_level':
        return 'conditional_full_return', 'provider_return_or_FIS'
    if coverage == 'non_applicable':
        return 'outside_initial_scope', 'reassess_if_scope_changes'
    category = row['Category']
    if category in {'Learner', 'Learning delivery', 'Employment status',
                    'Cross Record', 'Field Definition'}:
        return 'potentially_applicable', f'{category.lower().replace(" ", "_")}_review_required'
    return 'conditional_or_unresolved', 'derived_external_or_FIS_review_required'


def main():
    if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != SOURCE_SHA:
        raise SystemExit('Pinned validation CSV hash differs from reviewed v6 input')
    with SOURCE.open(encoding='utf-8-sig', newline='') as source:
        rules = list(csv.DictReader(source))
    if len(rules) != 910:
        raise SystemExit('Official rule inventory row count changed')
    counts = Counter()
    with TARGET.open('w', encoding='utf-8', newline='') as target:
        writer = csv.writer(target)
        writer.writerow(('official_rule_id', 'official_version', 'official_status',
            'category', 'official_severity', 'phase5_coverage', 'scope_note',
            'phase6_applicability', 'unresolved_dependency', 'source_sha256'))
        for row in rules:
            coverage, note = classify(row)
            scope, dependency = applicability(row, coverage)
            counts[coverage] += 1
            writer.writerow((row['Name'], row['Version'], row['Status'], row['Category'],
                row['Severity'], coverage, note, scope, dependency, SOURCE_SHA))
    print(dict(sorted(counts.items())))


if __name__ == '__main__':
    main()
