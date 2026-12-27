"""Synthetic whole-learner Phase 5 rule and release checks."""
import copy
import csv
import uuid

from django.test import SimpleTestCase

from .phase5_validation import (EXACT_RULE_IDS, OFFICIAL_RULES_SHA256, RULES_FILE,
                                release_digest, validate_reporting_snapshot)


def candidate():
    episode_id, programme_id, component_id = (str(uuid.uuid4()) for _ in range(3))
    start = '2026-09-10'
    def aim(identity, sequence, kind, reference, parent=None):
        return {'logical_aim_id': identity, 'aim_seq_number': sequence,
            'swsup_aim_id': identity, 'aim_type': kind, 'parent_id': parent,
            'learn_aim_ref': reference, 'funding_model': '36',
            'programme_type': '25', 'standard_code': '1', 'start_date': start,
            'delivery_postcode': 'SW1A 1AA',
            'assessment_organisation': 'EPA0001' if kind == '1' else '',
            'planned_end_date': '2027-09-01', 'completion_status': '1',
            'financial_records': [], 'hours_records': [], 'provider_monitoring_records': [],
            'fam_records': [{'id': str(uuid.uuid4()), 'type': 'SOF', 'code': '105'}]}
    programme = aim(programme_id, 1, '1', 'ZPROG001')
    programme['fam_records'].append({'id': str(uuid.uuid4()), 'type': 'ACT',
        'code': '1', 'date_from': start})
    programme['financial_records'] = [{'id': str(uuid.uuid4()), 'type': 'TNP',
        'code': code, 'date': start, 'amount': amount, 'evidence': 'Synthetic price'}
        for code, amount in (('1', 10000), ('2', 2000))]
    programme['hours_records'] = [{'id': str(uuid.uuid4()), 'type': 'HRS',
        'code': '1', 'amount': 200}]
    return {'provider': str(uuid.uuid4()), 'collection_year': '2026-27',
        'learner': {'learner_uuid': str(uuid.uuid4()), 'learn_ref_number': 'KBC7M4X9Q2RD',
                    'uln': '1000000000', 'given_names': 'Synthetic',
                    'family_name': 'Learner', 'date_of_birth': '1998-04-05',
                    'ethnicity': '31', 'sex': 'F',
                    'lldd_health_prob': '2', 'postcode_prior': 'SW1A 1AA', 'postcode': 'SW1A 1AA',
                    'address_line_1': '1 Synthetic Street',
                    'ni_number': 'AB123456C'},
        'learner_fam_records': [], 'provider_learner_monitoring_records': [],
        'employment_records': [{'id': 'synthetic-employment', 'dateStatusApplies': '2026-09-09',
            'employmentStatusCode': '10', 'employerIdentifier': '123456789',
            'agreementIdentifier': 'SYN123', 'evidence': 'Synthetic employer record',
            'monitoring': [{'type': 'EII', 'code': '8'}, {'type': 'LOE', 'code': '1'}]}],
        'prior_attainment_records': [{'id': str(uuid.uuid4()), 'level': '2',
            'date_applies': start, 'evidence': 'Synthetic assessment', 'source': 'staff_confirmed'}],
        'health_records': [], 'prior_attainment': {},
        'source_manifest': {}, 'episodes': [{'episode_id': episode_id, 'episode_number': 1,
            'restart_of_id': None, 'transfer_of_id': None,
            'continuing_component_ids': [], 'aims': [programme,
                aim(component_id, 2, '3', 'Z0001946', programme_id)]}]}


class Phase5ValidationTests(SimpleTestCase):
    def test_missing_agreement_is_an_act1_readiness_issue_not_a_draft_requirement(self):
        snapshot = candidate()
        snapshot['employment_records'][0]['agreementIdentifier'] = ''
        issues = self.evaluate(snapshot)['issues']
        self.assertIn('agreement_evidence', {issue['code'] for issue in issues})
        self.assertTrue(any('Employment Status editor' in issue['message']
                            for issue in issues if issue['code'] == 'agreement_evidence'))
        snapshot['episodes'][0]['aims'][0]['fam_records'][1]['code'] = '2'
        issues = self.evaluate(snapshot)['issues']
        self.assertNotIn('agreement_evidence', {issue['code'] for issue in issues})

    def test_delivery_readiness_checks_each_aim_and_accepts_populated_defaults(self):
        snapshot = candidate()
        for aim in snapshot['episodes'][0]['aims']:
            aim['delivery_postcode'] = ''
        missing = [issue for issue in self.evaluate(snapshot)['issues']
                   if issue['code'] == 'delivery_postcode']
        self.assertEqual(len(missing), 2)
        for aim in snapshot['episodes'][0]['aims']:
            aim['delivery_postcode'] = 'ME14 1XQ'
        self.assertFalse(any(issue['code'] == 'delivery_postcode'
                             for issue in self.evaluate(snapshot)['issues']))

    def test_missing_financial_evidence_remains_a_review_finding(self):
        snapshot = candidate()
        snapshot['episodes'][0]['aims'][0]['financial_records'][0]['evidence'] = ''
        findings = self.evaluate(snapshot)
        self.assertTrue(any(row['code'] == 'source_evidence' and row['severity'] == 'review_required'
                            for row in findings['issues']))

    def evaluate(self, snapshot):
        return validate_reporting_snapshot(snapshot, ukprn=12345678,
            reference='KBC7M4X9Q2RD', source_current=True,
            config_current=True, releases_current=True)

    def test_pinned_official_rule_file_and_valid_candidate(self):
        self.assertEqual(release_digest(), OFFICIAL_RULES_SHA256)
        with RULES_FILE.open(encoding='utf-8-sig', newline='') as source:
            rules = {row['Name']: row for row in csv.DictReader(source)}
        self.assertEqual(len(rules), 910)
        self.assertTrue(EXACT_RULE_IDS <= rules.keys())
        self.assertTrue(all(rules[name]['Status'] != 'Deleted' for name in EXACT_RULE_IDS))
        result = self.evaluate(candidate())
        self.assertTrue(result['ready_for_qa'], result['issues'])
        self.assertFalse(result['government_submission_ready'])

    def test_official_employment_duplicate_rule_has_exact_id(self):
        snapshot = candidate()
        row = {'id': 'employment:2026-09-01', 'dateStatusApplies': '2026-09-01',
               'employmentStatusCode': '10', 'agreementIdentifier': 'SYN123'}
        snapshot['employment_records'] = [row, {**row, 'id': 'second'}]
        result = self.evaluate(snapshot)
        self.assertIn('R_43', {issue['official_rule'] for issue in result['issues']})
        self.assertFalse(result['ready_for_qa'])

    def test_fis_2627_3_required_learner_and_apprenticeship_facts(self):
        snapshot = candidate()
        snapshot['learner']['address_line_1'] = ''
        snapshot['learner']['date_of_birth'] = ''
        snapshot['employment_records'][0]['dateStatusApplies'] = '2026-09-10'
        snapshot['employment_records'][0]['monitoring'] = []
        snapshot['episodes'][0]['aims'][0]['assessment_organisation'] = ''
        rules = {issue['official_rule'] for issue in self.evaluate(snapshot)['issues']}
        self.assertTrue({'AddLine1_03', 'DateOfBirth_01', 'EmpStat_09',
                         'ESMType_02', 'EPAOrgID_02'} <= rules)
        snapshot['employment_records'][0]['dateStatusApplies'] = '2026-09-09'
        rules = {issue['official_rule'] for issue in self.evaluate(snapshot)['issues']}
        self.assertIn('ESMType_09', rules)

    def test_fis_restart_outcome_and_act_end_conditions(self):
        snapshot = candidate()
        programme = snapshot['episodes'][0]['aims'][0]
        programme['completion_status'] = '6'
        programme['actual_end_date'] = '2026-11-30'
        rules = {issue['official_rule'] for issue in self.evaluate(snapshot)['issues']}
        self.assertTrue({'CompStatus_04', 'Outcome_12', 'R_122'} <= rules)
        programme['outcome'] = '3'
        programme['fam_records'][1]['date_to'] = '2026-11-30'
        rules = {issue['official_rule'] for issue in self.evaluate(snapshot)['issues']}
        self.assertTrue({'CompStatus_04', 'Outcome_12', 'R_122'}.isdisjoint(rules))

    def test_fis_transfer_withdrawal_reason_condition(self):
        snapshot = candidate()
        programme = snapshot['episodes'][0]['aims'][0]
        programme['completion_status'] = '3'
        programme['actual_end_date'] = '2026-11-30'
        programme['outcome'] = '3'
        rules = {issue['official_rule'] for issue in self.evaluate(snapshot)['issues']}
        self.assertIn('WithdrawReason_03', rules)
        programme['withdrawal_reason'] = '40'
        rules = {issue['official_rule'] for issue in self.evaluate(snapshot)['issues']}
        self.assertNotIn('WithdrawReason_03', rules)

    def test_missing_uln_and_changed_source_require_review(self):
        snapshot = candidate()
        snapshot['learner']['uln'] = ''
        result = validate_reporting_snapshot(snapshot, ukprn=12345678,
            reference='KBC7M4X9Q2RD', source_current=False,
            config_current=True, releases_current=True)
        self.assertEqual({issue['code'] for issue in result['issues']
                          if issue['severity'] == 'review_required'}, {'source_changed'})
        self.assertIn('ULN_04', {issue['official_rule'] for issue in result['issues']})

    def test_identity_presence_checksum_and_default_exception(self):
        snapshot = candidate()
        snapshot['learner'].update(uln='1000000001', given_names=' ',
                                   family_name='', date_of_birth='')
        rules = {issue['official_rule'] for issue in self.evaluate(snapshot)['issues']}
        self.assertTrue({'ULN_04', 'FamilyName_01', 'GivenNames_01', 'DateOfBirth_24'} <= rules)
        snapshot['learner'].update(uln='9999999999', given_names='Synthetic',
                                   family_name='Learner')
        rules = {issue['official_rule'] for issue in self.evaluate(snapshot)['issues']}
        self.assertIn('ULN_12', rules)
        self.assertNotIn('ULN_04', rules)
        self.assertNotIn('DateOfBirth_24', rules)

    def test_financial_hours_and_learning_date_conditions(self):
        snapshot = candidate()
        programme = snapshot['episodes'][0]['aims'][0]
        programme['financial_records'] = [row for row in programme['financial_records'] if row['code'] != '2']
        result = self.evaluate(snapshot)
        rules = {issue['official_rule'] for issue in result['issues']}
        self.assertIn('AFinType_10', rules)
        self.assertEqual(next(issue['severity'] for issue in result['issues']
                              if issue['official_rule'] == 'AFinType_10'), 'warning')
        self.assertIn('initial_assessment_price', {issue['code'] for issue in result['issues']})
        programme['financial_records'][0]['date'] = '2026-09-11'
        rules = {issue['official_rule'] for issue in self.evaluate(snapshot)['issues']}
        self.assertIn('AFinType_13', rules)
        programme['completion_status'] = '2'
        programme['actual_end_date'] = '2027-08-31'
        programme['outcome'] = '2'
        rules = {issue['official_rule'] for issue in self.evaluate(snapshot)['issues']}
        self.assertIn('HRSType_08', rules)
        programme['fam_records'].append({'id': str(uuid.uuid4()), 'type': 'RES', 'code': '1'})
        rules = {issue['official_rule'] for issue in self.evaluate(snapshot)['issues']}
        self.assertNotIn('HRSType_08', rules)
        programme['fam_records'].pop()
        programme['completion_status'] = '3'
        programme['withdrawal_reason'] = '40'
        rules = {issue['official_rule'] for issue in self.evaluate(snapshot)['issues']}
        self.assertIn('HRSType_09', rules)
        programme['start_date'] = '1990-09-10'
        rules = {issue['official_rule'] for issue in self.evaluate(snapshot)['issues']}
        self.assertIn('LearnStartDate_05', rules)

    def test_planned_end_and_health_rules_link_to_official_ids(self):
        snapshot = candidate()
        snapshot['episodes'][0]['aims'][0]['planned_end_date'] = '2026-09-01'
        snapshot['health_records'] = [{'id': 'synthetic-health', 'code': '01'}]
        rules = {issue['official_rule'] for issue in self.evaluate(snapshot)['issues']}
        self.assertTrue({'LearnPlanEndDate_02', 'LLDDHealthProb_04'} <= rules)
        snapshot['episodes'][0]['aims'][0]['planned_end_date'] = '2036-09-10'
        snapshot['learner']['lldd_health_prob'] = '1'
        snapshot['health_records'] = []
        rules = {issue['official_rule'] for issue in self.evaluate(snapshot)['issues']}
        self.assertTrue({'LearnPlanEndDate_03', 'LLDDHealthProb_06'} <= rules)

    def test_cross_episode_sequence_is_blocking(self):
        snapshot = candidate()
        duplicate = copy.deepcopy(snapshot['episodes'][0])
        duplicate['episode_id'] = str(uuid.uuid4())
        duplicate['episode_number'] = 2
        snapshot['episodes'].append(duplicate)
        result = self.evaluate(snapshot)
        self.assertIn('R_07', {issue['official_rule'] for issue in result['issues']})

    def test_prior_ni_and_monitoring_are_evidenced_and_validated(self):
        snapshot = candidate()
        snapshot['prior_attainment_records'] = []
        snapshot['learner']['ni_number'] = ''
        snapshot['provider_learner_monitoring_records'] = [{'id': 'learner-mon', 'occurrence': 'C', 'value': 'SYN'}]
        snapshot['episodes'][0]['aims'][0]['provider_monitoring_records'] = [
            {'id': 'delivery-mon', 'occurrence': 'E', 'value': 'SYN'}]
        rules = {row['official_rule'] for row in self.evaluate(snapshot)['issues']}
        self.assertTrue({'PriorAttain_01', 'NINumber_02', 'ProvSpecLearnMonOccur_01',
                         'ProvSpecDelMonOccur_01'} <= rules)
        snapshot = candidate()
        snapshot['learner']['ni_number'] = 'DD123456C'
        snapshot['prior_attainment_records'][0]['level'] = '0'
        snapshot['prior_attainment_records'].append({**snapshot['prior_attainment_records'][0], 'id': 'duplicate'})
        rules = {row['official_rule'] for row in self.evaluate(snapshot)['issues']}
        self.assertTrue({'NINumber_01', 'PriorAttain_03', 'PriorAttain_10'} <= rules)
