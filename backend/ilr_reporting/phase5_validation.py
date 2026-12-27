"""Server-side, partial 2026/27 FM36 whole-learner QA preflight.

This is deliberately narrower than FIS/full-return validation. Rule IDs below
are checked against the pinned v6 CSV; local evidence rules have no DfE ID.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from pathlib import Path

from .reporting_revisions import ReportingRevisionError, validate_continuation
from .rules import validate_aim


RULES_FILE = Path(__file__).resolve().parents[2] / 'docs' / 'ilr-reference' / '2026-27' / 'validation-rules-v6.csv'
OFFICIAL_RULES_SHA256 = 'e1e5181da3f7bab81de9b79939c4b10181db6a0263afb0742b75e80e0a6987d3'
EXACT_RULE_IDS = frozenset({
    'R_06', 'R_07', 'R_30', 'R_31', 'R_43', 'CompStatus_05', 'CompStatus_06',
    'Outcome_09', 'StdCode_01', 'AFinType_02', 'AFinType_07', 'AFinType_10',
    'AFinType_13', 'HRSType_01', 'HRSType_18', 'HRSAmount_03',
    'LearnDelFAMType_01', 'LearnDelFAMType_09',
    'HRSType_08', 'HRSType_09', 'LearnPlanEndDate_02', 'LearnPlanEndDate_03',
    'LLDDHealthProb_04', 'LLDDHealthProb_06',
    'AddLine1_03', 'DateOfBirth_01', 'EmpStat_09', 'ESMType_02',
    'ESMType_09', 'EPAOrgID_02',
    'CompStatus_04', 'Outcome_12', 'R_122', 'WithdrawReason_03',
    'OutGrade_04', 'OutGrade_05', 'OutGrade_06', 'WithdrawReason_06',
})


def release_digest() -> str:
    if not RULES_FILE.is_file():
        raise ValueError('Pinned 2026/27 validation rule file is unavailable')
    digest = hashlib.sha256(RULES_FILE.read_bytes()).hexdigest()
    if digest != OFFICIAL_RULES_SHA256:
        raise ValueError('Pinned 2026/27 validation rule file changed')
    return digest


def validate_reporting_snapshot(snapshot: dict, *, ukprn: int | None,
                                reference: str, source_current: bool,
                                config_current: bool, releases_current: bool,
                                open_draft: bool = False) -> dict:
    """Return issue paths and severity for the exact immutable candidate."""
    release_digest()
    issues: list[dict] = []

    def add(severity, code, message, path, *, episode_id=None, aim_id=None, record_id=None,
            official_rule=None):
        issues.append({'severity': severity, 'code': code, 'message': message,
                       'path': path, 'episode_id': episode_id, 'aim_id': aim_id,
                       'record_id': record_id, 'official_rule': official_rule})

    if snapshot.get('collection_year') != '2026-27':
        add('error', 'collection_year', 'Only the pinned 2026/27 release is supported.', 'collection_year')
    learner = snapshot.get('learner') or {}
    if not re.fullmatch(r'KBC[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{9}', reference or '') or learner.get('learn_ref_number') != reference:
        add('error', 'reference', 'Learner reference differs from the permanent KBC reservation.', 'learner.learn_ref_number')
    uln = str(learner.get('uln') or '').strip()
    if not re.fullmatch(r'\d{10}', uln):
        add('error', 'uln_checksum', 'Confirm a ten-digit ULN from the authoritative PLR record.',
            'learner.uln', official_rule='ULN_04')
    elif uln != '9999999999':
        remainder = sum(int(digit) * weight for digit, weight in zip(uln[:9], range(10, 1, -1))) % 11
        if remainder == 0 or int(uln[9]) != 10 - remainder:
            add('error', 'uln_checksum', 'The ULN does not pass the official checksum.',
                'learner.uln', official_rule='ULN_04')
    for field, rule, label in (('family_name', 'FamilyName_01', 'family name'),
                               ('given_names', 'GivenNames_01', 'given names')):
        if not str(learner.get(field) or '').strip():
            add('error', f'{field}_missing', f'Confirm the learner {label} from the authoritative personal-details record.',
                f'learner.{field}', official_rule=rule)
    if uln and uln != '9999999999' and not str(learner.get('date_of_birth') or '').strip():
        add('error', 'date_of_birth_missing', 'Confirm date of birth for this known ULN.',
            'learner.date_of_birth', official_rule='DateOfBirth_24')
    if not str(learner.get('date_of_birth') or '').strip() and any(
            str(aim.get('funding_model')) == '36'
            for episode in snapshot.get('episodes', []) for aim in episode.get('aims', [])):
        add('error', 'funded_date_of_birth_missing', 'Date of birth is required for a funded apprenticeship.',
            'learner.date_of_birth', official_rule='DateOfBirth_01')
    if not str(learner.get('address_line_1') or '').strip():
        add('error', 'address_line_1_missing', 'Confirm the learner address line 1 from the source record.',
            'learner.address_line_1', official_rule='AddLine1_03')
    for conflict in (snapshot.get('source_manifest') or {}).get('identity_conflicts') or []:
        add('review_required', 'identity_conflict', str(conflict), 'learner.date_of_birth')
    ni_number = str(learner.get('ni_number') or '').replace(' ', '').upper()
    act_one = any(str(fam.get('type')) == 'ACT' and str(fam.get('code')) == '1'
                  for episode in snapshot.get('episodes', []) for aim in episode.get('aims', [])
                  if str(aim.get('funding_model')) == '36' for fam in aim.get('fam_records', []))
    if uln == '9999999999' and act_one:
        add('error', 'uln_default_apprenticeship', 'An ACT 1 apprenticeship requires an actual ULN.',
            'learner.uln', official_rule='ULN_12')
    if not ni_number and act_one:
        add('error', 'ni_number_missing', 'Confirm the apprentice National Insurance number from the authoritative learner record.',
            'learner.ni_number', official_rule='NINumber_02')
    elif ni_number and not re.fullmatch(r'[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z]\d{6}[A-D]?', ni_number):
        add('error', 'ni_number_format', 'National Insurance number does not match the official character rules.',
            'learner.ni_number', official_rule='NINumber_01')
    if str(learner.get('ethnicity') or '') not in {
            *(str(value) for value in range(31, 48)), '98', '99'}:
        add('error', 'ethnicity', 'Select a valid 2026/27 learner ethnicity code.', 'learner.ethnicity')
    if learner.get('sex') not in {'F', 'M'}:
        add('error', 'sex', 'Confirm the learner legal sex as F or M.', 'learner.sex')
    if str(learner.get('lldd_health_prob') or '') not in {'1', '2', '9'}:
        add('error', 'lldd_health_prob', 'Confirm the learner disability and health indicator.', 'learner.lldd_health_prob')
    for field in ('postcode_prior', 'postcode'):
        if not 1 <= len(str(learner.get(field) or '').strip()) <= 8:
            add('error', 'learner_postcode', 'Confirm the source postcode required by the 2026/27 XSD.', f'learner.{field}')
    if str(learner.get('lldd_health_prob')) == '2' and snapshot.get('health_records'):
        add('error', 'health_inconsistent', 'Health categories cannot be returned when the learner reports no disability or health problem.',
            'health_records', official_rule='LLDDHealthProb_04')
    if str(learner.get('lldd_health_prob')) == '1' and not snapshot.get('health_records'):
        add('error', 'health_missing', 'Record at least one declared disability or health category.',
            'health_records', official_rule='LLDDHealthProb_06')
    if not ukprn or not 10000000 <= ukprn <= 99999999:
        add('error', 'provider', 'An approved eight-digit provider UKPRN is required.', 'provider')
    if not source_current:
        add('review_required', 'source_changed', 'Learner source evidence changed since this candidate was sealed.', 'source_manifest')
    if not config_current:
        add('review_required', 'config_changed', 'Provider configuration changed since this candidate was sealed.', 'provider')
    if not releases_current:
        add('review_required', 'release_changed', 'A validation or reference release changed since sealing.', 'releases')
    if open_draft:
        add('review_required', 'open_correction', 'Review and seal or close the open correction draft.', 'corrections')

    try:
        validate_continuation(snapshot)
    except ReportingRevisionError as exc:
        add('error', 'whole_learner', str(exc), 'episodes')

    employment_dates = set()
    earliest_start = min((str(aim.get('start_date')) for episode in snapshot.get('episodes', [])
                          for aim in episode.get('aims', []) if aim.get('start_date')), default=None)
    prior_records = snapshot.get('prior_attainment_records') or []
    if not prior_records:
        add('error', 'prior_attainment_missing', 'Record evidenced prior attainment at the apprenticeship start.',
            'prior_attainment_records', official_rule='PriorAttain_01')
    prior_dates = set()
    for record in prior_records:
        if str(record.get('level')) not in {*(str(n) for n in range(1, 11)), '97', '98', '99'}:
            add('error', 'prior_level', 'Choose an official prior attainment level.', 'prior_attainment_records',
                record_id=record.get('id'), official_rule='PriorAttain_03')
        if not record.get('date_applies') or (earliest_start and record.get('date_applies') != earliest_start):
            add('error', 'prior_date', 'Prior attainment date must match the earliest learning aim start.', 'prior_attainment_records', record_id=record.get('id'))
        if record.get('date_applies') in prior_dates:
            add('error', 'prior_duplicate', 'Prior attainment dates must be unique for a learner.',
                'prior_attainment_records', record_id=record.get('id'), official_rule='PriorAttain_10')
        prior_dates.add(record.get('date_applies'))
        if not record.get('evidence'):
            add('review_required', 'prior_evidence', 'Record evidence for prior attainment.', 'prior_attainment_records', record_id=record.get('id'))
    if not snapshot.get('employment_records'):
        add('error', 'employment_missing', 'Record employment status at apprenticeship start.', 'employment_records')
    employer_contracted = any(
        str(aim.get('funding_model')) == '36' and any(
            fam.get('type') == 'ACT' and str(fam.get('code')) == '1'
            for fam in aim.get('fam_records') or [])
        for episode in snapshot.get('episodes', []) for aim in episode.get('aims', []))
    for record in snapshot.get('employment_records', []):
        effective = record.get('dateStatusApplies')
        if effective in employment_dates:
            add('error', 'employment_duplicate', 'Employment status effective dates must be unique.',
                'employment_records', record_id=record.get('id'), official_rule='R_43')
        employment_dates.add(effective)
        if not record.get('employmentStatusCode') or not record.get('dateStatusApplies'):
            add('error', 'employment_status', 'Confirm employment status and effective date.', 'employment_records', record_id=record.get('id'))
        agreement = record.get('agreementIdentifier') or record.get('agreementId')
        if not agreement and employer_contracted and str(record.get('employmentStatusCode')) == '10':
            add('review_required', 'agreement_evidence',
                'Enter the employer Agreement ID for this ACT 1 apprenticeship in the Employment Status editor.',
                'employment_records', record_id=record.get('id'))
        elif agreement and not re.fullmatch(r'[A-Za-z0-9]{1,7}', str(agreement)):
            add('error', 'agreement_id', 'Agreement ID must be 1 to 7 letters or digits.', 'employment_records', record_id=record.get('id'))
        if (str(record.get('employmentStatusCode')) == '10'
                and str(effective or '') >= '2012-08-01'
                and not any(row.get('type') == 'EII' for row in record.get('monitoring') or [])):
            add('error', 'employment_intensity_missing', 'Confirm working hours for the paid employment record.',
                'employment_records', record_id=record.get('id'), official_rule='ESMType_02')

    for fam in snapshot.get('learner_fam_records', []):
        if (fam.get('type'), str(fam.get('code'))) != ('EHC', '1'):
            add('review_required', 'learner_fam_scope', 'This learner FAM needs an applicability review.',
                'learner_fam_records', record_id=fam.get('id'))
        if not fam.get('evidence'):
            add('review_required', 'learner_fam_evidence', 'Record source evidence for learner FAM.',
                'learner_fam_records', record_id=fam.get('id'))
    for row in snapshot.get('provider_learner_monitoring_records', []):
        if row.get('occurrence') not in {'A', 'B'} or not row.get('value'):
            add('error', 'provider_monitoring', 'Provider monitoring needs occurrence A or B and a value.',
                'provider_learner_monitoring_records', record_id=row.get('id'),
                official_rule='ProvSpecLearnMonOccur_01')

    sequences = set()
    for episode in snapshot.get('episodes', []):
        episode_id = episode.get('episode_id')
        aims = episode.get('aims', [])
        programme = next((a for a in aims if str(a.get('aim_type')) == '1'), None)
        components = [a for a in aims if str(a.get('aim_type')) == '3']
        if (programme and str(programme.get('programme_type')) == '25'
                and str(programme.get('start_date') or '') >= '2014-08-01'):
            prior_employment = [row for row in snapshot.get('employment_records', [])
                                if str(row.get('dateStatusApplies') or '') < str(programme['start_date'])]
            if not prior_employment:
                add('error', 'employment_before_programme',
                    'An employment status must apply before the programme start date.',
                    'employment_records', episode_id=episode_id,
                    aim_id=programme.get('logical_aim_id'), official_rule='EmpStat_09')
            applicable_records = [row for row in snapshot.get('employment_records', [])
                                  if str(row.get('dateStatusApplies') or '') <= str(programme['start_date'])]
            if applicable_records:
                applicable = max(applicable_records, key=lambda row: str(row.get('dateStatusApplies')))
                if (str(applicable.get('employmentStatusCode')) == '10'
                        and str(applicable.get('dateStatusApplies')) >= '2013-08-01'
                        and not any(row.get('type') == 'LOE' for row in applicable.get('monitoring') or [])):
                    add('error', 'employment_length_missing',
                        'Confirm length of employment at the apprenticeship start.',
                        'employment_records', episode_id=episode_id,
                        aim_id=programme.get('logical_aim_id'), record_id=applicable.get('id'),
                        official_rule='ESMType_09')
        if programme and not programme.get('actual_end_date') and not components and not episode.get('continuing_component_ids'):
            add('error', 'open_programme', 'An open programme needs a component aim.', 'episodes',
                episode_id=episode_id, official_rule='R_31')
        for aim in aims:
            aim_id = aim.get('logical_aim_id')
            seq = aim.get('aim_seq_number')
            if str(aim.get('completion_status')) != '1' and not aim.get('outcome'):
                add('error', 'ended_aim_outcome_missing', 'Confirm the outcome for the ended aim.',
                    'outcome', episode_id=episode_id, aim_id=aim_id, official_rule='CompStatus_04')
            if aim.get('actual_end_date') and not aim.get('outcome'):
                add('error', 'actual_end_outcome_missing', 'Actual end date requires an outcome.',
                    'outcome', episode_id=episode_id, aim_id=aim_id, official_rule='Outcome_12')
            if str(aim.get('completion_status')) == '3' and not aim.get('withdrawal_reason'):
                add('error', 'withdrawal_reason_missing', 'Confirm the reason for withdrawal.',
                    'withdrawal_reason', episode_id=episode_id, aim_id=aim_id,
                    official_rule='WithdrawReason_03')
            if (str(aim.get('funding_model')) == '36' and str(aim.get('programme_type')) == '25'
                    and str(aim.get('completion_status')) != '1' and not aim.get('achievement_date')):
                act_rows = [row for row in aim.get('fam_records') or [] if row.get('type') == 'ACT']
                if act_rows:
                    latest_act = max(act_rows, key=lambda row: str(row.get('date_from') or ''))
                    if latest_act.get('date_to') != aim.get('actual_end_date'):
                        add('error', 'act_end_date_mismatch',
                            'The final ACT end date must match the actual end date when achievement date is absent.',
                            'fam_records', episode_id=episode_id, aim_id=aim_id,
                            record_id=latest_act.get('id'), official_rule='R_122')
            if (any(str(row.get('type')) == 'TNP' and str(row.get('code')) in {'2', '4'}
                    for row in aim.get('financial_records') or [])
                    and not str(aim.get('assessment_organisation') or '').strip()):
                add('error', 'assessment_organisation_missing',
                    'Confirm the end point assessment organisation for the assessment price.',
                    'assessment_organisation', episode_id=episode_id, aim_id=aim_id,
                    official_rule='EPAOrgID_02')
            if seq in sequences:
                add('error', 'aim_sequence', 'Aim sequence is repeated across this learner.',
                    'aim_seq_number', episode_id=episode_id, aim_id=aim_id, official_rule='R_07')
            sequences.add(seq)
            if programme and aim is not programme and (
                aim.get('programme_type'), aim.get('standard_code')) != (
                    programme.get('programme_type'), programme.get('standard_code')):
                add('error', 'programme_match', 'Component must match the programme type and standard code.',
                    'standard_code', episode_id=episode_id, aim_id=aim_id, official_rule='R_30')
            if not aim.get('standard_code'):
                add('error', 'standard_required', 'Apprenticeship standard code is required.',
                    'standard_code', episode_id=episode_id, aim_id=aim_id, official_rule='StdCode_01')
            if not aim.get('swsup_aim_id'):
                add('error', 'software_aim_id', 'A stable software aim ID is required for diagnostic XML.',
                    'swsup_aim_id', episode_id=episode_id, aim_id=aim_id)
            for monitoring in aim.get('provider_monitoring_records', []):
                if monitoring.get('occurrence') not in {'A', 'B', 'C', 'D'} or not monitoring.get('value'):
                    add('error', 'provider_delivery_monitoring', 'Delivery monitoring needs occurrence A to D and a value.',
                        'provider_monitoring_records', episode_id=episode_id, aim_id=aim_id,
                        record_id=monitoring.get('id'), official_rule='ProvSpecDelMonOccur_01')
            if not 1 <= len(str(aim.get('delivery_postcode') or '').strip()) <= 8:
                add('error', 'delivery_postcode', 'Confirm the learning delivery postcode required by the 2026/27 XSD.',
                    'delivery_postcode', episode_id=episode_id, aim_id=aim_id)
            try:
                start = date.fromisoformat(str(aim.get('start_date')))
                end = date.fromisoformat(str(aim.get('planned_end_date')))
                if end < start:
                    add('error', 'planned_end_before_start', 'Planned end must not precede learning start.',
                        'planned_end_date', episode_id=episode_id, aim_id=aim_id,
                        official_rule='LearnPlanEndDate_02')
                if end.year - start.year > 10 or (
                        end.year - start.year == 10 and (end.month, end.day) >= (start.month, start.day)):
                    add('error', 'planned_end_ten_years', 'Planned end must be less than ten years after learning start.',
                        'planned_end_date', episode_id=episode_id, aim_id=aim_id,
                        official_rule='LearnPlanEndDate_03')
                if learner.get('date_of_birth') and start <= date.fromisoformat(str(learner['date_of_birth'])):
                    add('error', 'start_before_birth', 'Learning start must be after date of birth.',
                        'start_date', episode_id=episode_id, aim_id=aim_id,
                        official_rule='LearnStartDate_05')
            except (TypeError, ValueError):
                pass  # The existing per-aim preflight reports malformed dates.
            try:
                preflight = validate_aim({**aim, 'collection_year': '2026-27'}, stage='submission')
            except (ValueError, TypeError) as exc:
                add('error', 'aim_validation', str(exc), 'episodes', episode_id=episode_id, aim_id=aim_id)
                continue
            for issue in preflight['issues']:
                raw = issue['code']
                official = raw if raw in EXACT_RULE_IDS else None
                if raw == 'AFinType_15_16':
                    official = None  # One local check combines two official conditions.
                group, _, index_text = issue['path'].partition('.')
                child_rows = aim.get(group) or []
                record_id = (child_rows[int(index_text.split('.')[0])].get('id')
                             if group in {'financial_records', 'hours_records', 'fam_records',
                                          'provider_monitoring_records'}
                             and index_text.split('.')[0].isdigit()
                             and int(index_text.split('.')[0]) < len(child_rows) else None)
                add('error' if issue['severity'] == 'error' else 'warning', raw,
                    issue['message'], issue['path'], episode_id=episode_id, aim_id=aim_id,
                    record_id=record_id, official_rule=official)
            for group in ('financial_records', 'hours_records'):
                for child in aim.get(group, []):
                    if (group == 'financial_records' or str(child.get('code')) == '3') and not child.get('evidence'):
                        add('review_required', 'source_evidence', 'Record evidence for this financial or actual-hours value.',
                            group, episode_id=episode_id, aim_id=aim_id, record_id=child.get('id'))
        if episode.get('restart_of_id'):
            if not programme or not any(row.get('type') == 'RES' and str(row.get('code')) == '1'
                                    for row in programme.get('fam_records', [])):
                add('error', 'restart_indicator', 'Restart programme needs evidenced RES 1.',
                    'fam_records', episode_id=episode_id, aim_id=programme.get('logical_aim_id') if programme else None)
        if episode.get('transfer_of_id') and not components and not episode.get('continuing_component_ids'):
            add('error', 'transfer_component', 'Transfer needs a component or a continuing component link.',
                'episodes', episode_id=episode_id)

    counts = {kind: sum(row['severity'] == kind for row in issues)
              for kind in ('error', 'warning', 'review_required', 'info', 'not_applicable')}
    return {'collection_year': '2026-27', 'rule_release': 'v6-2026-12-14',
            'rule_sha256': OFFICIAL_RULES_SHA256,
            'engine_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'issues': issues, 'counts': counts,
            'ready_for_qa': not counts['error'] and not counts['review_required'],
            'government_submission_ready': False}
