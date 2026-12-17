import json
from unittest.mock import patch

from django.db import OperationalError
from django.test import TestCase

from enrolment_api import tests_plr_uln
from enrolment_api.models import ExtendedIlr, WizardKsbAssessment, WizardPlr, WizardPlrRecord
from learner_api.models import EnrolmentUser
from programme_suitability.models import Assessment, SuitabilityRplReduction, SuitabilityRplReport
from programme_suitability.rpl_report import _skills_radar

from .screening import DEFAULT_RULE, screen_module


def question(code, hard_count=1):
    return {'id': code, 'code': code, 'kind': {'K': 'Knowledge', 'S': 'Skill', 'B': 'Behaviour'}[code[0]],
            'standard': 'ST0612', 'standardVersion': '1.0', 'description': code,
            'weight': {'hard_weight': str(40 * hard_count), 'total_weight': str(40 * hard_count or 20),
                       'hard_count': hard_count, 'mapping_count': hard_count or 1}}


def module(identifier, *questions):
    return {'id': identifier, 'name': identifier, 'status': 'ready', 'revisionId': f'{identifier}-revision',
            'ksbs': list(questions)}


def stable(code):
    return f'st0612-v1-0-{code}'


CURRICULUM = {'status': 'ready', 'programmeId': 'MM_L6', 'coverageScope': 'cohort', 'cohortId': 'fixture',
              'modules': [module('Strategy', question('K1'), question('S1')),
                          module('Campaigns', question('K1'), question('B1')),
                          module('Research', question('K2'), question('S2'), question('B1', 0))]}


class RadarAutosaveTests(TestCase):
    databases = {'default', 'enrolment'}
    request = tests_plr_uln.AdminUlnTests.request

    def setUp(self):
        self.learner = EnrolmentUser.objects.create(username='Synthetic Radar Learner',
            learner_type='apprenticeship', programme_status='Onboarding')
        self.scope = {'learner_kind': 'apprenticeship', 'learner_id': self.learner.pk}
        WizardPlr.objects.create(**self.scope, uln='0123456789')
        WizardPlrRecord.objects.create(**self.scope, record_ref='qualification', subject='Synthetic Award', record_type='Manual')
        self.note = {'note': 'Retained evidence note', 'evidenceFiles': ['fixture.pdf'],
                     'actionPlan': {'text': 'Keep the action'}}
        self.draft = dict(skillsRadar={'standardId': 'standard:st0612-v1-0', 'assessments': {
            stable('K1'): {'level': 'never', **self.note}, stable('S1'): {'level': 'mastery'},
            stable('B1'): {'level': 'expert'}, stable('K2'): {'level': 'never'}, stable('S2'): {'level': 'expert'},
        }}, yourModulesProposal={'contextKey': 'previous-provisional'}, programmeChangeRevision=4)
        ExtendedIlr.objects.create(**self.scope, wizard_draft=self.draft)
        self.report = SuitabilityRplReport.objects.create(**self.scope, context_key='approved',
            status='finalised', report_reference='SYNTHETIC-APPROVED', relevant_prior_learning=True,
            reduction_justified=True, source_snapshot={'skillsRadar': {'version': 'reviewed'}}, source_snapshot_hash='reviewed')
        self.reduction = SuitabilityRplReduction.objects.create(report=self.report, module_id='Strategy',
            module_title='Strategy', planned_hours=30, reduced_hours=5, ksb_codes=['K1'], evidence='Reviewed evidence')
        self.review = {'learnerFinishCompleted': True, 'yourModulesProposal': {'saved': {'approvedModule': 'Strategy'}},
                       'trainingPlanApproval': {'status': 'approved'}}
        self.assessment = Assessment.objects.create(**self.scope, configuration_version=1, configuration={}, review=self.review)
        for target, value in [('enrolment_api.eligibility_prefill.verified_application', None),
                              ('enrolment_api.skills_radar.service.published', (None, {})),
                              ('enrolment_api.skills_radar.curriculum_impact.learner_curriculum', CURRICULUM)]:
            patcher = patch(target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def save(self, levels, *, role='learner', revision=4, include_impact=True):
        return self.request({'mergeDraft': True, 'skillsRadarAutosave': True, 'includeRadarImpact': include_impact,
            'draft': {'programmeChangeRevision': revision, 'skillsRadar': {'assessments': {
                stable(code): level for code, level in levels.items()}}}}, role)

    def result(self, response):
        self.assertEqual(response.status_code, 200, response.content.decode())
        return json.loads(response.content)

    def statuses(self, response):
        return {item['id']: item['screening']['status'] for item in response['radarImpact']['modules']}

    def test_repeated_changes_project_latest_answers_and_preserve_formal_decisions(self):
        for levels, expected in [({'K1': 'champion'}, ['potential', 'potential', 'none']),
                                 ({'K1': 'never'}, ['none', 'none', 'none']),
                                 ({'K1': 'expert'}, ['potential', 'potential', 'none']),
                                 ({'S1': 'rarely'}, ['none', 'potential', 'none']),
                                 ({'S1': 'mastery', 'B1': 'never'}, ['potential', 'none', 'none']),
                                 ({'B1': 'champion'}, ['potential', 'potential', 'none'])]:
            payload = self.result(self.save(levels))
            self.assertEqual(self.statuses(payload), dict(zip(('Strategy', 'Campaigns', 'Research'), expected)))
            for code, level in levels.items():
                self.assertEqual(WizardKsbAssessment.objects.get(**self.scope, ksb_id=stable(code)).level, level)
            self.assertIsNone(payload['draft']['yourModulesProposal'])
        for role in ('learner', 'admin'):
            reopened = self.result(self.request(role=role))['draft']
            self.assertEqual(reopened['skillsRadar']['assessments'][stable('K1')],
                             {'ksbId': stable('K1'), 'level': 'expert', **self.note})
            self.assertEqual(reopened['skillsRadar']['assessments'][stable('B1')]['level'], 'champion')
            self.assertEqual(reopened['plr']['records'][0]['subject'], 'Synthetic Award')
        self.report.refresh_from_db()
        self.reduction.refresh_from_db()
        self.assessment.refresh_from_db()
        self.assertEqual(self.report.source_snapshot, {'skillsRadar': {'version': 'reviewed'}})
        self.assertTrue(self.report.reduction_justified)
        self.assertEqual(self.reduction.reduced_hours, 5)
        self.assertEqual(self.assessment.review, self.review)
        persisted = ExtendedIlr.objects.get(**self.scope).wizard_draft
        current_evidence = _skills_radar({}, persisted, 'MM_L6', 'apprenticeship', self.learner.pk)
        scores = {item['id']: item['score'] for item in current_evidence['items']}
        self.assertEqual(scores[stable('K1')], 7)
        self.assertEqual(scores[stable('B1')], 9)

    def test_rejects_an_invalid_level_stale_programme_and_staff_update(self):
        for response, status in [(self.save({'K1': 'invalid'}), 400),
                                 (self.save({'K1': 'expert'}, revision=3), 409),
                                 (self.save({'K1': 'expert'}, role='staff'), 403)]:
            self.assertEqual(response.status_code, status, response.content)
        self.assertEqual(ExtendedIlr.objects.get(**self.scope).wizard_draft, self.draft)

    def test_a_failed_module_read_leaves_the_committed_answer_available_for_retry(self):
        with patch('enrolment_api.skills_radar.curriculum_impact.learner_curriculum', side_effect=OperationalError('read failed')):
            saved = self.result(self.save({'K1': 'mastery'}))
        self.assertIsNone(saved['radarImpact'])
        self.assertEqual(self.result(self.request(role='learner'))['draft']['skillsRadar']['assessments'][stable('K1')]['level'], 'mastery')

    def test_rechecks_all_evidence_under_the_configured_rule(self):
        rule = {**DEFAULT_RULE, 'minimumQualifyingRating': 6, 'maximumQualifyingRating': 8}
        record = module('triple', question('K1', 3), question('S1'), question('B1'), question('S2', 0))
        levels = {stable('K1'): 'proficient', stable('S1'): 'expert', stable('B1'): 'mastery', stable('S2'): 'mastery'}
        self.assertEqual(screen_module(record, levels, rule)['qualifyingCodes'], ['K1', 'S1', 'B1'])
        levels[stable('K1')] = 'never'
        self.assertEqual(screen_module(record, levels, rule)['status'], 'potential')
        levels[stable('S1')] = 'champion'
        self.assertEqual(screen_module(record, levels, rule)['status'], 'none')

    def test_counts_distinct_hard_ids_and_fails_closed_for_unverified_mappings(self):
        repeated = {**question('S1'), 'id': 'K1'}
        levels = {stable('K1'): 'consistently', stable('S1'): 'champion', stable('B1'): 'mastery'}
        record = module('shared', question('K1', 3), repeated, question('B1', 0))
        self.assertEqual(screen_module(record, levels, DEFAULT_RULE), {'status': 'none', 'qualifyingCodes': ['S1']})
        record['ksbs'][2]['weight'].pop('hard_weight')
        self.assertEqual(screen_module(record, levels, DEFAULT_RULE)['status'], 'unavailable')
