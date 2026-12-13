"""Assess each pinned official rule against the isolated FM36 standard scope.

The Phase 7 matrix remains an immutable baseline. Ambiguous conditions stay
conditional or deferred; this script never upgrades coverage from a keyword.
"""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / 'docs'
NEW_EXACT = {
    'R_59': 'Cross-learner duplicate ULN, except 9999999999; default ULN is separately barred for ACT1.',
    'ULN_04': 'Ten-digit ULN and official DD01 weighted checksum.',
    'ULN_12': 'Default ULN barred on FM36 ACT1 apprenticeship.',
    'FamilyName_01': 'Evidenced family name must contain non-whitespace text.',
    'GivenNames_01': 'Evidenced given names must contain non-whitespace text.',
    'DateOfBirth_24': 'Known nondefault ULN requires date of birth.',
    'LearnStartDate_05': 'Known birth date must precede learning start.',
    'AFinType_10': 'FIS warning for missing TNP2/TNP4; the separate local price-evidence gate remains blocking.',
    'AFinType_13': 'FM36 programme requires a TNP price effective at start.',
    'HRSType_08': 'Completed programme requires actual OTJ hours, excluding restarts.',
    'HRSType_09': 'Withdrawn programme requires actual OTJ hours.',
    'AddLine1_03': 'Funded learner address line 1 must come from the authoritative source.',
    'DateOfBirth_01': 'FM36 funded learner date of birth must be present.',
    'EmpStat_09': 'Programme start after 2014-08-01 requires a strictly earlier employment status date.',
    'ESMType_02': 'Paid employment after 2012-08-01 requires evidenced EII monitoring.',
    'ESMType_09': 'Applicable paid apprenticeship status requires evidenced LOE monitoring.',
    'EPAOrgID_02': 'TNP2/TNP4 assessment price requires an end point assessment organisation.',
    'CompStatus_04': 'Ended aim must have an outcome.',
    'Outcome_12': 'Actual learning end date requires an outcome.',
    'R_122': 'Ended FM36 standard without achievement date requires latest ACT end to equal actual end.',
    'WithdrawReason_03': 'Withdrawn aim must have a withdrawal reason.',
}
EXTERNAL = ('learner register', 'learning records service', 'lars', 'find a learning aim',
            'apprenticeship service', 'employer data service', 'funding relationship',
            'postcode table', 'postcode lookup', 'ofqual', 'awarding organisation')
HISTORICAL = ('previous academic year', 'previous year', 'previous return',
              'already reported', 'previously reported', 'accepted history')


def assess(rule, baseline):
    name, category, status = rule['Name'], rule['Category'], rule['Status']
    detail = ' '.join(str(rule.get(field) or '') for field in
                      ('Description', 'DetailedDescription', 'Exclusions', 'FieldValues')).casefold()
    previous = baseline['phase7_coverage']
    coverage = 'local_exact_rule' if name in NEW_EXACT else previous
    note = NEW_EXACT.get(name) or baseline['phase7_note']
    if status == 'Deleted':
        return 'non_applicable', 'deleted', 'none', 'Official pinned release marks this rule deleted.', note
    if category == 'HE Rules' or 'learningdeliveryhe.' in detail:
        return 'non_applicable', 'genuinely_non_applicable', 'he_outside_fm36_scope', 'HE entity is outside the approved FM36 standard scope.', note
    if previous == 'non_applicable':
        return coverage, 'genuinely_non_applicable', 'outside_fm36_scope', 'Pinned Phase 7 scope decision remains outside the FM36 standard scope.', note
    if category == 'File Level':
        return coverage, 'full_provider_return', 'whole_file_or_fis', 'File-level condition needs complete provider-file/FIS context.', note
    if name in NEW_EXACT or previous == 'implemented' or previous == 'local_exact_rule':
        return coverage, 'applicable_deterministic_local', 'authoritative_snapshot', 'Condition evaluated from the sealed learner or exact batch.', note
    if any(value in detail for value in HISTORICAL):
        return coverage, 'historical_reconciliation', 'accepted_history_or_aptem', 'Condition refers to earlier reported or accepted records.', note
    if any(value in detail for value in EXTERNAL):
        return coverage, 'external_reference_data', 'official_reference_or_service', 'Condition requires a source outside the sealed local evidence.', note
    if category == 'Derived Data for validation':
        return coverage, 'fis_sld_dependent', 'derived_rule_or_fis', 'Official derived data or FIS evaluation is required.', note
    if 'fundmodel' in detail or 'fund model' in detail or 'funding model' in detail:
        reason = 'Funding condition must be evaluated for FM36 and applicable aim type.'
    elif 'progtype' in detail or 'programme type' in detail:
        reason = 'Programme condition must be evaluated for standard type 25.'
    elif category == 'Cross Record':
        reason = 'Cross-record condition needs all applicable learner or aim records.'
    elif name.startswith('FD_'):
        reason = 'Field-definition condition needs exact entity/occurrence applicability.'
    else:
        reason = f'{category} condition needs source and exclusion review in the FM36 scope.'
    return coverage, 'conditionally_applicable', 'rule_condition_or_source_review', reason, note


def main():
    evidence_path = ROOT / 'ilr-phase8a-fis-evidence/summary.json'
    evidence = json.loads(evidence_path.read_text()) if evidence_path.exists() else None
    observed = {'original': {}, 'corrected': {}}
    listed = set(evidence['fis_available_rule_ids']) if evidence else set()
    if evidence:
        for item in evidence['inputs']:
            for finding in item['findings']:
                rule = finding['official_rule_id']
                if rule:
                    observed[item['group']].setdefault(rule, []).append(
                        f"{item['input']}:{finding['count']}")
    with (ROOT / 'ILR_PHASE_7_RULE_COVERAGE.csv').open(newline='', encoding='utf-8') as handle:
        source = csv.DictReader(handle)
        baseline = list(source)
        fields = [*source.fieldnames, 'phase8a_coverage', 'phase8a_applicability',
                  'phase8a_dependency', 'phase8a_reason', 'phase8a_note',
                  'fis_2627_3_reference_metadata', 'fis_2627_3_observed_original',
                  'fis_2627_3_observed_retest']
    with (ROOT / 'ilr-reference/2026-27/validation-rules-v5.csv').open(newline='', encoding='utf-8-sig') as handle:
        official = {row['Name']: row for row in csv.DictReader(handle)}
    if len(baseline) != 910 or len(official) != 910 or set(official) != {
            row['official_rule_id'] for row in baseline}:
        raise RuntimeError('Pinned 910-rule inventory and Phase 7 baseline diverged')
    output = []
    for row in baseline:
        rule = official[row['official_rule_id']]
        coverage, applicability, dependency, reason, note = assess(rule, row)
        output.append({**row, 'phase8a_coverage': coverage,
                       'phase8a_applicability': applicability,
                       'phase8a_dependency': dependency,
                       'phase8a_reason': reason, 'phase8a_note': note,
                       'fis_2627_3_reference_metadata':
                           ('listed' if row['official_rule_id'] in listed else 'not_listed') if evidence else '',
                       'fis_2627_3_observed_original': '|'.join(observed['original'].get(row['official_rule_id'], [])),
                       'fis_2627_3_observed_retest': '|'.join(observed['corrected'].get(row['official_rule_id'], []))})
    with (ROOT / 'ILR_PHASE_8A_RULE_COVERAGE.csv').open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fields)
        writer.writeheader()
        writer.writerows(output)
    remaining = [row for row in output if row['phase8a_coverage'] not in
                 {'local_exact_rule', 'implemented', 'non_applicable'} and row['phase8a_applicability'] not in
                 {'deleted', 'genuinely_non_applicable'}]
    with (ROOT / 'ILR_PHASE_8A_REMAINING_APPLICABLE.csv').open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fields)
        writer.writeheader()
        writer.writerows(remaining)
    print(f'{len(output)} rules assessed; {len(NEW_EXACT)} newly exact; {len(remaining)} remaining conditional/dependent')


if __name__ == '__main__':
    main()
