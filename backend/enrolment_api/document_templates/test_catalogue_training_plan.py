"""Training Plan capture from isolated Programme Structure, never hosted writes."""
import copy
from datetime import date
from unittest.mock import patch, MagicMock

from django.db import DatabaseError
from django.test import TestCase, SimpleTestCase, override_settings

from learner_api.models import EnrolmentUser, LearnerProfile, TrainingPlanDocument
from learner_api import training_plan_activities as activities
from learner_api.catalogue_training_plan import read
from learner_api.programme_meetings import MeetingResult
from learner_api.training_plan_document import _document_json, derive_content
from programme_suitability.catalog_models import CatalogProgramme, CatalogCohort, CatalogGroup, CatalogModule, CatalogModuleRevision, CatalogDelivery


@override_settings(ENROLMENT_PROGRAMME_SOURCE='catalogue')
class CatalogueTrainingPlanTests(TestCase):
    databases = {'default', 'enrolment'}

    def setUp(self):
        self.programme = CatalogProgramme.objects.create(name='Synthetic programme', code='SYNTH', external_id='p', level=4,
            total_cost=6000, epa_cost=900)
        self.cohort = CatalogCohort.objects.create(programme=self.programme, name='Feb 2027', external_id='home',
            start_date='2027-01-15', training_end_date='2028-01-31', epa_period=5)
        self.group = CatalogGroup.objects.create(cohort=self.cohort, name='Group 1', external_id='g1')
        self.module = CatalogModule.objects.create(programme=self.programme, name='Synthetic Social Media', external_id='m1',
            weeks=2, source_system='lms')
        self.revision = CatalogModuleRevision.objects.create(module=self.module, number=3, name=self.module.name, weeks=2,
            ksbs=[{'code': 'K1', 'description': 'Synthetic mapped knowledge'}, {'code': 'S2'}],
            source_curriculum={'description': 'Description from the pinned curriculum.', 'planned_otj_hours': '7.01', 'weeks': [
                {'id': 'w1', 'week': 1, 'content': 'Reading Week', 'planned_otj_hours': '0.00',
                 'components': [{'id': 'a1', 'type': 'reading', 'source_status': 'active', 'planned_otj_hours': '0.00'}]},
                {'id': 'w2', 'week': 2, 'content': 'Campaign assignment', 'planned_otj_hours': '7.01',
                 'components': [{'id': 'a2', 'type': 'assignment', 'source_status': 'active', 'planned_otj_hours': '7.01'}]},
            ]})
        self.delivery = CatalogDelivery.objects.create(module=self.module, module_revision=self.revision,
            group=self.group, start_date='2027-02-01')
        self.plan = [dict(moduleId='m1', catalogueModuleId=str(self.module.pk), catalogueDeliveryId=str(self.delivery.pk),
            cohortId='home', groupId='', assignmentSource='programme_structure_finish', hours=7.01)]
        self.source = EnrolmentUser.all_learners.create(username='Synthetic training plan learner', programme=self.programme.name,
            cohort=self.cohort.name, learner_type='apprenticeship', start_date='2026-01-01', end_date='2028-01-31',
            learner_start_date='2027-01-15', learner_end_date='2028-01-31', learning_plan=self.plan)
        self.profile = LearnerProfile.objects.create(enrolment_id=self.source.pk, programme_id='p', cohort_id='home', cohort='Feb 2027')
        self.old_reader = patch.object(activities, 'learner_module_activities', side_effect=AssertionError('No legacy content read')).start()
        self.meetings = patch.object(activities, 'confirmed_programme_meetings', return_value=MeetingResult([], '')).start()
        self.calendar = patch.object(activities, 'get_document_week_dates', return_value={'weeks': {}, 'blockers': []}).start()
        self.descriptions = patch('learner_api.catalogue_training_plan.read_module_descriptions', return_value={'m1': 'Exact upstream description'}).start()
        patch.object(activities, 'read_document_review_definitions', return_value={'definitions': {}, 'blockers': []}).start()
        self.addCleanup(patch.stopall)

    def test_capture_uses_pinned_weeks_hours_description_ksbs_without_assigning_anything(self):
        CatalogModuleRevision.objects.create(module=self.module, number=4, name='Unpinned newer module', weeks=2,
            ksbs=[{'code': 'WRONG'}], source_curriculum={'planned_otj_hours': '99'})
        before = copy.deepcopy(self.source.learning_plan)
        value = activities.build(self.source)
        self.assertTrue(value['finalisationAllowed'], value['blockers'])
        self.assertEqual((value['startDate'], value['endDate']), ('2027-01-15', '2028-01-31'))
        module = value['modules'][0]
        self.assertEqual(module['catalogueRevisionId'], str(self.revision.pk))
        self.assertEqual(module['description'], 'Description from the pinned curriculum.')
        self.assertEqual([k['code'] for k in module['coveredKsbs']], ['K1', 'S2'])
        self.assertEqual([w['hours'] for w in module['weekSummaries']], [0, 7.01])
        self.assertEqual(module['weekSummaries'][1]['kind'], 'assignment')
        self.assertEqual(value['totals']['moduleHours'], 7.01)
        self.old_reader.assert_not_called(); self.descriptions.assert_not_called()
        self.source.refresh_from_db(); self.profile.refresh_from_db()
        self.assertEqual(self.source.learning_plan, before)
        self.assertFalse(self.source.group); self.assertFalse(self.profile.group_id)

    def test_old_saved_plan_resolves_exact_physical_offering_not_academic_revision(self):
        self.source.learning_plan = [dict(academicModuleId='old-academic-id', lmsOfferingId='m1', moduleId='academic-social', cohortId='home')]
        value = read(self.source)
        self.assertFalse(value['blockers'])
        self.assertEqual(value['modules'][0]['catalogueDeliveryId'], str(self.delivery.pk))

    def test_no_substitution_from_another_cohort_or_module_name(self):
        other = CatalogCohort.objects.create(programme=self.programme, name='October 2026', start_date='2026-10-01',
            training_end_date='2028-01-31', epa_period=5)
        group = CatalogGroup.objects.create(cohort=other, name='Other group')
        delivery = CatalogDelivery.objects.create(module=self.module, module_revision=self.revision, group=group, start_date='2027-03-01')
        self.source.learning_plan[0]['catalogueDeliveryId'] = str(delivery.pk)
        value = activities.build(self.source)
        self.assertFalse(value['modules']); self.assertFalse(value['finalisationAllowed'])
        self.assertIn('catalogue_delivery_unverified', [i['code'] for i in value['blockers']])

    def test_ambiguous_delivery_needs_allocation_and_does_not_select_a_group(self):
        group = CatalogGroup.objects.create(cohort=self.cohort, name='Group 2', external_id='g2')
        CatalogDelivery.objects.create(module=self.module, module_revision=self.revision, group=group, start_date='2027-02-01')
        self.source.learning_plan[0].pop('catalogueDeliveryId')
        value = read(self.source)
        self.assertFalse(value['modules']); self.assertTrue(value['blockers'])

    def test_missing_week_hours_remain_unavailable_and_block_issuance(self):
        curriculum = copy.deepcopy(self.revision.source_curriculum)
        curriculum['weeks'][1]['planned_otj_hours'] = None
        self.revision.source_curriculum = curriculum; self.revision.save()
        value = activities.build(self.source)
        self.assertIsNone(value['modules'][0]['weekSummaries'][1]['hours'])
        self.assertFalse(value['finalisationAllowed'])
        self.assertEqual(value['modules'][0]['weekSummaries'][0]['hours'], 0)

    def test_existing_empty_plan_is_not_populated(self):
        self.source.learning_plan = []
        value = activities.build(self.source)
        self.assertFalse(value['modules']); self.assertFalse(value['finalisationAllowed'])

    def test_old_catalogue_description_read_is_bounded_and_placement_specific(self):
        self.revision.source_curriculum.pop('description'); self.revision.save()
        value = read(self.source)
        self.assertEqual(value['modules'][0]['description'], 'Exact upstream description')
        self.descriptions.assert_called_once_with([dict(module_id='m1', programme_id='p', cohort_id='home', group_id='g1')])

    def test_failed_description_read_keeps_week_and_ksb_data(self):
        from enrollment_service.lms_readonly import LmsReadUnavailable
        self.revision.source_curriculum.pop('description'); self.revision.save()
        self.descriptions.side_effect = LmsReadUnavailable('unavailable')
        value = activities.build(self.source)
        self.assertTrue(value['finalisationAllowed'], value['blockers'])
        self.assertIsNone(value['modules'][0]['description'])
        self.assertEqual(value['modules'][0]['weekSummaries'][1]['hours'], 7.01)
        self.assertIn('module_description_not_recorded', [w['code'] for w in value['warnings']])

    def test_new_document_capture_freezes_local_source_and_historical_document_stays_unchanged(self):
        original = TrainingPlanDocument.objects.create(learner_id=self.source.pk, learner_kind='apprenticeship',
            programme={'programme': 'Historical document'}, learning_plan=[], employment={}, otjh={'plannedTotal': 17}, epa={}, contacts={})
        frozen = copy.deepcopy(_document_json(original))
        with patch('learner_api.training_plan_document._employer_address', return_value='Synthetic employer'), \
             patch('enrolment_api.document_templates.learner_sources.employment_details', return_value=None), \
             patch('enrolment_api.document_templates.learner_sources.lms_apprenticeship_end', return_value=(date(2028, 6, 30), '')):
            captured = derive_content(self.source, activities=True)
        self.assertEqual(captured['activitiesOverview']['modules'][0]['description'], 'Description from the pinned curriculum.')
        self.revision.source_curriculum['description'] = 'Changed later'; self.revision.save()
        self.assertEqual(captured['activitiesOverview']['modules'][0]['description'], 'Description from the pinned curriculum.')
        original.refresh_from_db(); self.assertEqual(_document_json(original), frozen)

    def test_database_failure_is_explicit_not_an_empty_success(self):
        with patch('learner_api.catalogue_training_plan.read', side_effect=DatabaseError('synthetic failure')):
            value = activities.build(self.source)
        self.assertFalse(value['finalisationAllowed'])
        self.assertIn('catalogue_source_unavailable', [i['code'] for i in value['blockers']])

    def test_new_document_does_not_substitute_a_legacy_replacement(self):
        saved = copy.deepcopy(self.source.learning_plan)
        effective = [dict(lmsOfferingId='m1', moduleId='m1', cohortId='home', groupId='g1',
            replacementStatus='resolved', replacesLmsOfferingId='old-module')]
        self.source.learning_plan = [dict(moduleId='old-module', lmsOfferingId='old-module',
            assignmentSource='programme_suitability_fixed', academicModuleId='old-academic')]
        with patch('programme_suitability.module_replacements.resolve_saved_learning_plan', return_value=effective) as replacement:
            value = read(self.source)
        self.assertEqual(value['modules'], [])
        self.assertIn('catalogue_delivery_unverified', [b['code'] for b in value['blockers']])
        replacement.assert_not_called()
        self.source.refresh_from_db(); self.assertEqual(self.source.learning_plan, saved)

    @override_settings(DOCUMENT_BRANDED_PDF_ENABLED=True)
    def test_new_capture_renders_existing_document_layout_and_exact_week_hours_in_pdf(self):
        import fitz
        from . import learner_documents, service, pdf_artifacts as pdf
        from .registry import seed
        template = service.reference(seed('training-plan'))
        with patch('learner_api.training_plan_document._employer_address', return_value='Synthetic employer'), \
             patch('enrolment_api.document_templates.learner_sources.employment_details', return_value=None), \
             patch('enrolment_api.document_templates.learner_sources.lms_apprenticeship_end', return_value=(date(2028, 6, 30), '')):
            captured = learner_documents.snapshot_data(self.source, template['content'], template)
        captured['template'] = {**captured['documentTemplateSnapshot'], 'fields': captured['documentFieldValues']}
        document = fitz.open(stream=pdf.render({'template': captured['template'], 'data': captured}), filetype='pdf')
        output = '\n'.join(page.get_text() for page in document)
        for value in ('Synthetic Social Media', 'Module Description:', 'Description from the pinned curriculum.',
                      'Main Covered KSBs:', 'K1, S2', 'Reading Week', 'Campaign assignment', '7h 1m', '0h'):
            self.assertIn(value, output)
        self.assertEqual(output.count('Campaign assignment'), 1)


class CatalogueDescriptionReaderTests(SimpleTestCase):
    def setUp(self):
        from enrollment_service import lms_catalogue_source
        self.reader = lms_catalogue_source
        self.connection = MagicMock()
        self.cursor = self.connection.cursor.return_value.__enter__.return_value
        self.cursor.fetchone.return_value = {'reader_role': self.reader.READER_ROLE, 'read_only': 'on'}
        self.cursor.fetchall.return_value = [{'module_catalogue_id': 'm1', 'description': 'Synthetic description'}]
        self.connect = patch.object(self.reader, '_connect_safely', return_value=(self.connection, '')).start()
        patch.object(self.reader, '_source_identity_is_exact', return_value=True).start()
        self.addCleanup(patch.stopall)
        self.scope = [dict(module_id='m1', programme_id='p', cohort_id='home', group_id='g1')]

    def test_only_bounded_exact_description_read_and_always_rollback_close(self):
        import json
        self.assertEqual(self.reader.read_module_descriptions(self.scope), {'m1': 'Synthetic description'})
        self.assertTrue(self.connection.read_only)
        self.assertEqual(self.cursor.execute.call_count, 2)
        sql, params = self.cursor.execute.call_args.args
        for clause in ('m.module_catalogue_id=p.module_id', 'm.programme_id=p.programme_id',
                       'm.cohort_id=p.cohort_id', 'm.group_id=p.group_id', 'LIMIT 501'):
            self.assertIn(clause, sql)
        self.assertEqual(json.loads(params[0]), self.scope)
        self.connection.rollback.assert_called_once(); self.connection.close.assert_called_once()

    def test_reader_role_or_read_only_failure_prevents_content_query(self):
        from enrollment_service.lms_readonly import LmsReadUnavailable
        self.cursor.fetchone.return_value['read_only'] = 'off'
        with self.assertRaises(LmsReadUnavailable):
            self.reader.read_module_descriptions(self.scope)
        self.assertEqual(self.cursor.execute.call_count, 1)
        self.connection.rollback.assert_called_once(); self.connection.close.assert_called_once()

    def test_query_failure_does_not_expose_server_details(self):
        from enrollment_service.lms_readonly import LmsReadUnavailable
        self.cursor.fetchall.side_effect = RuntimeError('sensitive connection information')
        with self.assertRaises(LmsReadUnavailable) as caught:
            self.reader.read_module_descriptions(self.scope)
        self.assertNotIn('sensitive', str(caught.exception))
        self.connection.rollback.assert_called_once(); self.connection.close.assert_called_once()

    def test_missing_placement_or_wrong_environment_never_connects(self):
        from enrollment_service.lms_readonly import LmsReadUnavailable
        with self.assertRaises(ValueError):
            self.reader.read_module_descriptions([{'module_id': 'm1'}])
        with patch.object(self.reader, '_source_identity_is_exact', return_value=False), self.assertRaises(LmsReadUnavailable):
            self.reader.read_module_descriptions(self.scope)
        self.connect.assert_not_called()
