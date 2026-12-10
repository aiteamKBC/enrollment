import copy
import json
from datetime import datetime, timezone as utc
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.db import DatabaseError, connection, transaction
from django.test import RequestFactory, TestCase
from django.utils import timezone
from enrolment_api.models import ExtendedIlr, WizardKsbAssessment
from learner_api.models import EnrolmentUser, LearnerProfile, TrainingPlanDocument
from personal_calendar.models import LearningCalendar, LearningCalendarRevision
from .catalog_models import CatalogProgramme, CatalogCohort
from .configuration import defaults
from .models import Assessment, SuitabilityRplReport
from .programme_assignment import sync_confirmed_programme_to_learner, CATALOGUE_NAMES
from . import programme_change as service
from .programme_change_views import programme_change
from .tests import answers
from .scoring import calculate


class ProgrammeChangeTests(TestCase):
    databases = {'default', 'enrolment'}

    def setUp(self):
        self.factory = RequestFactory()
        self.programmes, self.cohorts = {}, {}
        for identifier, code in service.enrolment_catalogue.PROGRAMME_CODES.items():
            programme = CatalogProgramme.objects.create(code=code, name=CATALOGUE_NAMES[identifier], level=int(identifier[-1]), total_cost=6000, epa_cost=500)
            self.programmes[identifier] = programme
            self.cohorts[identifier] = CatalogCohort.objects.create(programme=programme, name='Feb 2027', start_date='2027-01-15', training_end_date='2028-01-31', epa_period=3, epa_unit='months')
        self.source = EnrolmentUser(id=7101, username='Isolated programme-change learner', email='programme-change@example.invalid',
            learner_type='apprenticeship', programme_status='Onboarding', status='FullUser', onboarding_status='Not started')
        EnrolmentUser.all_learners.bulk_create([self.source])
        self.profile = LearnerProfile(id=7201, enrolment_id=self.source.pk, email=self.source.email, full_name=self.source.username,
            lifecycle_status='inactive', learner_type='apprenticeship', programme='', programme_status='Onboarding', cohort='', group_name='', learning_plan=[])
        LearnerProfile.objects.bulk_create([self.profile])
        config = defaults()
        responses = answers(config, 'marketing', (3,))
        self.row = Assessment.objects.create(learner_kind='apprenticeship', learner_id=self.source.pk,
            configuration_version=1, configuration=config, pathway='marketing', responses=responses,
            result=calculate(config, 'marketing', responses, complete=True), selected_programme='ME_L4',
            original_preference='ME_L4', revision=2, programme_selection_source='LEARNER_ALTERNATIVE',
            alternative_selection_reason='Saved original reason', review_status='PENDING_ADMISSIONS_REVIEW',
            confirmed_at=datetime(2026, 11, 15, 12, tzinfo=utc.utc), selection_confirmed_at=timezone.now())
        with transaction.atomic():
            sync_confirmed_programme_to_learner(self.row)
        self.original = copy.deepcopy({key: getattr(self.row, key) for key in ('configuration', 'responses', 'result', 'confirmed_at', 'original_preference')})
        self.draft = ExtendedIlr.objects.create(learner_kind='apprenticeship', learner_id=self.source.pk, learner_name=self.source.username,
            answers={'understanding': {'programmeUnderstanding': 'Old programme understanding', 'careerProgression': 'Career evidence'},
                     'additionalInformation': {'jobRoleRelevance': 'Old job alignment'}, 'eligibility': {'countryOfResidence': 'UK'}},
            wizard_draft={'skillsRadar': {'standardId': 'old', 'assessments': {'old-question': {'ksbId': 'old-question', 'level': 'mastery', 'evidenceFiles': ['preserved-evidence']}}},
                          'yourModulesProposal': {'contextKey': 'old', 'complete': True, 'selections': [{'moduleId': 'old', 'deliveryId': 'old-delivery'}]},
                          'cvJob': {'experienceText': 'Keep CV evidence', 'hasFieldQualification': True, 'highestFieldQualification': 'Old programme field'},
                          'plr': {'uln': '1234567890', 'records': []}, 'policies': {'acknowledged': {'policy': True}},
                          'completedContentSteps': {'introduction': True, 'programme-suitability': True, 'skills-radar': True, 'your-modules': True},
                          'personalDetails': {'firstName': 'Preserved'}, 'custom': {'unrelated': 'keep'}})
        WizardKsbAssessment.objects.create(learner_kind='apprenticeship', learner_id=self.source.pk, ksb_id='old-question', level='mastery', score=9, note='Original note', evidence_files=['original-file'])
        self.calendar = LearningCalendar.objects.create(learner_kind='apprenticeship', learner_id=self.source.pk, academic_fingerprint='old',
            academic_snapshot={'programmeId': str(self.programmes['ME_L4'].pk), 'deliveries': [{'id': 'old-delivery'}]},
            preferences={'coaching:2027-02': {'status': 'unverified_preference', 'requirement': {'programmeId': 'old', 'deliveryId': 'old-delivery'}}}, monthly_day=22, monthly_time='11:30')

    def request(self, data=None, method='PUT', owner=None, role='learner'):
        request = self.factory.get('/') if method == 'GET' else self.factory.put('/', json.dumps(data), content_type='application/json')
        request.login_account = SimpleNamespace(is_active=True, role=role, subject_type='learner', subject_id=owner or self.source.pk)
        request._dont_enforce_csrf_checks = True
        return programme_change(request, kind='apprenticeship', learner_id=self.source.pk)

    def body(self, selected='MM_L6'):
        preview = self.request(method='GET')
        self.assertEqual(preview.status_code, 200, preview.content)
        data = json.loads(preview.content)
        return {'revision': data['revision'], 'currentProgramme': data['currentProgramme'], 'selectedProgramme': selected,
                'token': data['token'], 'acknowledged': True, 'requestId': str(uuid4()),
                **({'alternativeSelectionReason': 'Isolated learner alternative programme preference.'} if selected != data['recommendedProgramme'] else {})}

    def test_change_preserves_assessment_and_unrelated_evidence_archives_dependencies_atomically(self):
        before_prefs = copy.deepcopy(self.calendar.preferences)
        response = self.request(self.body())
        self.assertEqual(response.status_code, 200, response.content)
        self.row.refresh_from_db(); self.source.refresh_from_db(); self.profile.refresh_from_db(); self.draft.refresh_from_db(); self.calendar.refresh_from_db()
        self.assertEqual({key: getattr(self.row, key) for key in self.original}, self.original)
        self.assertEqual(self.row.selected_programme, 'MM_L6')
        self.assertEqual(self.source.programme, self.programmes['MM_L6'].name)
        self.assertEqual(self.profile.cohort_id, str(self.cohorts['MM_L6'].pk))
        self.assertEqual(self.profile.group_name, '')
        self.assertIsNone(self.source.learning_plan)
        self.assertEqual(self.profile.learning_plan, [])
        self.assertEqual(self.draft.wizard_draft['skillsRadar']['assessments'], {})
        self.assertIsNone(self.draft.wizard_draft['yourModulesProposal'])
        self.assertEqual(self.draft.wizard_draft['completedContentSteps'], {'introduction': True})
        self.assertEqual(self.draft.wizard_draft['personalDetails']['firstName'], 'Preserved')
        self.assertEqual(self.draft.wizard_draft['cvJob']['experienceText'], 'Keep CV evidence')
        self.assertEqual(self.draft.answers['understanding']['careerProgression'], '')
        self.assertEqual(self.draft.answers['understanding']['programmeUnderstanding'], '')
        self.assertEqual(self.draft.wizard_draft['plr']['uln'], '1234567890')
        self.assertEqual(self.calendar.preferences, {})
        self.assertIsNone(self.calendar.monthly_day)
        self.assertEqual(LearningCalendarRevision.objects.get().preferences, before_prefs)
        archive = next(event['archive'] for event in self.row.history if event['action'] == 'PROGRAMME_CHANGED')
        self.assertEqual(archive['draft']['skillsRadar']['assessments']['old-question']['level'], 'mastery')
        self.assertEqual(archive['radarProjection'][0]['note'], 'Original note')
        self.assertEqual(archive['calendar']['preferences'], before_prefs)
        self.assertIsNone(WizardKsbAssessment.objects.get().level)
        self.assertFalse(self.row.review['cohortReview']['yourModulesReviewed'])
        self.assertEqual(service.stale_draft_message('apprenticeship', self.source.pk, {'programmeChangeRevision': self.row.revision}), None)
        self.assertIn('programme changed', service.stale_draft_message('apprenticeship', self.source.pk, {'skillsRadar': {}}))

    def test_original_allowed_options_and_reverse_change(self):
        options = json.loads(self.request(method='GET').content)
        self.assertEqual({p['id'] for p in options['options']}, {'ME_L4', 'MM_L6'})
        self.assertEqual(self.request(self.body()).status_code, 200)
        self.assertEqual(self.request(self.body('ME_L4')).status_code, 200)
        self.row.refresh_from_db()
        self.assertEqual(self.row.selected_programme, 'ME_L4')
        self.assertEqual(self.row.result, self.original['result'])
        self.assertEqual(len([h for h in self.row.history if h['action'] == 'PROGRAMME_CHANGED']), 2)

    def test_alternative_change_keeps_existing_reason_requirement(self):
        self.assertEqual(self.request(self.body()).status_code, 200)
        body = self.body('ME_L4'); body.pop('alternativeSelectionReason')
        self.assertEqual(self.request(body).status_code, 400)
        self.assertEqual(self.request({**body, 'alternativeSelectionReason': 'My job responsibilities fit this eligible alternative.'}).status_code, 200)

    def test_get_cancel_and_same_programme_are_read_only(self):
        before = list(Assessment.objects.values())
        self.request(method='GET')
        self.assertEqual(list(Assessment.objects.values()), before)
        self.assertEqual(self.request(self.body('ME_L4')).status_code, 200)
        self.assertEqual(list(Assessment.objects.values()), before)
        self.calendar.refresh_from_db(); self.assertTrue(self.calendar.preferences)

    def test_duplicate_and_concurrent_confirmations(self):
        payload = self.body()
        self.assertEqual(self.request(payload).status_code, 200)
        self.assertEqual(self.request(payload).status_code, 200)
        self.assertEqual(self.request({**payload, 'requestId': str(uuid4())}).status_code, 409)
        self.assertEqual(len([h for h in Assessment.objects.get().history if h['action'] == 'PROGRAMME_CHANGED']), 1)
        self.assertEqual(LearningCalendarRevision.objects.count(), 1)

    def test_requires_ownership_eligible_target_and_acknowledgement(self):
        payload = self.body()
        self.assertEqual(self.request(payload, owner=999).status_code, 404)
        self.assertEqual(self.request(payload, role='employer').status_code, 404)
        self.assertEqual(self.request({**payload, 'acknowledged': False}).status_code, 400)
        self.assertEqual(self.request({**payload, 'selectedProgramme': 'PCP_L6'}).status_code, 400)
        self.assertEqual(self.request({**payload, 'responses': {}}).status_code, 400)
        self.assertEqual(Assessment.objects.get().selected_programme, 'ME_L4')

    def test_stale_preferences_answers_module_choices_and_bad_token_block_change(self):
        for mutate in (
            lambda: LearningCalendar.objects.filter(pk=self.calendar.pk).update(revision=7),
            lambda: ExtendedIlr.objects.filter(pk=self.draft.pk).update(updated_at=timezone.now()),
            lambda: Assessment.objects.filter(pk=self.row.pk).update(modules_revision=7),
        ):
            payload = self.body(); mutate()
            self.assertEqual(self.request(payload).status_code, 409)
        payload = self.body(); payload['token'] = 'forged'
        self.assertEqual(self.request(payload).status_code, 409)

    def test_submission_date_not_change_click_date_and_london_boundary(self):
        june = CatalogCohort.objects.create(programme=self.programmes['MM_L6'], name='June 2027', start_date='2027-06-01', training_end_date='2028-05-31', epa_period=3, epa_unit='months')
        Assessment.objects.filter(pk=self.row.pk).update(confirmed_at=datetime(2027, 6, 15, 22, 59, tzinfo=utc.utc))
        # 23:59 UK on 15 June still resolves June, even if confirmed in December.
        self.assertEqual(self.request(self.body()).status_code, 200)
        self.profile.refresh_from_db(); self.assertEqual(self.profile.cohort_id, str(june.pk))

    def test_missing_or_ambiguous_cohort_uses_pending_not_other_programme(self):
        self.cohorts['MM_L6'].delete()
        self.assertEqual(self.request(self.body()).status_code, 200)
        self.profile.refresh_from_db(); self.source.refresh_from_db(); self.row.refresh_from_db()
        self.assertIsNone(self.profile.cohort_id); self.assertEqual(self.source.cohort, '')
        self.assertTrue(self.row.review['programmeAssignment']['automaticCohort']['pending'])

    def test_ambiguous_cohort_is_not_guessed(self):
        CatalogCohort.objects.create(programme=self.programmes['MM_L6'], name='February 2027', start_date='2027-02-01', training_end_date='2028-01-31', epa_period=3, epa_unit='months')
        self.assertEqual(self.request(self.body()).status_code, 200)
        self.row.refresh_from_db(); self.assertTrue(self.row.review['programmeAssignment']['automaticCohort']['pending'])

    def test_failure_rolls_back_every_write_and_archive(self):
        payload = self.body()
        before = list(Assessment.objects.values())
        with patch.object(service, 'sync_confirmed_programme_to_learner', side_effect=DatabaseError('isolated failure')):
            self.assertEqual(self.request(payload).status_code, 503)
        self.assertEqual(list(Assessment.objects.values()), before)
        self.calendar.refresh_from_db(); self.assertTrue(self.calendar.preferences)
        self.assertEqual(LearningCalendarRevision.objects.count(), 0)
        self.draft.refresh_from_db(); self.assertTrue(self.draft.wizard_draft['skillsRadar']['assessments'])

    def test_finalised_report_pending_application_is_protected(self):
        payload = self.body()
        report = SuitabilityRplReport.objects.create(**service._scope(self.row), context_key='old', programme_id=str(self.programmes['ME_L4'].pk),
            status='finalised', report_reference='ISOLATED-RPL', source_snapshot={'immutable': True}, source_versions={}, source_snapshot_hash='old')
        before = list(SuitabilityRplReport.objects.values())
        response = self.request(payload)
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(json.loads(response.content)['code'], 'PROGRAMME_CHANGE_REVIEW_REQUIRED')
        self.assertEqual(list(SuitabilityRplReport.objects.values()), before)
        self.assertEqual(Assessment.objects.get().selected_programme, 'ME_L4')
        self.assertEqual(report.status, 'finalised')

    def test_existing_assignments_issued_documents_and_locked_submission_are_protected(self):
        for field, value in [('learning_plan', []), ('onboarding_status', 'Submitted')]:
            EnrolmentUser.all_learners.filter(pk=self.source.pk).update(**{field: value})
            self.assertFalse(json.loads(self.request(method='GET').content)['allowed'])
            EnrolmentUser.all_learners.filter(pk=self.source.pk).update(**{field: None})
        TrainingPlanDocument.objects.create(learner_kind='apprenticeship', learner_id=self.source.pk)
        response = self.request(self.body())
        self.assertEqual(response.status_code, 409)
        self.assertEqual(TrainingPlanDocument.objects.count(), 1)

    def test_before_radar_and_no_calendar_are_supported(self):
        WizardKsbAssessment.objects.all().delete()
        ExtendedIlr.objects.filter(pk=self.draft.pk).update(wizard_draft={'policies': {'acknowledged': {'policy': True}}})
        self.calendar.delete()
        self.assertEqual(self.request(self.body()).status_code, 200)
        self.assertFalse(LearningCalendar.objects.exists())
        self.draft.refresh_from_db(); self.assertEqual(self.draft.wizard_draft['skillsRadar']['assessments'], {})

    def test_original_low_recommendation_does_not_allow_a_higher_programme(self):
        config = self.row.configuration
        responses = answers(config, 'marketing', (0,))
        self.row.result = calculate(config, 'marketing', responses, complete=True)
        self.row.responses = responses; self.row.save()
        self.assertNotIn('MM_L6', [item['id'] for item in json.loads(self.request(method='GET').content)['options']])
        self.assertEqual(self.request(self.body()).status_code, 400)

    def test_draft_reports_and_signed_statutory_ilr_are_preserved(self):
        from enrolment_api.models import WizardIlrLearnerDetails
        details = WizardIlrLearnerDetails.objects.create(learner_kind='apprenticeship', learner_id=self.source.pk,
            ilr_finalised_at=timezone.now(), ilr_signed_snapshot={'personalDetails': {'firstName': 'Frozen'}, 'ilrDetails': {}, 'finalisedAt': timezone.now().isoformat()})
        report = SuitabilityRplReport.objects.create(**service._scope(self.row), context_key='old-context', status='draft',
            report_reference='DRAFT-ISOLATED', source_snapshot={'oldFrozenEvidence': True}, source_versions={}, source_snapshot_hash='old')
        before = copy.deepcopy(report.source_snapshot)
        self.assertEqual(self.request(self.body()).status_code, 200)
        report.refresh_from_db(); details.refresh_from_db()
        self.assertEqual(report.source_snapshot, before)
        self.assertEqual(details.ilr_signed_snapshot['personalDetails']['firstName'], 'Frozen')

    def test_signed_programme_declaration_and_manual_group_block(self):
        payload = self.body()
        ExtendedIlr.objects.filter(pk=self.draft.pk).update(learner_signed=True)
        self.assertEqual(self.request(payload).status_code, 409)
        ExtendedIlr.objects.filter(pk=self.draft.pk).update(learner_signed=False)
        EnrolmentUser.all_learners.filter(pk=self.source.pk).update(group='Manually assigned group')
        self.assertEqual(self.request(self.body()).status_code, 409)

    def test_issued_extended_ilr_is_programme_dependent_while_personal_statutory_ilr_is_preserved(self):
        from learner_api.models import IlrDocument
        IlrDocument.objects.create(**service._scope(self.row), answers={'understanding': {'programmeUnderstanding': 'Original programme'}})
        self.assertFalse(json.loads(self.request(method='GET').content)['allowed'])
        self.assertEqual(self.request(self.body()).status_code, 409)

    def test_programme_specific_uln_variant_is_protected(self):
        from enrolment_api.document_templates.models import IssuedTemplate
        IssuedTemplate.objects.create(**service._scope(self.row), document_key='uln-privacy', source_id='isolated-uln',
            template_snapshot={'programmes': ['ME_L4']}, field_values={}, review_snapshot=None)
        self.assertFalse(json.loads(self.request(method='GET').content)['allowed'])
        self.assertEqual(self.request(self.body()).status_code, 409)

    def test_existing_plan_application_marker_is_not_reinterpreted_as_a_new_proposal(self):
        for marker in ('fixedLearningPlan', 'trainingPlanApproval', 'yourModulesProposal'):
            self.row.review[marker] = {'status': 'created'}; self.row.save()
            self.assertFalse(json.loads(self.request(method='GET').content)['allowed'])
            self.row.review.pop(marker); self.row.save()

    def test_tokens_are_bound_to_learner_and_stale_generation_rejected(self):
        payload = self.body()
        self.assertEqual(self.request(payload).status_code, 200)
        self.row.refresh_from_db()
        self.assertIsNotNone(service.stale_draft_message('apprenticeship', self.source.pk, {'programmeChangeRevision': 0}))
        from django.core import signing
        token = signing.loads(payload['token'], salt=service.SALT)
        state = service._state(self.row, EnrolmentUser.all_learners.get(pk=self.source.pk), LearnerProfile.objects.get(pk=self.profile.pk), ExtendedIlr.objects.get(pk=self.draft.pk), 'default')
        self.assertEqual(state['learnerId'], self.source.pk)
        self.assertNotEqual(token, service.digest(state))

    def test_old_wizard_http_save_cannot_restore_the_previous_programme_answers(self):
        from enrolment_api.extended_ilr import extended_ilr
        self.assertEqual(self.request(self.body()).status_code, 200)
        before = copy.deepcopy(ExtendedIlr.objects.get(pk=self.draft.pk).wizard_draft)
        request = self.factory.put('/', json.dumps({'answers': {}, 'draft': {'skillsRadar': {'assessments': {'old-question': {'level': 'mastery'}}}}}), content_type='application/json')
        request.login_account = SimpleNamespace(id=1, is_active=True, role='learner', subject_type='learner', subject_id=self.source.pk)
        with patch('enrolment_api.extended_ilr.read_plr', return_value={'uln': '', 'records': []}):
            response = extended_ilr(request, kind='apprenticeship', learner_id=self.source.pk)
        self.assertEqual(response.status_code, 409, response.content)
        self.assertIn('programme changed', json.loads(response.content)['error'])
        self.assertEqual(ExtendedIlr.objects.get(pk=self.draft.pk).wizard_draft, before)

    def test_response_failure_still_rolls_back_the_change(self):
        payload = self.body()
        with patch('programme_suitability.programme_change_views.payload', side_effect=DatabaseError('isolated response failure')):
            self.assertEqual(self.request(payload).status_code, 503)
        self.assertEqual(Assessment.objects.get().selected_programme, 'ME_L4')
        self.calendar.refresh_from_db(); self.assertTrue(self.calendar.preferences)

    def test_custom_programme_fields_are_archived_and_cleared_only_in_affected_scope(self):
        layout = {'steps': [{'slug': 'skills-radar', 'items': [{'key': 'dependent', 'builtin': False, 'table': 'Wizard_Skills_Radar', 'column': 'Custom_programme'}]}]}
        with connection.cursor() as cursor:
            cursor.execute('ALTER TABLE enrolment.Wizard_Skills_Radar ADD COLUMN Custom_programme TEXT')
        from enrolment_api.models import WizardSkillsRadar
        WizardSkillsRadar.objects.create(learner_kind='apprenticeship', learner_id=self.source.pk, standard_id='old')
        with connection.cursor() as cursor:
            cursor.execute('UPDATE enrolment.Wizard_Skills_Radar SET Custom_programme=%s', ['old answer'])
        self.draft.wizard_draft['custom']['dependent'] = 'old answer'; self.draft.save()
        with patch.object(service, '_layout', return_value=(layout, False)):
            self.assertEqual(self.request(self.body()).status_code, 200)
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.wizard_draft['custom'], {'unrelated': 'keep'})
        with connection.cursor() as cursor:
            cursor.execute('SELECT Custom_programme FROM enrolment.Wizard_Skills_Radar')
            self.assertIsNone(cursor.fetchone()[0])

    def test_pcp_uses_existing_pathway_and_credit_preference_service_without_assignment(self):
        self.row.pathway = 'project-controls'
        self.row.responses = answers(self.row.configuration, 'project-controls', (3,))
        self.row.result = calculate(self.row.configuration, self.row.pathway, self.row.responses, complete=True)
        self.row.selected_programme = 'APM_L4'
        self.row.review['programmeAssignment'].update(programmeId=str(self.programmes['APM_L4'].pk),
            programmeName=self.programmes['APM_L4'].name, cohortId=str(self.cohorts['APM_L4'].pk))
        self.row.save()
        EnrolmentUser.all_learners.filter(pk=self.source.pk).update(programme=self.programmes['APM_L4'].name)
        LearnerProfile.objects.filter(pk=self.profile.pk).update(programme=self.programmes['APM_L4'].name, programme_id=str(self.programmes['APM_L4'].pk), cohort_id=str(self.cohorts['APM_L4'].pk))
        from .modules_configuration import defaults as module_defaults
        from .modules_service import validate_snapshot_choices
        config = module_defaults()
        path = next(p for p in config['programmes'] if p['id'] == 'PCP_L6')['pathways'][0]
        with patch('programme_suitability.modules_service.published_modules', return_value=(91, config)):
            self.assertEqual(self.request(self.body('PCP_L6')).status_code, 200)
            self.draft.refresh_from_db()
            self.draft.wizard_draft['completedContentSteps'] = {
                'introduction': True, 'skills-radar': True, 'your-modules': True}
            self.draft.save(update_fields=['wizard_draft'])
            choices = service.module_choices('apprenticeship', self.source.pk)
            self.assertEqual(choices['configuration'], config)
            selection = {'programme': 'PCP_L6', 'pathway': path['id'], 'modulesByPathway': {path['id']: []}, 'configurationVersion': 91}
            # Draft choices use the existing mandatory/count/credit validator.
            expected = validate_snapshot_choices(selection, 91, config)
            saved = service.module_choices('apprenticeship', self.source.pk, {**selection,
                'expectedRevision': choices['selectionRevision'], 'programmeChangeRevision': choices['programmeChangeRevision']})
            self.assertEqual(saved['selection'], expected)
            self.draft.refresh_from_db()
            self.assertEqual(self.draft.wizard_draft['completedContentSteps'], {'introduction': True})
        self.source.refresh_from_db(); self.profile.refresh_from_db()
        self.assertIsNone(self.source.learning_plan); self.assertEqual(self.profile.learning_plan, [])

    def test_new_ksb_coverage_screening_timeline_and_teaching_sessions_use_new_programme_only(self):
        from .catalog_models import CatalogGroup, CatalogModule, CatalogModuleRevision, CatalogDelivery, CatalogKsb, CatalogSourceLink
        from .modules_configuration import defaults as module_defaults
        from .your_modules import learner_data
        from .your_modules_proposal import context
        from enrolment_api.skills_radar.module_impact import learner_module_impact, _leaves
        from programme_delivery_sessions.models import DeliverySession, ProgrammeScheduleSync
        from personal_calendar import service as calendar_service
        from enrollment_service.lms_catalogue_source import SOURCE_BRANCH_ID, SOURCE_PROJECT_ID
        config = module_defaults()
        definition = next(p for p in config['programmes'] if p['id'] == 'MM_L6')
        academic_module = next(_leaves(definition['modules']))
        programme = self.programmes['MM_L6']; programme.source_system = 'lms'; programme.external_id = 'PROG-MM-L6'; programme.save()
        cohort = self.cohorts['MM_L6']
        group = CatalogGroup.objects.create(cohort=cohort, name='Isolated new programme group', weekday=2, start_time='09:00', end_time='11:30')
        module = CatalogModule.objects.create(programme=programme, name=academic_module['title'], weeks=20, source_system='lms', external_id='isolated-mm-module')
        CatalogSourceLink.objects.create(source_system='lms', source_project_id=SOURCE_PROJECT_ID, source_branch_id=SOURCE_BRANCH_ID,
            source_entity_type='module_template', source_entity_id=module.external_id, local_entity_type='module_template', local_record_id=module.pk,
            accepted_fingerprint='isolated', last_synced_at=timezone.now())
        ksbs = [CatalogKsb.objects.create(programme=programme, code=f'K{n}', kind='Knowledge', description=f'Isolated MM knowledge {n}', standard='ST0472', standard_version='1.0') for n in (1, 2)]
        revision = CatalogModuleRevision.objects.create(module=module, number=1, name=module.name, weeks=20,
            ksbs=[{'id': str(k.pk), 'mapping_weight': {'total_weight': '10', 'hard_weight': '10', 'hard_count': 1, 'mapping_count': 1}} for k in ksbs],
            source_curriculum={'weeks': [{'id': 'mm-week', 'components': [{'id': 'mm-live', 'type': 'live_session', 'status': 'active'}]}]})
        delivery = CatalogDelivery.objects.create(group=group, module=module, module_revision=revision, start_date='2027-02-01')
        ProgrammeScheduleSync.objects.create(programme=programme, source_branch_id=SOURCE_BRANCH_ID, last_success_at=timezone.now())
        session = DeliverySession.objects.create(programme=programme, cohort=cohort, group=group, delivery=delivery, curriculum_revision=revision,
            source_module_id='isolated-mm-module', week_id='mm-week', component_id='mm-live', week_number=1,
            source_key='isolated-new-session', delivery_date='2027-02-09', date_basis='week_delivery', match_basis='component', title='Isolated new teaching', status='active')
        with patch('programme_suitability.modules_service.published_modules', return_value=(31, config)):
            self.assertEqual(self.request(self.body()).status_code, 200)
        impact = learner_module_impact('apprenticeship', self.source.pk)
        self.assertEqual(impact['programmeId'], 'MM_L6')
        self.assertNotIn('old-question', impact['savedLevels'])
        matched = next(item for item in impact['modules'] if item.get('catalogueModuleId') == str(module.pk))
        self.assertEqual(matched['status'], 'ready')
        self.assertEqual({k['description'] for k in matched['ksbs']}, {k.description for k in ksbs})
        self.draft.refresh_from_db()
        levels = {f'st0472-v1-0-K{n}': {'level': 'never'} for n in (1, 2)}
        self.draft.wizard_draft['skillsRadar']['assessments'] = levels; self.draft.save()
        data = learner_data('apprenticeship', self.source.pk, require_layout=False)
        self.assertEqual(data['programmeId'], str(programme.pk)); self.assertEqual(data['homeCohort']['id'], str(cohort.pk))
        self.assertEqual({o['id'] for o in data['offerings']}, {str(delivery.pk)})
        self.assertEqual(context('apprenticeship', self.source.pk, data)['screening'][str(module.pk)], 'none')
        calendar = calendar_service.build('apprenticeship', self.source.pk, now=datetime(2026, 12, 5, tzinfo=utc.utc))
        self.assertEqual(calendar['academic']['programmeId'], str(programme.pk))
        teaching = [event for event in calendar['events'] if event['type'] == 'teaching']
        self.assertEqual(len(teaching), 1); self.assertEqual(teaching[0]['deliveryId'], str(delivery.pk))
        self.assertEqual(teaching[0]['date'], '2027-02-09'); self.assertIsNone(teaching[0]['start'])
        self.assertFalse(calendar['preferences'])
        self.assertEqual(len([r for r in calendar['requirements'] if r['type'] == 'coaching']), 12)
        self.assertEqual(len([r for r in calendar['requirements'] if r['type'] == 'progress']), 2)
        self.assertFalse(any(e.get('deliveryId') == 'old-delivery' for e in calendar['events']))
        self.draft.wizard_draft['skillsRadar']['assessments'] = {key: {'level': 'mastery'} for key in levels}; self.draft.save()
        self.assertEqual(context('apprenticeship', self.source.pk, data)['screening'][str(module.pk)], 'potential')
        self.assertEqual(DeliverySession.objects.get(pk=session.pk).delivery_date.isoformat(), '2027-02-09')
