"""Official assignment parity. Run with document_templates.test_settings only."""
from contextlib import ExitStack
from copy import deepcopy
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase, override_settings

from enrolment_api.document_templates import learner_documents, revisions, service
from enrolment_api.document_templates.registry import TemplateError, seed
from learner_api import training_plan_activities as activities
from learner_api.catalogue_training_plan import read
from learner_api.learning_plan import _serialize
from learner_api.mappers import stored_training_plan, to_board
from learner_api.models import TrainingPlanDocument
from learner_api.programme_meetings import MeetingResult
from learner_api.training_plan_document import _document_json, _plan_modules, derive_content
from .approved_plan import profile_status, state
from .catalog_models import CatalogDelivery
from . import test_approved_plan as fixtures


@override_settings(ENROLMENT_PROGRAMME_SOURCE='catalogue')
class OfficialPlanReaderTests(TestCase):
    databases = {'default', 'enrolment'}

    def setUp(self):
        self.case = fixtures.ApprovedPlanTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.home, self.alternative, self.selection = self.case.marketing_alternative()
        self.source = self.case.source
        self.source.learner_start_date = date(2027, 1, 15)
        self.source.save(update_fields=['learner_start_date'])
        stack = self.enterContext(ExitStack())
        # Only unrelated employment/review/LMS enrichment is stubbed. All plan,
        # report finalisation, revision and relational writes use isolated SQL.
        for target, value in [
            ('learner_api.training_plan_document._employer_address', 'Fixture employer'),
            ('enrolment_api.document_templates.learner_sources.employment_details', None),
            ('enrolment_api.document_templates.learner_sources.document_dates',
             (date(2027, 1, 15), date(2028, 1, 31), 'fixture')),
            ('enrolment_api.document_templates.learner_sources.lms_apprenticeship_end', (date(2028, 6, 30), '')),
            ('learner_api.training_plan_activities.confirmed_programme_meetings', MeetingResult([], '')),
            ('learner_api.training_plan_activities.get_document_week_dates', {'weeks': {}, 'blockers': []}),
            ('learner_api.training_plan_activities.read_document_review_definitions', {'definitions': {}, 'blockers': []}),
            ('learner_api.learning_plan._all_modules', []),
            ('learner_api.learning_plan._meetings', MeetingResult([], '')),
        ]:
            stack.enter_context(patch(target, return_value=value))

    def capture(self):
        template = service.reference(seed('training-plan'))
        return learner_documents.snapshot_data(self.source, template['content'], template)

    def finalise_home_reduction(self):
        # Final placement now follows approval, so the profile has no group
        # when this decision is prepared. Select the verified home offering.
        delivery = CatalogDelivery.objects.get(module=self.home, group=self.case.groups[0])
        self.case.finalise([self.case.reduction()],
            [{'moduleId': str(self.home.pk), 'deliveryId': str(delivery.pk)}], confirm=True)

    def assert_parity(self, total, count):
        self.source.refresh_from_db()
        saved = stored_training_plan(self.source)
        board = to_board(self.source)
        self.assertEqual(board['trainingPlan'], saved)
        self.assertEqual(board['trainingPlanReview']['modules'], saved)
        self.assertEqual(_serialize(self.source)['plan'], saved)
        self.assertEqual(_plan_modules(self.source), saved)
        self.case.profile.refresh_from_db()
        self.assertEqual(self.case.profile.learning_plan, saved)
        self.assertEqual(self.case.profile.plan_modules.count(), count)
        captured = self.capture()
        overview = captured['activitiesOverview']
        activities.require_applied_plan(self.source, overview)
        activities.require_ready(overview)
        self.assertEqual(len(overview['modules']), count)
        self.assertEqual(Decimal(str(overview['totals']['moduleHours'])), Decimal(total))
        for entry, module, row in zip(saved, overview['modules'], captured['learningPlan']):
            for key in ('moduleId', 'catalogueModuleId', 'catalogueDeliveryId', 'catalogueRevisionId',
                        'cohortId', 'cohortName', 'groupId', 'groupName', 'endDate'):
                self.assertEqual(module[key], entry[key], key)
                self.assertEqual(row[key], entry[key], key)
            self.assertEqual(module['startDate'], entry['startDate'])
            self.assertEqual(row['plannedDate'], entry['startDate'])
            self.assertEqual(Decimal(str(module['hours'])), Decimal(str(entry['hours'])))
            self.assertEqual(Decimal(str(row['plannedOtjHours'])), Decimal(str(entry['hours'])))
        return captured

    def test_standard_358_hours_same_saved_assignments_in_all_readers(self):
        self.case.finalise()
        self.assert_pdf_membership(self.assert_parity('358.00', 3))

    def assert_pdf_membership(self, captured):
        import fitz
        from enrolment_api.document_templates.pdf_artifacts import render
        template = {**captured['documentTemplateSnapshot'], 'fields': captured['documentFieldValues']}
        with fitz.open(stream=render({'template': template, 'data': {**captured, 'template': template}}), filetype='pdf') as pdf:
            text = '\n'.join(page.get_text() for page in pdf)
        for module in captured['activitiesOverview']['modules']:
            self.assertIn(module['title'], text)
        if len(captured['activitiesOverview']['modules']) == 2:
            self.assertNotIn('Social Media', text)

    def test_adjusted_248_01_hours_cannot_inherit_the_excluded_module(self):
        self.finalise_home_reduction()
        with (patch('learner_api.learning_plan.learner_programme_modules', side_effect=AssertionError('No catalogue inheritance')),
              patch('learner_api.learning_plan._aptem_subject_modules', side_effect=AssertionError('No Aptem inheritance'))):
            captured = self.assert_parity('248.01', 2)
        self.assertNotIn(str(self.case.second.pk), [m['catalogueModuleId'] for m in captured['activitiesOverview']['modules']])
        self.assert_pdf_membership(captured)

    def test_cross_cohort_236_26_hours_preserves_actual_revision_and_content(self):
        self.case.finalise([self.case.reduction()], self.selection)
        captured = self.assert_parity('236.26', 2)
        module = next(m for m in captured['activitiesOverview']['modules']
                      if m['catalogueDeliveryId'] == str(self.alternative.pk))
        self.assertEqual(module['groupId'], str(self.alternative.group_id))
        self.assertEqual(module['cohortName'], 'October 2026')
        self.assertEqual(module['description'], 'October technology content')
        self.assertEqual([k['code'] for k in module['coveredKsbs']], ['K2'])
        self.assertEqual(module['weeks'][0]['sourceId'], 'oct-tech-week')
        self.assertIn('oct-tech-component', [a['id'] for a in module['activities']])
        self.assertEqual(module['hours'], 98.26)
        self.assertEqual((module['startDate'], module['endDate']), ('2027-06-10', '2027-09-15'))
        self.assert_pdf_membership(captured)

    def test_pending_plan_is_empty_and_cannot_issue_even_a_custom_draft(self):
        self.assertIsNone(stored_training_plan(self.source))
        self.assertEqual(to_board(self.source)['trainingPlan'], [])
        self.assertEqual(profile_status(self.source)['modules'], [])
        self.assertEqual(_serialize(self.source)['plan'], [])
        self.assertEqual(_plan_modules(self.source), [])
        captured = self.capture()
        self.assertEqual(captured['learningPlan'], [])
        self.assertEqual(captured['activitiesOverview']['modules'], [])
        with self.assertRaises(TemplateError):
            activities.require_ready(captured['activitiesOverview'])
        draft = SimpleNamespace(state='draft', issue=SimpleNamespace(
            document_key='training-plan', learner_id=self.source.pk), data={})
        with self.assertRaisesRegex(TemplateError, 'Approve a suitable Suitability and RPL decision'):
            revisions.finalize(draft, 'fixture admin')
        self.source.refresh_from_db()
        self.assertIsNone(stored_training_plan(self.source))

    def test_confirmed_suitability_before_finish_does_not_project_official_modules(self):
        self.case.row.review.pop('trainingPlanApproval')
        self.case.row.save(update_fields=['review'])
        self.source.onboarding_status = 'In progress'
        self.source.save(update_fields=['onboarding_status'])
        self.assertEqual(state(self.source.pk), {})
        self.assertEqual(profile_status(self.source)['status'], 'awaiting_assessment')
        self.assertEqual(to_board(self.source)['trainingPlan'], [])
        self.assertEqual(_serialize(self.source)['plan'], [])
        with self.assertRaises(TemplateError):
            activities.require_applied_plan(self.source)
        self.assertEqual(state(self.source.pk), {})  # A read does not create the marker.

    def test_dual_columns_use_canonical_precedence_without_rewriting_legacy_column(self):
        self.finalise_home_reduction()
        self.source.refresh_from_db()
        approved = deepcopy(self.source.learning_plan)
        stale = [{'moduleId': 'legacy-excluded', 'moduleTitle': 'Legacy excluded module', 'hours': 999}]
        self.source.training_plan, self.source.learning_plan = approved, stale
        self.source.save(update_fields=['training_plan', 'learning_plan'])
        self.assert_parity('248.01', 2)
        self.source.refresh_from_db()
        self.assertEqual(self.source.learning_plan, stale)

    def test_approved_plan_is_not_routed_through_legacy_reader_when_flag_changes(self):
        self.case.finalise([self.case.reduction()], self.selection)
        with override_settings(ENROLMENT_PROGRAMME_SOURCE='legacy'), patch.object(
                activities, 'learner_module_activities', side_effect=AssertionError('No legacy override')):
            self.assert_parity('236.26', 2)

    def test_stale_or_missing_capture_cannot_issue_after_approval(self):
        old = self.capture()
        self.case.finalise()
        self.source.refresh_from_db()
        for overview in (None, old['activitiesOverview'], {'approvedPlanHash': 'stale'}):
            with self.subTest(overview=overview), self.assertRaisesRegex(TemplateError, 'Capture a new'):
                activities.require_applied_plan(self.source, overview)
        current = self.capture()
        altered = deepcopy(current['activitiesOverview'])
        altered['modules'].append(deepcopy(altered['modules'][0]))
        with self.assertRaises(TemplateError):
            activities.require_applied_plan(self.source, altered)
        self.source.learning_plan[0]['hours'] += 1
        with self.assertRaises(TemplateError):
            activities.require_applied_plan(self.source, current['activitiesOverview'])

    def test_approved_empty_plan_stays_empty_instead_of_inheriting_group_modules(self):
        modules = self.case.snapshot['trainingPlan']['modules']
        reductions = [{**self.case.reduction(module['plannedHours']), 'moduleId': module['moduleId']}
                      for module in modules]
        self.case.finalise(reductions, confirm=True)
        self.assert_parity('0', 0)

    def test_historical_documents_are_frozen_and_legacy_document_reader_has_no_inheritance(self):
        old = TrainingPlanDocument.objects.create(learner_id=self.source.pk, learner_kind='apprenticeship',
            programme={'programme': 'Historic'}, learning_plan=[{'moduleId': 'old', 'plannedOtjHours': 99}],
            employment={}, otjh={'plannedTotal': 99}, epa={}, contacts={}, apprentice_signature='historic-signature')
        frozen = deepcopy(_document_json(old))
        self.case.finalise()
        self.assert_parity('358', 3)
        old.refresh_from_db()
        self.assertEqual(_document_json(old), frozen)
        self.case.row.refresh_from_db()
        self.case.row.review.pop('trainingPlanApproval')
        self.case.row.save(update_fields=['review'])
        with patch('learner_api.learning_plan.learner_programme_modules', side_effect=AssertionError('No inherited module')):
            self.assertEqual(_plan_modules(self.source), stored_training_plan(self.source))
