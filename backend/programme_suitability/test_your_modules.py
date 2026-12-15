"""Synthetic local-only catalogue read tests. The runner blocks networking."""
import copy
from datetime import date, datetime, timezone as utc
from decimal import Decimal
from unittest.mock import patch
from types import SimpleNamespace

from django.db import DatabaseError
from django.test import RequestFactory, TestCase
from django.utils import timezone

from learner_api.models import EnrolmentUser, LearnerProfile
from enrolment_api.models import ExtendedIlr
from .catalog_models import CatalogProgramme, CatalogCohort, CatalogGroup, CatalogModule, CatalogModuleRevision, CatalogDelivery
from .configuration import defaults
from .models import Assessment
from .your_modules import KEY, capture_catalogue, learner_data, published_layout, your_modules
from .your_modules_proposal import ProposalError, context, for_finish


class YourModulesTests(TestCase):
    databases = {'default', 'enrolment'}

    def setUp(self):
        self.programme = CatalogProgramme.objects.create(name='Synthetic confirmed programme', code='PROG-ME-L4',
            level=4, description='', total_cost=Decimal('6000'), epa_cost=Decimal('500'), status='draft')
        self.module = CatalogModule.objects.create(programme=self.programme, name='Synthetic academic module', weeks=4)
        self.revision = CatalogModuleRevision.objects.create(module=self.module, number=1, name=self.module.name,
            weeks=4, ksbs=[], weekly_topics=[])
        self.home = self.cohort('February 2027', '2027-01-05', '2028-01-20')
        self.early = self.cohort('October 2026', '2026-10-01', '2028-12-31')
        self.later = self.cohort('June 2027', '2027-06-01', '2028-12-31')
        self.home_delivery = self.delivery(self.home, '2027-02-01')
        self.early_delivery = self.delivery(self.early, '2027-01-05')
        self.late_delivery = self.delivery(self.later, '2028-01-20')
        # A delivery starting on the window's last day must also finish there.
        self.late_delivery.end_date_override = date(2028, 1, 20)
        self.late_delivery.save(update_fields=['end_date_override'])
        self.snapshot = capture_catalogue()
        self.layout = {'steps': [{'slug': 'your-modules', 'hidden': False,
            'items': [{'key': 'block.yourModules', 'hidden': False}]}], KEY: self.snapshot}
        self.learner = EnrolmentUser(id=41, username='Synthetic learner', email='synthetic@example.test',
            programme=self.programme.name, cohort=self.home.name, group='', learning_plan=[],
            learner_type='apprenticeship', status='FullUser', programme_status='Onboarding')
        EnrolmentUser.all_learners.bulk_create([self.learner])
        self.assessment = Assessment.objects.create(learner_id=41, learner_kind='apprenticeship',
            configuration=defaults(), configuration_version=1, pathway='marketing',
            selected_programme='ME_L4', result={'recommendedProgramme': 'MM_L6'},
            confirmed_at=timezone.now(), selection_confirmed_at=timezone.now())
        self.pin = patch('programme_suitability.your_modules.published_layout', return_value=(7, self.layout))
        self.pin.start(); self.addCleanup(self.pin.stop)

    def cohort(self, name, start, end):
        return CatalogCohort.objects.create(programme=self.programme, name=name, start_date=start,
            training_end_date=end, epa_period=3, epa_unit='months')

    def delivery(self, cohort, start):
        group = CatalogGroup.objects.create(cohort=cohort, name=f'Synthetic group {start}',
            weekday=2, start_time='09:00', end_time='11:00')
        return CatalogDelivery.objects.create(group=group, module=self.module,
            module_revision=self.revision, start_date=start)

    def data(self, today=date(2026, 11, 27)):
        return learner_data('apprenticeship', 41, today)

    def test_confirmed_programme_current_modules_and_actual_cohort_dates(self):
        result = self.data()
        self.assertEqual(result['programmeId'], str(self.programme.pk))
        self.assertEqual(result['selectedProgramme'], 'ME_L4')
        self.assertEqual(result['modules'][0]['id'], str(self.module.pk))
        self.assertEqual(result['homeCohort']['start'], '2027-01-05')
        self.assertEqual(result['homeCohort']['end'], '2028-01-20')
        self.assertEqual(result['version'], 7)
        self.assertEqual(result['source'], 'programme-structure')
        self.assertEqual(result['offerings'][0]['revisionId'], str(self.revision.pk))

    def test_rpl_baseline_uses_pinned_catalogue_not_legacy_or_latest_revision(self):
        from .rpl_review import catalogue_baseline
        self.revision.source_curriculum = {'planned_otj_hours': '42.50'}
        self.revision.save(update_fields=['source_curriculum'])
        CatalogModuleRevision.objects.create(module=self.module, number=2, name='Unrelated newer revision',
            weeks=99, ksbs=[], weekly_topics=[], source_curriculum={'planned_otj_hours': '999'})
        EnrolmentUser.all_learners.filter(pk=41).update(learning_plan=[{'moduleId': 'legacy', 'hours': 9000}])
        result = catalogue_baseline('apprenticeship', 41)
        self.assertEqual(result['plannedHours'], '42.50')
        self.assertEqual(result['modules'][0]['revisionId'], str(self.revision.pk))
        self.assertEqual(result['modules'][0]['durationWeeks'], 4)
        self.assertEqual(result['pricing']['originalPrice'], '6000.00')
        self.revision.source_curriculum = {'planned_otj_hours': None}
        self.revision.save(update_fields=['source_curriculum'])
        self.assertIsNone(catalogue_baseline('apprenticeship', 41)['plannedHours'])
        self.revision.source_curriculum = {'planned_otj_hours': '0'}
        self.revision.save(update_fields=['source_curriculum'])
        self.assertEqual(catalogue_baseline('apprenticeship', 41)['plannedHours'], '0')

    def test_submitted_proposal_is_frozen_read_only_even_if_live_catalogue_changes(self):
        saved_data = self.data()
        saved = {'complete': True, 'selections': [], 'contextKey': 'old'}
        self.assessment.review = {'learnerFinishCompleted': {'at': 'test'}, 'yourModulesProposal': {
            'data': saved_data, 'state': {'excludedModuleIds': [str(self.module.pk)]}, 'saved': saved}}
        self.assessment.save(update_fields=['review'])
        request = RequestFactory().get('/your-modules/')
        request.login_account = SimpleNamespace(role='learner', subject_id=41, is_active=True)
        with patch('programme_suitability.views.learner_record', return_value=self.learner), patch('programme_suitability.your_modules.learner_data', side_effect=AssertionError('Must not read live curriculum')):
            response = your_modules(request, kind='apprenticeship', learner_id=41)
        import json
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content)
        self.assertEqual(result['submittedProposal'], saved)
        self.assertEqual(result['proposalStatus'], 'under_review')
        self.assertEqual(result['offerings'], saved_data['offerings'])

    def test_identical_dates_across_groups_are_one_learner_date_option(self):
        second_group = CatalogGroup.objects.create(cohort=self.early, name='Other delivery group',
            weekday=2, start_time='09:00', end_time='11:00')
        CatalogDelivery.objects.create(group=second_group, module=self.module,
            module_revision=self.revision, start_date=self.early_delivery.start_date)
        result = self.data()
        same_date = [item for item in result['offerings'] if item['cohortId'] == str(self.early.pk)
                     and item['moduleId'] == str(self.module.pk)]
        self.assertEqual(len(same_date), 1)

    def test_alternative_with_different_pinned_curriculum_is_not_equated_to_home(self):
        changed = CatalogModuleRevision.objects.create(module=self.module, number=2, name=self.module.name,
            weeks=4, ksbs=[{'id': 'different-ksb'}], weekly_topics=[])
        self.early_delivery.module_revision = changed
        self.early_delivery.save(update_fields=['module_revision'])
        result = self.data()
        alternative = next(item for item in result['offerings'] if item['id'] == str(self.early_delivery.pk))
        self.assertIsNone(alternative['academicModuleId'])

    def test_saved_proposal_restores_and_revalidates_against_live_screening(self):
        later = CatalogModule.objects.create(programme=self.programme, name='Later module', weeks=4)
        revision = CatalogModuleRevision.objects.create(module=later, number=1, name=later.name,
            weeks=4, ksbs=[], weekly_topics=[])
        CatalogDelivery.objects.create(group=self.home_delivery.group, module=later,
            module_revision=revision, start_date='2027-07-01')
        alternative = CatalogDelivery.objects.create(group=self.early_delivery.group, module=later,
            module_revision=revision, start_date='2027-07-01')
        radar = {'status': 'ready', 'programmeId': 'ME_L4',
                 'savedLevels': {'st0596-v1-0-K1': 'mastery', 'st0596-v1-0-K2': 'consistently'},
                 'modules': []}
        for catalogue, potential in ((self.module, True), (later, False)):
            radar['modules'].append({'catalogueModuleId': str(catalogue.pk), 'status': 'ready',
                'revisionId': str(self.revision.pk),
                'ksbs': [{'id': str(catalogue.pk) + str(index), 'code': f'K{index}',
                          'standard': 'ST0596', 'standardVersion': '1.0',
                          'weight': {'hard_count': int(potential), 'mapping_count': 1,
                                     'hard_weight': str(int(potential)), 'total_weight': '1'}}
                         for index in (1, 2)]})
        rule = {'minimumQualifyingRating': 5, 'maximumQualifyingRating': 9,
                'minimumHighRatedHardKsbs': 2}
        with patch('programme_suitability.your_modules_proposal.learner_module_impact', return_value=radar), \
             patch('programme_suitability.your_modules_proposal.read_setting', return_value=rule):
            data = self.data()
            state = context('apprenticeship', self.learner.pk, data)
            self.assertEqual(state['excludedModuleIds'], [str(self.module.pk)])
            saved = {'contextKey': state['contextKey'],
                     'selections': [{'moduleId': str(later.pk), 'deliveryId': str(alternative.pk)}],
                     'complete': True}
            ExtendedIlr.objects.create(learner_kind='apprenticeship', learner_id=self.learner.pk,
                                       wizard_draft={'yourModulesProposal': saved})
            resolved = for_finish(self.learner.pk, as_of=date(2026, 11, 27))
            self.assertEqual(resolved['saved'], saved)
            radar['savedLevels']['st0596-v1-0-K1'] = 'expert'
            with self.assertRaises(ProposalError):
                for_finish(self.learner.pk, as_of=date(2026, 11, 27))

    def test_provisional_curriculum_stays_in_selected_cohort(self):
        result = self.data()
        alternatives = [o for o in result['offerings'] if not o['home']]
        self.assertEqual({o['start'] for o in alternatives}, {'2027-01-05', '2028-01-20'})
        self.assertEqual(result['curriculumContext'], 'common')
        self.assertEqual({o['cohortId'] for o in result['offerings'] if o['home']}, {str(self.home.pk)})

    def test_before_after_window_and_already_started_excluded(self):
        self.delivery(self.early, '2027-01-04')
        self.delivery(self.later, '2028-01-21')
        self.layout[KEY] = capture_catalogue()
        result = self.data(today=date(2027, 1, 6))
        self.assertEqual([o['start'] for o in result['offerings'] if not o['home']], ['2028-01-20'])
        # Home teaching is still shown even when it has already started.
        self.assertTrue(any(o['home'] for o in self.data(today=date(2028, 1, 20))['offerings']))

    def test_no_group_assignment_still_shows_genuine_group_deliveries_without_writes(self):
        before = Assessment.objects.filter(pk=self.assessment.pk).values().get()
        with patch('enrollment_service.lms_readonly.get_assigned_cohort', side_effect=AssertionError('No LMS')):
            result = self.data()
        self.assertEqual(len(result['offerings']), 3)
        self.assertTrue(all(o['groupName'].startswith('Synthetic group') for o in result['offerings']))
        self.learner.refresh_from_db(); self.assessment.refresh_from_db()
        self.assertEqual((self.learner.programme, self.learner.cohort, self.learner.group), (self.programme.name, self.home.name, ''))
        self.assertEqual(self.learner.learning_plan, [])
        self.assertFalse(LearnerProfile.objects.filter(enrolment_id=41).exists())
        self.assertEqual(Assessment.objects.filter(pk=self.assessment.pk).values().get(), before)

    def test_current_catalogue_edits_are_visible_without_changing_the_saved_wizard(self):
        original = copy.deepcopy(self.layout)
        CatalogModule.objects.filter(pk=self.module.pk).update(name='Unpublished edit', weeks=99)
        CatalogDelivery.objects.filter(pk=self.home_delivery.pk).update(start_date='2027-03-03')
        result = self.data()
        self.assertEqual(result['modules'][0]['name'], 'Unpublished edit')
        self.assertEqual(result['modules'][0]['weeks'], 99)
        self.assertEqual(next(o for o in result['offerings'] if o['home'])['start'], '2027-03-03')
        self.assertEqual(self.layout, original)

    def test_new_other_cohort_module_instances_are_shown_without_revision_or_title_matching(self):
        original = copy.deepcopy(self.layout)
        module = CatalogModule.objects.create(programme=self.programme, name='A different current module title',
            weeks=3, source_system='lms', external_id='synthetic-alternative',
            source_cohort_external_id=str(self.later.pk))
        revision = CatalogModuleRevision.objects.create(module=module, number=9, name=module.name,
            weeks=3, ksbs=[], weekly_topics=[])
        group = CatalogGroup.objects.create(cohort=self.later, name='New genuine group', weekday=2,
            start_time='09:00', end_time='11:00')
        delivery = CatalogDelivery.objects.create(group=group, module=module, module_revision=revision,
            start_date=date(2027, 9, 1))
        result = self.data()
        self.assertEqual([m['id'] for m in result['modules']], [str(self.module.pk)])
        self.assertEqual(result['alternativeModules'], [dict(id=str(module.pk), name=module.name, weeks=3)])
        self.assertIn(str(delivery.pk), [o['id'] for o in result['offerings'] if not o['home']])
        self.assertEqual(self.layout, original)

    def test_updated_home_cohort_window_controls_live_alternatives(self):
        CatalogCohort.objects.filter(pk=self.home.pk).update(start_date='2027-02-01')
        result = self.data()
        self.assertEqual(result['homeCohort']['start'], '2027-02-01')
        self.assertNotIn(str(self.early_delivery.pk), [o['id'] for o in result['offerings']])

    def test_foreign_programme_delivery_and_mismatched_revision_are_excluded_from_read(self):
        other = CatalogProgramme.objects.create(name='Other', code='OTHER', level=4,
            total_cost=100, epa_cost=0, status='active')
        module = CatalogModule.objects.create(programme=other, name=self.module.name, weeks=4)
        revision = CatalogModuleRevision.objects.create(module=module, number=1, name=module.name,
            weeks=4, ksbs=[], weekly_topics=[])
        CatalogDelivery.objects.filter(pk=self.early_delivery.pk).update(module=module, module_revision=revision)
        CatalogDelivery.objects.filter(pk=self.late_delivery.pk).update(module_revision=revision)
        result = self.data()
        self.assertEqual([o['id'] for o in result['offerings']], [str(self.home_delivery.pk)])
        self.assertEqual(result['alternativeModules'], [])

    def test_archived_records_not_published_and_missing_schedules_are_empty(self):
        CatalogDelivery.objects.update(archived_at=timezone.now())
        self.layout[KEY] = capture_catalogue()
        result = self.data()
        self.assertEqual(len(result['modules']), 1)
        self.assertEqual(result['offerings'], [])
        CatalogModule.objects.update(archived_at=timezone.now())
        self.assertEqual(capture_catalogue()['programmes'][0]['modules'], [])

    def test_other_programme_and_cross_module_revision_cannot_publish_as_an_offering(self):
        other = CatalogProgramme.objects.create(name='Other', code='OTHER', level=4,
            total_cost=100, epa_cost=0, status='active')
        CatalogModule.objects.filter(pk=self.module.pk).update(programme=other)
        with self.assertRaisesRegex(ValueError, 'inconsistent module delivery'):
            capture_catalogue()

    def test_existing_enabled_step_reads_current_structure_without_requiring_an_old_snapshot(self):
        self.layout.pop(KEY)
        self.assertEqual(self.data()['status'], 'ready')
        self.layout['steps'][0]['hidden'] = True
        self.assertIn('saved wizard version', self.data()['message'])

    def test_withdrawn_delivery_is_not_offered_even_in_an_older_immutable_publication(self):
        original = copy.deepcopy(self.layout)
        CatalogDelivery.objects.filter(pk=self.early_delivery.pk).update(archived_at=timezone.now())
        self.assertNotIn(str(self.early_delivery.pk), [o['id'] for o in self.data()['offerings']])
        self.assertEqual(self.layout, original)

    def test_cleared_cohort_is_not_restored_from_historical_audit(self):
        EnrolmentUser.all_learners.filter(pk=41).update(cohort='')
        Assessment.objects.filter(pk=self.assessment.pk).update(review={'programmeAssignment': {'cohortId': str(self.home.pk)}})
        self.assertIn('has not been saved', self.data()['message'])
        self.learner.refresh_from_db(); self.assertEqual(self.learner.cohort, '')

    def test_errors_and_methods_are_isolated_to_this_endpoint(self):
        request = RequestFactory().get('/your-modules/')
        request.user = SimpleNamespace(is_authenticated=True, is_staff=True)
        with patch('programme_suitability.your_modules.learner_data', side_effect=DatabaseError('synthetic failure')):
            self.assertEqual(your_modules(request, kind='apprenticeship', learner_id=41).status_code, 503)
        request = RequestFactory().put('/your-modules/')
        request.user = SimpleNamespace(is_authenticated=True, is_staff=True)
        self.assertEqual(your_modules(request, kind='apprenticeship', learner_id=41).status_code, 405)

    def test_admin_and_student_get_the_same_read_only_data(self):
        request = RequestFactory().get('/your-modules/')
        request.login_account = SimpleNamespace(role='learner', subject_id=41, is_active=True)
        first = your_modules(request, kind='apprenticeship', learner_id=41)
        del request.login_account
        request.user = SimpleNamespace(is_authenticated=True, is_staff=True)
        second = your_modules(request, kind='apprenticeship', learner_id=41)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.content, second.content)
        self.assertEqual(second['Cache-Control'], 'private, no-store')

    def test_saved_profile_ids_are_verified_and_conflicting_placement_is_not_reassigned(self):
        profile = LearnerProfile(id=51, enrolment_id=41, full_name='Synthetic learner', email='synthetic@example.test',
            programme=self.programme.name, programme_id=str(self.programme.pk), cohort=self.home.name,
            cohort_id=str(self.home.pk), learning_plan=[])
        LearnerProfile.objects.bulk_create([profile])
        self.assertEqual(self.data()['status'], 'ready')
        LearnerProfile.objects.filter(pk=51).update(programme_id='different-programme')
        self.assertEqual(self.data()['status'], 'unavailable')
        profile.refresh_from_db(); self.assertEqual(profile.programme_id, 'different-programme')
        self.learner.refresh_from_db(); self.assertEqual(self.learner.cohort, self.home.name)

    def test_multiple_real_groups_remain_separate_offerings(self):
        second = self.delivery(self.home, '2027-04-01')
        self.layout[KEY] = capture_catalogue()
        home = [o for o in self.data()['offerings'] if o['home']]
        self.assertEqual(len(home), 1)
        self.assertIn(home[0]['id'], {str(self.home_delivery.pk), str(second.pk)})
        self.assertEqual(self.data()['curriculumContext'], 'common')

    def test_separate_equivalent_revisions_share_curriculum_before_group_assignment(self):
        second = self.delivery(self.home, '2027-04-01')
        equivalent = CatalogModuleRevision.objects.create(
            module=self.module, number=2, name=self.module.name, weeks=4, ksbs=[], weekly_topics=[])
        second.module_revision = equivalent
        second.save(update_fields=['module_revision'])
        self.layout[KEY] = capture_catalogue()
        result = self.data()
        self.assertEqual(result['status'], 'ready')
        self.assertEqual(result['curriculumContext'], 'common')

    def test_different_group_revisions_block_new_provisional_curriculum_as_data_issue(self):
        second = self.delivery(self.home, '2027-04-01')
        other_revision = CatalogModuleRevision.objects.create(
            module=self.module, number=2, name=self.module.name, weeks=4, ksbs=[],
            weekly_topics=[{'week': 1, 'content': 'Changed curriculum'}])
        second.module_revision = other_revision
        second.save(update_fields=['module_revision'])
        self.layout[KEY] = capture_catalogue()
        self.assessment.review = {'allocationStatus': {'status': 'provisional'}}
        self.assessment.save(update_fields=['review'])
        self.assertEqual(self.data()['status'], 'unavailable')
        self.home.reference_group = second.group
        self.home.save(update_fields=['reference_group'])
        result = self.data()
        self.assertEqual(result['status'], 'unavailable')

    def test_current_date_is_evaluated_in_london_including_summer_time(self):
        with patch('programme_suitability.your_modules.timezone.now', return_value=datetime(2027, 6, 30, 23, 30, tzinfo=utc.utc)):
            result = learner_data('apprenticeship', 41)
        self.assertEqual(result['evaluatedOn'], '2027-07-01')

    def test_a_learner_cannot_read_another_learners_schedule(self):
        request = RequestFactory().get('/your-modules/')
        request.login_account = SimpleNamespace(role='learner', subject_id=42, is_active=True)
        self.assertEqual(your_modules(request, kind='apprenticeship', learner_id=41).status_code, 404)

    def test_missing_submitted_publication_never_falls_back_to_latest(self):
        from enrolment_api.tests_wizard_layout import FakeConnections, FakeCursor
        from enrolment_api import wizard_layout
        cursor = FakeCursor([(None, 99, 7)])
        with patch('programme_suitability.your_modules.connections', FakeConnections(cursor)), \
                patch.object(wizard_layout, 'read_version', return_value=None) as saved, \
                patch.object(wizard_layout, 'read_current') as latest:
            self.assertEqual(published_layout('apprenticeship', 41), (None, None))
        saved.assert_called_once_with(cursor, 99, layout_keys=('steps', KEY, 'contractRollout'))
        latest.assert_not_called()
        self.assertTrue(all(sql.startswith('SELECT') for sql, _ in cursor.executed))

    def test_projects_only_programme_definitions_without_loading_unrelated_assessment_snapshots(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        self.assessment.selected_programme = 'local-programme'
        self.assessment.configuration = {'programmes': [{'id': 'local-programme', 'catalogueId': str(self.programme.pk)}],
                                         'unrelatedSnapshot': 'synthetic-large-field' * 1000}
        self.assessment.save(update_fields=['configuration', 'selected_programme'])
        with CaptureQueriesContext(connection) as captured:
            result = self.data()
        self.assertEqual(result['status'], 'ready')
        self.assertEqual(result['programmeId'], str(self.programme.pk))
        query = captured.captured_queries[0]['sql']
        self.assertIn('programmes', query)
        self.assertNotIn('"responses"', query)
        self.assertNotIn('"result"', query)

    def test_acronym_candidate_is_provisional_despite_different_curriculum_and_ids(self):
        self.module.name='Synthetic Technology (SynTech)'
        self.module.save(update_fields=['name'])
        other=CatalogModule.objects.create(programme=self.programme,name='SynTech',weeks=9,
            external_id='different-source',source_system='lms')
        revision=CatalogModuleRevision.objects.create(module=other,number=1,name=other.name,weeks=9,
            ksbs=[{'code':'K99'}],weekly_topics=[],source_curriculum={'planned_otj_hours':'200'})
        delivery=CatalogDelivery.objects.create(group=self.early_delivery.group,module=other,
            module_revision=revision,start_date='2027-06-10',end_date_override='2027-09-15')
        result=self.data()
        candidate=next(item for item in result['offerings'] if item['id']==str(delivery.pk))
        self.assertEqual(candidate['requiredModuleId'],str(self.module.pk))
        self.assertIsNone(candidate['academicModuleId'])
        self.assertEqual(candidate['equivalence'],'unverified')
        self.assertEqual(candidate['relevanceBasis'],'title_candidate')
        self.assertEqual(candidate['moduleId'],str(other.pk))
        self.assertEqual(candidate['revisionId'],str(revision.pk))
        other.refresh_from_db()
        self.assertEqual(other.external_id,'different-source')
        duplicate=CatalogModule.objects.create(programme=self.programme,name='SynTech',weeks=4)
        duplicate_revision=CatalogModuleRevision.objects.create(module=duplicate,number=1,name=duplicate.name,
            weeks=4,ksbs=[],weekly_topics=[])
        CatalogDelivery.objects.create(group=self.home_delivery.group,module=duplicate,
            module_revision=duplicate_revision,start_date='2027-05-01')
        ambiguous=next(item for item in self.data()['offerings'] if item['id']==str(delivery.pk))
        self.assertIsNone(ambiguous['requiredModuleId'])
