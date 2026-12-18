"""Synthetic evidence and final outbound AI requests; in-memory database only."""
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase, override_settings

from enrolment_api.models import WizardPlrRecord
from enrolment_api.extended_ilr_validation import validate_cv_programme_understanding
from .rpl_report import (
    CvExtractionUnavailable, _ai_input, _current_programme_understanding,
    _plr_evidence, _private_cv_text, _rpl_analysis_payload, _stream_result,
    _validate_finalisation, ReportInputError, generate_ai_justification,
    generate_rpl_evidence_analysis,
)


class AiEvidencePipelineTests(TestCase):
    databases = {'default', 'enrolment'}

    def _cv_report(self):
        return SimpleNamespace(
            learner_kind='apprenticeship', learner_id=9001,
            source_snapshot={'learner': {'name': 'Synthetic Learner'},
                'programme': {'name': 'Synthetic programme'},
                'trainingPlan': {'source': 'programme_structure', 'available': True, 'plannedHours': '521.01',
                    'modules': [{'moduleId': '1', 'title': 'Commercial Intelligence',
                                 'plannedHours': '521.01', 'authoritativeKsbMappings': [{'code': 'K1'}]}]},
                'programmeUnderstanding': [{'answer': 'Synthetic programme understanding', 'source': 'wizard.cvJob'}],
                'jobDescription': {'answer': 'Synthetic role description', 'source': 'wizard.cvJob'},
                'skillsRadar': {'items': [{'code': 'K1', 'score': 5, 'description': 'Declared knowledge'}]},
                'evidence': {'cv': {'status': 'provided', 'experience': 'Declared experience', 'sourceDocuments': [{
                    'id': 'cv-1', 'kind': 'cv', 'container': 'evidence-approved',
                    'blobName': 'private/cv.pdf', 'filename': 'cv.pdf'}]},
                    'plr': {'records': [{'subject': 'Synthetic prior learning'}]}}},
            source_snapshot_hash='frozen-hash', source_versions={'rplAssessment': {
                'originalHours': '521.01', 'reductionHours': '131.53',
                'remainingHours': '389.48', 'reductionPercentage': '25.25'}},
            relevant_prior_learning=True, reduction_justified=True,
            assessor_evidence_review='Synthetic assessor review', no_reduction_reason='',
            reductions=SimpleNamespace(all=lambda: []),
            cv_source_document_id='cv-1', cv_source_container='evidence-approved',
            cv_source_blob_name='private/cv.pdf', cv_source_blob_hash='',
            cv_extractor_version='', cv_extraction_acknowledged=False,
        )

    @patch('programme_suitability.rpl_report._current_cv_extraction', return_value={'status': 'ready'})
    @patch('programme_suitability.rpl_report._private_cv_text', return_value='Synthetic verified CV experience')
    def test_extracted_cv_text_reaches_rpl_ai_with_frozen_provenance(self, _text, _state):
        payload = _ai_input(self._cv_report(), 'rpl')
        self.assertEqual(payload['cvEvidence']['extractedText'], 'Synthetic verified CV experience')
        self.assertFalse(payload['cvEvidence']['preliminary'])
        self.assertEqual(payload['evidenceProvenance']['sourceSnapshotHash'], 'frozen-hash')
        self.assertEqual(payload['assessmentReview']['reductionPercentage'], '25.25')

    @override_settings(SUITABILITY_RPL_AI_ENABLED=True, OPENAI_API_KEY='synthetic-key', OPENAI_MODEL='synthetic-model')
    @patch('openai.OpenAI')
    def test_rpl_justification_supports_selected_reduction_while_analysis_stays_independent(self, client):
        report = self._cv_report()
        report.reductions = SimpleNamespace(all=lambda: [SimpleNamespace(
            module_title='Commercial Intelligence', planned_hours=521.01,
            reduced_hours=131.53, ksb_codes=['K1'],
            evidence='Learner-declared prior campaign work; verification pending',
            assessor_comments='Assessor proposes partial overlap',
        )])
        with patch('programme_suitability.rpl_report._private_cv_text',
                   side_effect=CvExtractionUnavailable('Unsupported PNG CV')), \
             patch('programme_suitability.rpl_report._current_cv_extraction',
                   return_value={'status': 'unsupported'}):
            generate_ai_justification(report, 'rpl', stream=True)
            request = client.return_value.chat.completions.create.call_args.kwargs
            self.assertTrue(request['stream'])
            self.assertIn('drafting assistant for the assessor', request['messages'][0]['content'])
            self.assertIn('supporting the selected reduction', request['messages'][1]['content'])
            self.assertIn('Commercial Intelligence: 131.53 hours', request['messages'][1]['content'])
            self.assertIn('verification pending', request['messages'][1]['content'])
            self.assertIn('Synthetic prior learning', request['messages'][1]['content'])
            self.assertIn('Declared knowledge', request['messages'][1]['content'])
            self.assertIn('Synthetic programme understanding', request['messages'][1]['content'])
            self.assertIn('exact outstanding verification', request['messages'][1]['content'])
            generate_rpl_evidence_analysis(report, stream=True)
            independent = client.return_value.chat.completions.create.call_args.kwargs['messages'][1]['content']
            self.assertNotIn('assessorEvidenceReview', independent)
            self.assertNotIn('reductionJustified', independent)
            self.assertNotIn('131.53 hours', independent)

    @override_settings(SUITABILITY_RPL_AI_ENABLED=True, OPENAI_API_KEY='synthetic-key', OPENAI_MODEL='synthetic-model')
    @patch('openai.OpenAI')
    def test_suitability_prompt_supports_programme_alignment_without_approval(self, client):
        report = self._cv_report()
        report.source_snapshot['learner']['jobTitle'] = 'Synthetic Project Officer'
        report.source_snapshot['learner']['responsibilities'] = ['Plans supervised projects']
        report.source_snapshot['evidence']['cv'] = {'status': 'not_provided'}
        generate_ai_justification(report, 'suitability', stream=True)
        request = client.return_value.chat.completions.create.call_args.kwargs
        self.assertIn('balanced, supportive assessment', request['messages'][0]['content'])
        self.assertIn('Do not approve the outcome', request['messages'][1]['content'])
        self.assertIn('Plans supervised projects', request['messages'][1]['content'])
        self.assertIn('Synthetic programme understanding', request['messages'][1]['content'])
        self.assertIn('No approved CV document', request['messages'][1]['content'])

    @patch('programme_suitability.rpl_report._current_cv_extraction', return_value={'status': 'unsupported'})
    @patch('programme_suitability.rpl_report._private_cv_text', side_effect=CvExtractionUnavailable('Unsupported PNG CV'))
    def test_unsupported_cv_yields_explicitly_preliminary_ai_payload(self, _text, _state):
        payload = _ai_input(self._cv_report(), 'rpl')
        self.assertEqual(payload['cvEvidence']['extractedText'], '')
        self.assertTrue(payload['cvEvidence']['preliminary'])
        self.assertIn('Unsupported PNG CV', payload['cvEvidence']['extractionWarning'])
        self.assertEqual(payload['assessmentReview']['reductionHours'], '131.53')
        self.assertEqual(payload['plr']['records'][0]['subject'], 'Synthetic prior learning')

    @override_settings(SUITABILITY_RPL_AI_ENABLED=True, OPENAI_API_KEY='synthetic-key', OPENAI_MODEL='synthetic-model')
    @patch('openai.OpenAI')
    def test_all_three_streaming_operations_use_available_evidence_for_each_cv_state(self, client):
        for state, status, failure in (
            ('ready', 'ready', None),
            ('unsupported', 'unsupported', CvExtractionUnavailable('Unsupported PNG CV')),
            ('failed', 'failed', CvExtractionUnavailable('PDF text extraction failed')),
            ('missing', 'not_provided', None),
        ):
            with self.subTest(state=state):
                report = self._cv_report()
                if state == 'missing':
                    report.source_snapshot['evidence']['cv'] = {'status': 'not_provided', 'experience': 'Declared experience'}
                with patch('programme_suitability.rpl_report._current_cv_extraction', return_value={'status': status}), \
                     patch('programme_suitability.rpl_report._private_cv_text',
                           side_effect=failure, return_value='Verified synthetic CV text') as extract:
                    for operation in ('suitability', 'rpl-analysis', 'rpl'):
                        if operation == 'rpl-analysis':
                            _provider, payload, _model = generate_rpl_evidence_analysis(report, stream=True)
                            cv_text = payload['privateCvText']
                        else:
                            _provider, payload, _model = generate_ai_justification(report, operation, stream=True)
                            cv_text = payload['cvEvidence']['extractedText']
                        self.assertTrue(client.return_value.chat.completions.create.call_args.kwargs['stream'])
                        self.assertEqual(bool(cv_text), state == 'ready')
                        self.assertEqual(payload['preliminary'] if operation == 'rpl-analysis'
                                         else payload['cvEvidence']['preliminary'], state != 'ready')
                        self.assertEqual(payload['cvExtractionStatus'] if operation == 'rpl-analysis'
                                         else payload['cvEvidence']['extractionStatus'], status)
                        self.assertIn('Synthetic prior learning', json.dumps(payload))
                        self.assertIn('Declared knowledge', json.dumps(payload))
                        self.assertIn('Synthetic programme understanding', json.dumps(payload))
                    if state == 'missing':
                        extract.assert_not_called()

    def test_incomplete_evidence_is_preliminary_and_does_not_claim_cv_review(self):
        report = self._cv_report()
        report.source_snapshot['evidence'] = {'cv': {'status': 'not_provided'}, 'plr': {'status': 'not_available', 'records': []}}
        report.source_snapshot['skillsRadar'] = {'items': []}
        suitability = _ai_input(report, 'suitability')
        analysis = _rpl_analysis_payload(report)
        rpl = _ai_input(report, 'rpl')
        self.assertTrue(suitability['cvEvidence']['preliminary'])
        self.assertTrue(analysis['preliminary'])
        self.assertTrue(rpl['cvEvidence']['preliminary'])
        self.assertFalse(analysis['privateCvText'])
        self.assertIn('No approved CV', analysis['extractionWarning'])
        result = _stream_result(report, 'rpl', rpl, 'synthetic-model',
            json.dumps({'justification': 'The remaining evidence is insufficient to support the proposed reduction. The assessor must verify the prior learning claims.'}),
            'stop', None)
        self.assertTrue(result['metadata']['preliminary'])
        self.assertTrue(result['justification'].startswith('No CV document was available'))
        reviewed = _stream_result(report, 'rpl-analysis', analysis, 'synthetic-model', json.dumps({
            'overallOutcome': 'insufficient-evidence',
            'reasoning': 'The available records do not verify complete module coverage.',
            'modules': [{'moduleId': '1', 'wholeModuleReductionRecommended': False,
                         'evidenceSufficiency': 'insufficient', 'supportingEvidence': [],
                         'missingEvidence': ['Independent verification needed'],
                         'explanation': 'Module overlap is not established.'}],
            'evidenceGaps': [], 'warnings': [],
        }), 'stop', None)
        self.assertTrue(reviewed['metadata']['preliminary'])
        self.assertIn('CV document not independently reviewed.', reviewed['recommendation']['evidenceGaps'])

    def test_selected_reduction_rejects_opposing_draft_but_allows_cautious_support(self):
        report = self._cv_report()
        report.source_snapshot['evidence']['cv'] = {'status': 'not_provided'}
        payload = _ai_input(report, 'rpl')
        with self.assertRaisesRegex(ReportInputError, 'contradicts the assessor-selected'):
            _stream_result(report, 'rpl', payload, 'synthetic-model', json.dumps({
                'justification': 'The full training plan remains unchanged because no reduction was recorded.'
            }), 'stop', None)
        result = _stream_result(report, 'rpl', payload, 'synthetic-model', json.dumps({
            'justification': ('The assessor selected a partial reduction for Commercial Intelligence based on declared campaign work. '
                              'Independent verification of the claimed module overlap is still required before approval.')
        }), 'stop', None)
        self.assertTrue(result['metadata']['preliminary'])
        self.assertIn('selected a partial reduction', result['justification'])
        self.assertIn('verification', result['justification'])

    def test_preliminary_ai_does_not_bypass_human_approval_or_cv_acknowledgement(self):
        report = self._cv_report()
        report.source_snapshot['evidence']['cv']['status'] = 'provided'
        report.suitability_outcome = 'suitable'
        report.suitability_justification = 'A reviewed synthetic suitability narrative.'
        report.suitability_reviewed_at = None
        report.rpl_justification = 'A preliminary synthetic RPL narrative.'
        report.rpl_reviewed_at = None
        report.rpl_ai_metadata = {'preliminary': True, 'cvEvidenceVersion': {}}
        with patch('programme_suitability.rpl_report._private_cv_text', side_effect=CvExtractionUnavailable('Unsupported PNG CV')):
            with self.assertRaisesRegex(CvExtractionUnavailable, 'Unsupported PNG CV'):
                _validate_finalisation(report, [])
        report.cv_extraction_acknowledged = True
        with self.assertRaisesRegex(ReportInputError, 'Review and approve the programme suitability'):
            _validate_finalisation(report, [])

    def test_preliminary_output_rejects_false_claim_of_cv_review(self):
        report = self._cv_report()
        report.source_snapshot['evidence']['cv'] = {'status': 'not_provided'}
        for operation in ('suitability', 'rpl'):
            with self.subTest(operation=operation):
                payload = _ai_input(report, operation)
                with self.assertRaisesRegex(ReportInputError, 'claimed to examine a CV'):
                    _stream_result(report, operation, payload, 'synthetic-model',
                        json.dumps({'justification': 'The CV demonstrates verified competence in this module.'}),
                        'stop', None)

    def test_current_cv_answers_win_and_legacy_answers_are_read_only_fallback(self):
        legacy = {'understanding': {'programmeUnderstanding': 'Historic answer',
                                    'careerProgression': 'Historic progression'},
                  'additionalInformation': {'jobRoleRelevance': 'Historic role'}}
        validate_cv_programme_understanding(legacy, {})
        custom = {'custom': {'cf_understanding_of_the_programme': 'CV understanding',
                             'cf_career_progression': 'CV progression',
                             'cf_job_role_and_the_programme': 'CV role'}}
        validate_cv_programme_understanding({}, custom)
        current = _current_programme_understanding(custom, legacy)
        self.assertEqual([item['answer'] for item in current], ['CV understanding', 'CV progression', 'CV role'])
        self.assertTrue(all('.custom.' in item['source'] for item in current))
        with self.assertRaisesMessage(ValueError, 'cvJob.programmeUnderstanding'):
            validate_cv_programme_understanding(legacy, {'cvJob': {'programmeUnderstanding': ''}})
        validate_cv_programme_understanding({}, {'cvJob': {
            'programmeUnderstanding': 'Current answer', 'careerProgression': 'Current progression',
            'jobRoleRelevance': 'Current role',
        }})

    def test_plr_records_are_claims_and_attachment_paths_are_private(self):
        for number in range(5):
            WizardPlrRecord.objects.create(
                learner_kind='apprenticeship', learner_id=9001, record_ref=f'prior-{number}',
                record_type='Imported' if number == 0 else 'Manual',
                qualification_type='Certificate', subject=f'Synthetic subject {number}',
                level='3', evidence=[{'id': f'file-{number}', 'contentType': 'application/pdf',
                                      'container': 'approved', 'blobName': f'private/path-{number}'}],
            )
        payload = _plr_evidence('apprenticeship', 9001)
        self.assertEqual(len(payload['records']), 5)
        self.assertEqual(payload['records'][0]['provenance'], 'imported_record_unverified')
        self.assertTrue(all(row['verificationStatus'] == 'unverified' for row in payload['records']))
        self.assertEqual(payload['records'][0]['evidence'][0]['status'], 'provided_unverified')
        self.assertNotIn('private/path', json.dumps(payload))

    @override_settings(SUITABILITY_RPL_AI_ENABLED=True, OPENAI_API_KEY='synthetic-key', OPENAI_MODEL='synthetic-model')
    @patch('openai.OpenAI')
    def test_three_final_requests_share_frozen_evidence_without_prices(self, openai_client):
        plr = {'status': 'available', 'records': [{
            'sourceId': f'prior-{n}', 'subject': f'Synthetic subject {n}',
            'verificationStatus': 'unverified', 'evidence': [],
        } for n in range(5)]}
        snapshot = {
            'capturedAt': '2026-12-01T10:00:00+00:00',
            'learner': {'jobTitle': 'Project Officer', 'responsibilities': ['Plans synthetic projects']},
            'programme': {'id': 'SYN-L4', 'name': 'Synthetic Level 4'},
            'programmeUnderstanding': [{'answer': 'I understand the programme', 'source': 'ExtendedIlr.wizard_draft.cvJob'}],
            'jobDescription': {'answer': 'Plans synthetic projects', 'source': 'ExtendedIlr.wizard_draft.cvJob'},
            'programmeSuitability': {'responses': []},
            'skillsRadar': {'items': [{'code': 'K1', 'score': 6}], 'catalogueVersion': 'v1'},
            'evidence': {'plr': plr, 'cv': {'status': 'not_provided', 'experience': 'Prior project work',
                                           'experienceSource': 'WizardCvJob.experience_text'},
                         'qualifications': {'status': 'not_provided', 'items': []}},
            'trainingPlan': {'source': 'programme_structure', 'available': False, 'plannedHours': None,
                             'pricing': {'originalPrice': '9999'}, 'modules': [{
                                 'moduleId': 'm1', 'title': 'Planning', 'plannedHours': None,
                                 'content': 'Plan work', 'authoritativeKsbMappings': [{'code': 'K1'}],
                                 'originalTrainingContent': [{'week': 1, 'content': 'Plan a work package'}],
                             }]},
        }
        report = SimpleNamespace(
            source_snapshot=snapshot, source_snapshot_hash='frozen-hash',
            source_versions={'wizardLayoutVersion': 32, 'plrEvidenceHash': 'plr-hash',
                             'rplAssessment': {'originalHours': None, 'reductionHours': '0',
                                               'originalPrice': '9999', 'confirmedDiscount': '100'}},
            learner_kind='apprenticeship', learner_id=9001, relevant_prior_learning=False,
            reduction_justified=False, assessor_evidence_review='Reviewed synthetic claim',
            no_reduction_reason='No verified module equivalence',
            reductions=SimpleNamespace(all=lambda: []),
            cv_source_document_id='', cv_source_blob_hash='', cv_source_container='',
            cv_source_blob_name='', cv_extractor_version='', cv_extraction_acknowledged=False,
        )
        generate_ai_justification(report, 'suitability', stream=True)
        suitability = json.loads(openai_client.return_value.chat.completions.create.call_args.kwargs[
            'messages'][1]['content'].split('Evidence JSON:\n', 1)[1])
        generate_rpl_evidence_analysis(report, stream=True)
        analysis = json.loads(openai_client.return_value.chat.completions.create.call_args.kwargs[
            'messages'][1]['content'].split('Evidence for analysis:\n', 1)[1])
        generate_ai_justification(report, 'rpl', stream=True)
        justification = json.loads(openai_client.return_value.chat.completions.create.call_args.kwargs[
            'messages'][1]['content'].split('Evidence JSON:\n', 1)[1])

        self.assertEqual(suitability['programmeRequirements'][0]['content'], 'Plan work')
        self.assertEqual(suitability['programmeRequirements'][0]['originalTrainingContent'][0]['week'], 1)
        self.assertEqual(suitability['evidenceProvenance']['sourceSnapshotHash'], 'frozen-hash')
        self.assertTrue(suitability['skillsRadarIsSelfAssessment'])
        self.assertEqual(len(analysis['plr']['records']), 5)
        self.assertEqual(analysis['trainingPlan']['modules'][0]['plannedHours'], None)
        self.assertEqual(analysis['trainingPlan']['modules'][0]['plannedHoursStatus'], 'missing')
        self.assertEqual(analysis['trainingPlan']['modules'][0]['originalTrainingContent'][0]['content'], 'Plan a work package')
        self.assertIn('evidence.plr.record.prior-0', {ref['id'] for ref in analysis['evidenceReferences']})
        self.assertEqual(len(justification['plr']['records']), 5)
        self.assertEqual(justification['assessmentReview']['reductionHours'], '0')
        for outbound in (suitability, analysis, justification):
            text = json.dumps(outbound)
            self.assertNotIn('originalPrice', text)
            self.assertNotIn('confirmedDiscount', text)
            self.assertNotIn('9999', text)
