"""Explicit Finish assignment, synthetic in-memory data only; networking blocked."""
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.db import DatabaseError
from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone

from learner_api import views
from learner_api.models import EnrolmentUser, LearnerProfile
from .catalog_models import CatalogProgramme, CatalogCohort, CatalogGroup, CatalogModule, CatalogModuleRevision, CatalogDelivery
from .configuration import defaults
from .models import Assessment, CohortGroupAllocation, CohortGroupPool
from .learning_plan_storage import FINISH_SOURCE


@override_settings(ENROLMENT_PROGRAMME_SOURCE='catalogue')
class WizardFinishTests(TestCase):
    databases = {'default', 'enrolment'}

    def setUp(self):
        self.programme = CatalogProgramme.objects.create(name='Marketing Executive Level 4', code='PROG-ME-L4',
            external_id='PROG-ME-L4', level=4, total_cost=6000, epa_cost=900, status='draft')
        self.home = CatalogCohort.objects.create(programme=self.programme, name='Feb 2027',
            external_id='home', start_date='2027-01-15', training_end_date='2028-01-31', epa_period=5)
        self.group = CatalogGroup.objects.create(cohort=self.home, name='Group 1', external_id='g1',
            allocation_enabled=True, accept_new_learners=True,
            occupancy_verified_at=timezone.now(), occupancy_verification_evidence='Synthetic empty roster',
            occupancy_verified_members=[])
        CohortGroupPool.objects.create(programme_id=str(self.programme.pk), cohort_id=str(self.home.pk),
            verified_members={str(self.group.pk): []}, verified_at=timezone.now(),
            verification_evidence='Synthetic empty roster')
        self.source = EnrolmentUser.all_learners.create(username='Synthetic Finish learner',
            email='finish@example.test', learner_type='apprenticeship', programme=self.programme.name,
            cohort=self.home.name, status='FullUser', programme_status='Onboarding', onboarding_status='In progress')
        self.profile = LearnerProfile.objects.create(enrolment_id=self.source.pk,
            programme_id='PROG-ME-L4', cohort_id='home', cohort=self.home.name)
        self.row = Assessment.objects.create(learner_id=self.source.pk, learner_kind='apprenticeship',
            configuration=defaults(), configuration_version=1, pathway='marketing', selected_programme='ME_L4',
            confirmed_at=timezone.now(), selection_confirmed_at=timezone.now(),
            review={'keepThis': 'saved review',
                    'programmeAssignment': {'status': 'APPLIED', 'cohortId': str(self.home.pk),
                                            'cohortName': self.home.name},
                    'allocationStatus': {'status': 'provisional'}})
        layout = patch('enrolment_api.wizard_layout.current_layout', return_value={'programmeSuitability': defaults()})
        layout.start(); self.addCleanup(layout.stop)
        # These historical Finish fixtures have no published Your Modules step.
        # The PostgreSQL wizard-layout query is unavailable in SQLite.
        modules_layout = patch('programme_suitability.your_modules.published_layout', return_value=(None, None))
        modules_layout.start(); self.addCleanup(modules_layout.stop)
        self.deliveries = []
        for index, name in enumerate(('Planning', 'Social Media', 'MarTech')):
            module = CatalogModule.objects.create(programme=self.programme, name=name, weeks=4,
                external_id=f'home-module-{index}')
            revision = CatalogModuleRevision.objects.create(module=module, number=1, name=name, weeks=4,
                source_curriculum={'planned_otj_hours': str(40 + index)})
            self.deliveries.append(CatalogDelivery.objects.create(group=self.group, module=module,
                module_revision=revision, start_date=f'2027-0{index + 2}-01'))
        for target, value in (('advance_learner', None), ('to_board', {'user': {'id': str(self.source.pk)}})):
            mock = patch.object(views, target, return_value=value)
            mock.start(); self.addCleanup(mock.stop)

    def request(self, body=None, *, own=True, pk=None):
        request = RequestFactory().patch('/', json.dumps(body or {'onboardingStatus': 'Submitted',
            'assignHomeCohortModules': True}), content_type='application/json')
        request.login_account = SimpleNamespace(is_active=True, role='learner' if own else 'admin', subject_id=self.source.pk)
        return views.enrolment_user_detail(request, pk=pk or self.source.pk)

    def reload(self):
        self.source.refresh_from_db(); self.profile.refresh_from_db(); self.row.refresh_from_db()

    def test_finish_assigns_verified_group_but_defers_modules_for_every_learner(self):
        self.row.review = {**self.row.review, 'potentialPriorLearning': ['social-media']}; self.row.save()
        alternative = CatalogCohort.objects.create(programme=self.programme, name='October 2026',
            start_date='2026-10-01', training_end_date='2027-12-01', epa_period=0)
        group = CatalogGroup.objects.create(cohort=alternative, name='Alternative')
        CatalogDelivery.objects.create(group=group, module=self.deliveries[1].module,
            module_revision=self.deliveries[1].module_revision, start_date='2027-02-15')
        with patch('enrollment_service.lms_readonly.get_cohort_groups', side_effect=AssertionError('No LMS')):
            response = self.request()
        self.assertEqual(response.status_code, 200, response.content)
        self.reload()
        self.assertIsNone(self.source.learning_plan)
        self.assertIsNone(self.profile.learning_plan)
        self.assertEqual(self.row.review['trainingPlanApproval']['status'], 'awaiting_assessment')
        self.assertEqual(self.source.group, 'Group 1')
        self.assertEqual(self.profile.group_id, str(self.group.pk))
        self.assertEqual(self.profile.group_name, 'Group 1')
        allocation = CohortGroupAllocation.objects.get(learner_id=self.source.pk)
        self.assertEqual((allocation.group_id, allocation.seat), (str(self.group.pk), 1))
        self.assertEqual(self.source.onboarding_status, 'Submitted')
        self.assertEqual(self.row.review['keepThis'], 'saved review')

    def test_normal_saves_do_not_assign(self):
        response = self.request({'phone': '0123456789'})
        self.assertEqual(response.status_code, 200, response.content)
        self.reload(); self.assertIsNone(self.source.learning_plan)
        self.assertNotIn('wizardModulesAssignment', self.row.review)

    def test_staff_finish_defers_modules_and_allows_controlled_manual_home_allocation(self):
        from django.db import transaction
        from .wizard_finish import assign_home_modules
        from .allocation_service import manual_change
        with transaction.atomic():
            assign_home_modules(self.source.pk, using='default')
            EnrolmentUser.all_learners.filter(pk=self.source.pk).update(onboarding_status='Completed')
        self.reload()
        self.assertIsNone(self.source.learning_plan)
        self.assertFalse(CohortGroupAllocation.objects.exists())
        self.assertEqual(self.row.review['trainingPlanApproval']['status'], 'awaiting_assessment')
        placed = manual_change(self.source.pk, self.home.pk, self.group.pk,
                               actor='admin', reason='Reviewed staff-completed onboarding')
        self.assertEqual(placed.status, 'assigned')
        self.reload()
        self.assertIsNone(self.source.learning_plan)

    def test_repeat_finish_does_not_duplicate_or_restore_later_removed_modules(self):
        self.assertEqual(self.request().status_code, 200)
        self.reload(); marker = self.row.review['trainingPlanApproval']
        EnrolmentUser.all_learners.filter(pk=self.source.pk).update(learning_plan=[])
        self.assertEqual(self.request().status_code, 200)
        self.reload(); self.assertEqual(self.source.learning_plan, [])
        self.assertEqual(self.row.review['trainingPlanApproval'], marker)

    def test_existing_plan_and_saved_group_are_preserved(self):
        # The isolated SQLite runner keeps its two aliases in separate memory
        # databases; the deployed PostgreSQL aliases point to one physical DB.
        from .wizard_finish import assign_home_modules
        existing = [{'moduleId': 'manual-module', 'hours': 8, 'evidence': 'keep'}]
        EnrolmentUser.all_learners.filter(pk=self.source.pk).update(learning_plan=existing, group='Group 1')
        LearnerProfile.objects.filter(pk=self.profile.pk).update(group_id='g1', group_name='Group 1', learning_plan=existing)
        with patch('programme_suitability.wizard_finish.assign_home_modules',
                   side_effect=lambda learner_id: assign_home_modules(learner_id, using='default')):
            response = self.request(own=False)
        self.assertEqual(response.status_code, 200, response.content)
        self.reload(); self.assertEqual(self.source.learning_plan, existing)
        self.assertEqual(self.profile.learning_plan, existing)
        self.assertEqual((self.source.group, self.profile.group_id), ('Group 1', 'g1'))

    def test_existing_group_membership_needs_review_without_changing_placement(self):
        EnrolmentUser.all_learners.filter(pk=self.source.pk).update(group='Group 1')
        LearnerProfile.objects.filter(pk=self.profile.pk).update(group_id='g1', group_name='Group 1')
        other = CatalogGroup.objects.create(cohort=self.home, name='Group 2')
        module = CatalogModule.objects.create(programme=self.programme, name='Different group module', weeks=4)
        revision = CatalogModuleRevision.objects.create(module=module, number=1, name=module.name, weeks=4)
        CatalogDelivery.objects.create(group=other, module=module, module_revision=revision, start_date='2027-02-01')
        self.assertEqual(self.request().status_code, 409)
        self.reload(); self.assertIsNone(self.source.learning_plan)
        self.assertEqual(self.profile.group_id, 'g1')
        self.assertFalse(CohortGroupAllocation.objects.exists())
        self.assertEqual(self.source.onboarding_status, 'In progress')

    def test_assignment_and_status_roll_back_together_when_save_fails(self):
        with patch('programme_suitability.approved_plan.defer',
                   side_effect=DatabaseError('Synthetic pending-state write failure')) as save:
            response = self.request()
        save.assert_called_once()
        self.assertEqual(response.status_code, 503)
        self.reload(); self.assertIsNone(self.source.learning_plan); self.assertIsNone(self.profile.learning_plan)
        self.assertEqual(self.source.onboarding_status, 'In progress')
        self.assertNotIn('wizardModulesAssignment', self.row.review)

    def test_missing_home_schedule_does_not_mark_submitted_or_choose_another_cohort(self):
        CatalogDelivery.objects.update(archived_at=timezone.now())
        self.assertEqual(self.request().status_code, 409)
        self.reload(); self.assertIsNone(self.source.learning_plan)
        self.assertEqual(self.source.onboarding_status, 'In progress')

    def test_finish_preserves_assessment_validation_and_learner_permissions(self):
        self.row.selection_confirmed_at = None; self.row.save()
        with patch('enrolment_api.wizard_layout.current_layout', return_value={'programmeSuitability': {'enabled': True}}):
            self.assertEqual(self.request().status_code, 409)
        self.assertIn(self.request(pk=self.source.pk + 1).status_code, (403, 404))
        self.reload(); self.assertIsNone(self.source.learning_plan)

    def test_flag_requires_finish_status_and_boolean_value(self):
        self.assertEqual(self.request({'assignHomeCohortModules': True}).status_code, 400)
        self.assertEqual(self.request({'assignHomeCohortModules': 'true', 'onboardingStatus': 'Submitted'}).status_code, 400)

    def test_explicitly_empty_existing_plan_is_not_repopulated_on_first_finish(self):
        EnrolmentUser.all_learners.filter(pk=self.source.pk).update(training_plan=[])
        self.assertEqual(self.request().status_code, 409)
        self.reload(); self.assertEqual(self.source.training_plan, [])
        self.assertIsNone(self.source.learning_plan)
        self.assertFalse(CohortGroupAllocation.objects.exists())
        self.assertEqual(self.source.onboarding_status, 'In progress')

    def test_unassigned_ambiguous_groups_do_not_cause_implicit_group_allocation(self):
        other = CatalogGroup.objects.create(cohort=self.home, name='Group 2')
        module = CatalogModule.objects.create(programme=self.programme, name='Social Media', weeks=4)
        revision = CatalogModuleRevision.objects.create(module=module, number=1, name=module.name, weeks=4)
        CatalogDelivery.objects.create(group=other, module=module, module_revision=revision, start_date='2027-02-01')
        self.assertEqual(self.request().status_code, 409)
        self.reload(); self.assertIsNone(self.source.learning_plan)
        self.assertFalse(self.source.group); self.assertFalse(self.profile.group_id)
        self.assertEqual(self.source.onboarding_status, 'In progress')

    def test_learning_plan_read_keeps_the_finished_catalogue_snapshot_without_lms_substitution(self):
        self.assertEqual(self.request().status_code, 200)
        self.reload()
        from learner_api.learning_plan import _serialize
        with patch('learner_api.learning_plan._meetings', return_value=([], '')), \
             patch('learner_api.learning_plan.learner_programme_modules', side_effect=AssertionError('No LMS fallback')):
            payload = _serialize(self.source)
        self.assertEqual(payload['plan'], [])
        self.assertIsNone(self.source.learning_plan)
