"""Isolated catalogue allocation regressions; no LMS or shared database access."""
from datetime import date
from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from django.test import Client, TestCase, override_settings
from django.utils import timezone

from learner_api.models import EnrolmentUser, LearnerProfile, StaffUser
from learner_api.mappers import to_board
from enrolment_api.document_templates.service import final_learner_document_ready
from login.models import LoginAccount
from login.sessions import COOKIE_NAME, issue_session
from .allocation_service import (
    AllocationError, allocation_payload, configure_group, group_availability, manual_change,
    membership_report, curriculum_reference_options, resolve_curriculum_group,
    profile_placement, submit_onboarding, acknowledge_cohort_review, verify_memberships, withdraw,
)
from .catalog_models import CatalogCohort, CatalogDelivery, CatalogGroup, CatalogModule, CatalogModuleRevision, CatalogProgramme
from .configuration import defaults
from .models import Assessment, CohortGroupAllocation, CohortGroupAllocationEvent, CohortGroupPool
from .wizard_finish import FinishModulesError


@override_settings(ENROLMENT_PROGRAMME_SOURCE='catalogue')
class CatalogueAllocationTests(TestCase):
    databases = {'default', 'enrolment'}

    def setUp(self):
        self.programme = CatalogProgramme.objects.create(
            name='Marketing Executive Level 4', code='PROG-ME-L4', level=4,
            total_cost=Decimal('6000'), epa_cost=Decimal('500'), status='active',
        )
        self.cohort = self.make_cohort('Feb 2027', '2027-02-01')
        self.groups = [self.make_group(self.cohort, f'G{index}', index) for index in (1, 2, 3)]
        self.source = self.make_learner(9901)
        self.row = Assessment.objects.create(
            learner_id=self.source.pk, learner_kind='apprenticeship', configuration_version=1,
            configuration=defaults(), pathway='marketing', selected_programme='ME_L4',
            confirmed_at=timezone.now(), selection_confirmed_at=timezone.now(),
            review={'programmeAssignment': {'status': 'APPLIED', 'cohortId': str(self.cohort.pk),
                                             'cohortName': self.cohort.name},
                    'allocationStatus': {'status': 'provisional'}},
        )
        self.pool = self.verify_empty(self.cohort)
        # This SQLite fixture has no PostgreSQL wizard-layout publication.
        # The existing no-Your-Modules Finish path must remain compatible.
        layout_pin = patch('programme_suitability.your_modules.published_layout', return_value=(None, None))
        layout_pin.start()
        self.addCleanup(layout_pin.stop)

    def make_cohort(self, name, start):
        return CatalogCohort.objects.create(
            programme=self.programme, name=name, start_date=start,
            training_end_date='2028-01-31', epa_period=None, epa_unit='months',
        )

    def make_group(self, cohort, name, priority):
        group = CatalogGroup.objects.create(
            cohort=cohort, name=name, allocation_priority=priority,
            weekday=2, start_time='09:00', end_time='11:00',
        )
        module = CatalogModule.objects.filter(programme=self.programme, name='Shared cohort curriculum').first()
        if module is None:
            module = CatalogModule.objects.create(programme=self.programme, name='Shared cohort curriculum', weeks=4)
            revision = CatalogModuleRevision.objects.create(
                module=module, number=1, name=module.name, weeks=4, ksbs=[], weekly_topics=[],
            )
        else:
            revision = CatalogModuleRevision.objects.get(module=module, number=1)
        CatalogDelivery.objects.create(group=group, module=module, module_revision=revision,
                                       start_date=cohort.start_date)
        return group

    def make_learner(self, identifier):
        return EnrolmentUser.all_learners.using('default').create(
            id=identifier, programme=self.programme.name, cohort=self.cohort.name, group='',
            learner_type='apprenticeship', programme_status='Onboarding',
            onboarding_status='Not started',
        )

    def verify_empty(self, cohort):
        cohort.groups.update(allocation_enabled=True, accept_new_learners=True,
                             occupancy_verified_at=timezone.now(),
                             occupancy_verification_evidence='Synthetic empty group checked',
                             occupancy_verified_members=[])
        if hasattr(self, 'groups'):
            for group in self.groups:
                if group.cohort_id == cohort.pk:
                    group.refresh_from_db()
        return CohortGroupPool.objects.create(
            programme_id=str(cohort.programme_id), cohort_id=str(cohort.pk),
            verified_members={str(group.pk): [] for group in cohort.groups.all()},
            verified_at=timezone.now(), verification_evidence='Synthetic owner-approved empty roster',
        )

    def set_group_baseline(self, members_by_group):
        for group in self.groups:
            group.occupancy_verified_members = members_by_group[str(group.pk)]
            group.save(update_fields=['occupancy_verified_members'])

    def test_submitted_once_allocates_one_seat_and_staff_completion_does_not_add_one(self):
        self.assertFalse(final_learner_document_ready(self.source))
        first = submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        self.assertEqual((first.status, first.group_id, first.seat), ('assigned', str(self.groups[0].pk), 1))
        self.source.refresh_from_db()
        self.assertEqual((self.source.onboarding_status, self.source.group), ('Submitted', 'G1'))
        self.assertTrue(final_learner_document_ready(self.source))
        self.assertEqual(len(self.source.learning_plan), 1)
        self.assertEqual(self.source.learning_plan[0]['groupName'], 'G1')
        self.row.refresh_from_db()
        self.assertEqual(self.row.review['wizardModulesAssignment']['groupId'], str(self.groups[0].pk))
        self.assertEqual(submit_onboarding(self.source.pk, today=date(2027, 1, 15)).pk, first.pk)
        EnrolmentUser.all_learners.using('default').filter(pk=self.source.pk).update(onboarding_status='Completed')
        self.source.refresh_from_db()
        self.assertTrue(final_learner_document_ready(self.source))
        self.assertEqual(submit_onboarding(self.source.pk, today=date(2027, 1, 15)).pk, first.pk)
        self.assertEqual(CohortGroupAllocation.objects.count(), 1)
        self.assertEqual(CohortGroupAllocationEvent.objects.count(), 1)

    def test_finish_saves_proposal_without_changing_official_group_plan(self):
        original = CatalogModule.objects.get(programme=self.programme, name='Shared cohort curriculum')
        later = CatalogModule.objects.create(programme=self.programme, name='Later academic module', weeks=4)
        revision = CatalogModuleRevision.objects.create(
            module=later, number=1, name=later.name, weeks=4, ksbs=[], weekly_topics=[])
        deliveries = [CatalogDelivery.objects.create(
            group=group, module=later, module_revision=revision, start_date='2027-04-01')
            for group in self.groups]
        deliveries = [CatalogDelivery.objects.get(pk=delivery.pk) for delivery in deliveries]
        home = CatalogDelivery.objects.get(group=self.groups[0], module=original)
        proposal = {'data': {'evaluatedOn': '2027-01-15', 'offerings': [
            {'id': str(home.pk), 'home': True, 'moduleId': str(original.pk),
             'cohortId': str(self.cohort.pk), 'start': home.start_date.isoformat(),
             'end': home.end_date.isoformat(), 'revisionId': str(home.module_revision_id)},
            {'id': str(deliveries[1].pk), 'home': True, 'moduleId': str(later.pk),
             'cohortId': str(self.cohort.pk), 'start': deliveries[1].start_date.isoformat(),
             'end': deliveries[1].end_date.isoformat(), 'revisionId': str(revision.pk)}]},
            'state': {'excludedModuleIds': [str(original.pk)], 'fixedModuleIds': [],
                      'selectableModuleIds': [str(later.pk)]},
            'saved': {'selections': [{'moduleId': str(later.pk), 'deliveryId': str(deliveries[1].pk)}]}}
        with patch('programme_suitability.your_modules_proposal.for_finish', return_value=proposal):
            assigned = submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        self.source.refresh_from_db()
        self.assertEqual((assigned.status, self.source.onboarding_status), ('assigned', 'Submitted'))
        self.assertEqual(len(self.source.learning_plan), 2)
        official = {item['catalogueDeliveryId'] for item in self.source.learning_plan}
        self.assertEqual(official, {str(home.pk), str(deliveries[0].pk)})
        self.assertTrue(all(item['groupName'] == 'G1' for item in self.source.learning_plan))
        self.assertTrue(all('provisionalPriorLearning' not in item for item in self.source.learning_plan))
        self.row.refresh_from_db()
        accepted = self.row.review['yourModulesProposal']
        self.assertEqual(accepted['saved'], proposal['saved'])
        self.assertEqual(accepted['status'], 'provisional')
        submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        self.row.refresh_from_db()
        self.assertEqual(self.row.review['yourModulesProposal'], accepted)

    def test_normal_finish_requires_no_proposal_and_retains_automatic_assignment(self):
        with patch('programme_suitability.your_modules.learner_data', return_value={'status': 'ready'}), \
             patch('programme_suitability.your_modules_proposal.context', return_value={'excludedModuleIds': []}):
            assigned = submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        self.source.refresh_from_db()
        self.row.refresh_from_db()
        self.assertEqual(assigned.status, 'assigned')
        self.assertEqual(self.source.onboarding_status, 'Submitted')
        self.assertEqual(len(self.source.learning_plan), 1)
        self.assertNotIn('yourModulesProposal', self.row.review)

    def test_existing_plan_blocks_new_automatic_finish_without_consuming_a_seat(self):
        self.source.learning_plan = [{'moduleId': 'existing-manual-module'}]
        self.source.save(update_fields=['learning_plan'])
        with self.assertRaises(FinishModulesError):
            submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        self.source.refresh_from_db()
        self.assertEqual(self.source.onboarding_status, 'Not started')
        self.assertEqual(self.source.group, '')
        self.assertEqual(self.source.learning_plan, [{'moduleId': 'existing-manual-module'}])
        self.assertFalse(CohortGroupAllocation.objects.exists())

    @override_settings(ENROLMENT_PROGRAMME_SOURCE='catalogue')
    def test_learner_profile_board_tracks_provisional_assignment_and_withdrawal(self):
        profile = LearnerProfile.objects.create(
            id=9902, enrolment_id=self.source.pk, full_name='Synthetic learner',
            email='learner9901@example.test', programme=self.programme.name,
            programme_id=str(self.programme.pk), cohort=self.cohort.name,
            cohort_id=str(self.cohort.pk), lifecycle_status='onboarding',
        )
        provisional = to_board(self.source)
        self.assertEqual((provisional['programme']['cohort'], provisional['programme']['allocationStatus'],
                          provisional['contact']['groupMembership']),
                         (self.cohort.name, 'provisional', 'Not assigned yet'))

        allocation = submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        self.source.refresh_from_db(); profile.refresh_from_db()
        assigned = to_board(self.source)
        self.assertEqual((assigned['programme']['cohort'], assigned['programme']['allocationStatus'],
                          assigned['contact']['groupMembership']), (self.cohort.name, 'assigned', 'G1'))
        self.assertEqual((self.source.group, profile.group_name, profile.group_id, allocation.group_id),
                         ('G1', 'G1', str(self.groups[0].pk), str(self.groups[0].pk)))

        allocation = manual_change(self.source.pk, self.cohort.pk, self.groups[1].pk,
                                   actor='admin', reason='Updated group')
        self.source.refresh_from_db(); profile.refresh_from_db()
        moved = to_board(self.source)
        self.assertEqual((moved['contact']['groupMembership'], self.source.group, profile.group_name,
                          profile.group_id, allocation.group_id),
                         ('G2', 'G2', 'G2', str(self.groups[1].pk), str(self.groups[1].pk)))

        withdraw(self.source.pk, actor='admin', reason='Learner withdrew')
        self.source.refresh_from_db(); profile.refresh_from_db()
        removed = to_board(self.source)
        self.assertEqual((removed['programme']['allocationStatus'], removed['contact']['groupMembership']),
                         ('withdrawn', 'No group (withdrawn)'))
        self.assertEqual((self.source.group, profile.group_name, profile.group_id), ('', '', None))
        self.assertEqual(CohortGroupAllocation.objects.filter(learner_id=self.source.pk).count(), 1)

    @override_settings(ENROLMENT_PROGRAMME_SOURCE='catalogue')
    def test_waiting_learner_board_does_not_show_previous_group(self):
        profile = LearnerProfile.objects.create(
            id=9902, enrolment_id=self.source.pk, full_name='Synthetic learner',
            email='learner9901@example.test', programme=self.programme.name,
            programme_id=str(self.programme.pk), cohort=self.cohort.name,
            cohort_id=str(self.cohort.pk), lifecycle_status='onboarding',
        )
        for group in self.groups:
            group.maximum_capacity = 1
            group.save(update_fields=['maximum_capacity'])
        self.set_group_baseline({str(group.pk): [index] for index, group in enumerate(self.groups, 1)})
        submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        self.source.refresh_from_db(); profile.refresh_from_db()
        waiting = to_board(self.source)
        self.assertEqual((waiting['programme']['cohort'], waiting['programme']['allocationStatus'],
                          waiting['contact']['groupMembership']),
                         (self.cohort.name, 'awaiting_group', 'Awaiting Group Assignment'))
        self.assertEqual((self.source.group, profile.group_name, profile.group_id), ('', '', None))

    @override_settings(ENROLMENT_PROGRAMME_SOURCE='catalogue')
    def test_rollover_appears_on_board_and_updates_existing_profile(self):
        profile = LearnerProfile.objects.create(
            id=9902, enrolment_id=self.source.pk, full_name='Synthetic learner',
            email='learner9901@example.test', programme=self.programme.name,
            programme_id=str(self.programme.pk), cohort=self.cohort.name,
            cohort_id=str(self.cohort.pk), lifecycle_status='onboarding',
        )
        next_cohort = self.make_cohort('June 2027', '2027-06-01')
        next_group = self.make_group(next_cohort, 'G1', 1)
        self.verify_empty(next_cohort)
        changed = submit_onboarding(self.source.pk, today=date(2027, 2, 16))
        self.assertEqual(changed['status'], 'cohort_changed')
        self.source.refresh_from_db(); profile.refresh_from_db()
        self.assertFalse(final_learner_document_ready(self.source))
        rolled = to_board(self.source)
        self.assertEqual((rolled['programme']['cohort'], rolled['contact']['groupMembership']),
                         (next_cohort.name, 'Not assigned yet'))
        self.assertEqual((self.source.cohort, profile.cohort, profile.cohort_id,
                          self.source.group, profile.group_id),
                         (next_cohort.name, next_cohort.name, str(next_cohort.pk),
                          '', None))
        self.assertFalse(CohortGroupAllocation.objects.exists())
        self.assertEqual(submit_onboarding(self.source.pk, today=date(2027, 2, 16))['status'],
                         'cohort_review_required')
        with patch('enrolment_api.skills_radar.module_impact.learner_module_impact', return_value={
                'status': 'ready', 'cohortId': str(next_cohort.pk),
                'modules': [{'status': 'ready'}], 'savedLevels': {'ksb': 1}}), patch(
                'programme_suitability.your_modules.learner_data', return_value={
                    'status': 'ready', 'homeCohort': {'id': str(next_cohort.pk)}}):
            acknowledge_cohort_review(self.source.pk, 'skillsRadar', next_cohort.pk)
            acknowledge_cohort_review(self.source.pk, 'yourModules', next_cohort.pk)
        placed = submit_onboarding(self.source.pk, today=date(2027, 2, 16))
        self.assertEqual(placed.group_id, str(next_group.pk))
        self.source.refresh_from_db()
        self.assertEqual((self.source.onboarding_status, self.source.group), ('Submitted', next_group.name))

    @override_settings(ENROLMENT_PROGRAMME_SOURCE='catalogue')
    def test_historical_group_is_not_relabelled_as_provisional(self):
        self.source.group = 'Legacy Group'
        self.source.save(update_fields=['group'])
        self.assertIsNone(profile_placement(self.source))
        board = to_board(self.source)
        self.assertIsNone(board['programme']['allocationStatus'])
        self.assertEqual(board['contact']['groupMembership'], 'Legacy Group')
        self.source.group = ''
        self.source.save(update_fields=['group'])
        self.row.review.pop('allocationStatus')
        self.row.save(update_fields=['review'])
        self.assertIsNone(profile_placement(self.source))
        self.assertTrue(final_learner_document_ready(self.source))

    def test_priority_extends_past_g2_and_capacities_above_twenty(self):
        self.set_group_baseline({str(self.groups[0].pk): list(range(1, 21)),
                                 str(self.groups[1].pk): [21], str(self.groups[2].pk): []})
        self.groups[1].maximum_capacity = 1
        self.groups[1].save(update_fields=['maximum_capacity'])
        self.groups[2].maximum_capacity = 35
        self.groups[2].save(update_fields=['maximum_capacity'])
        allocation = submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        self.assertEqual((allocation.group_id, allocation.seat), (str(self.groups[2].pk), 1))
        self.assertEqual(group_availability(self.groups[2])['available'], 34)

    def test_numbered_group_order_ignores_legacy_priority_setting(self):
        self.groups[0].allocation_priority = 999
        self.groups[0].save(update_fields=['allocation_priority'])
        self.groups[1].allocation_priority = 1
        self.groups[1].save(update_fields=['allocation_priority'])
        allocation = submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        self.assertEqual(allocation.group_id, str(self.groups[0].pk))

    def test_closed_groups_wait_but_administrator_can_place_manually(self):
        CatalogGroup.objects.filter(pk__in=[group.pk for group in self.groups]).update(
            accept_new_learners=False, allocation_enabled=False,
        )
        allocation = submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        self.assertEqual(allocation.status, 'awaiting_group')
        placed = manual_change(self.source.pk, self.cohort.pk, self.groups[0].pk,
                               actor='admin', reason='Manual place in closed group')
        self.assertEqual((placed.status, placed.group_id), ('assigned', str(self.groups[0].pk)))

    def test_full_groups_keep_cohort_and_wait_for_administrator(self):
        for group in self.groups:
            group.maximum_capacity = 1
            group.save(update_fields=['maximum_capacity'])
        self.set_group_baseline({str(group.pk): [index] for index, group in enumerate(self.groups, 1)})
        allocation = submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        self.assertEqual((allocation.status, allocation.group_id, allocation.seat), ('awaiting_group', '', None))
        self.source.refresh_from_db()
        self.assertEqual((self.source.cohort, self.source.group), (self.cohort.name, ''))
        with self.assertRaises(AllocationError):
            manual_change(self.source.pk, self.cohort.pk, self.groups[0].pk,
                          actor='admin', reason='Assign waiting learner')
        self.groups[0].maximum_capacity = 2
        self.groups[0].save(update_fields=['maximum_capacity'])
        assigned = manual_change(self.source.pk, self.cohort.pk, self.groups[0].pk,
                                 actor='admin', reason='Capacity approved')
        self.assertEqual((assigned.status, assigned.seat), ('assigned', 2))

    def test_started_cohort_stays_selected_until_intake_window_closes(self):
        next_cohort = self.make_cohort('June 2027', '2027-06-01')
        self.make_group(next_cohort, 'G1', 1)
        self.verify_empty(next_cohort)
        allocation = submit_onboarding(self.source.pk, today=date(2027, 2, 1))
        self.source.refresh_from_db()
        self.assertEqual((self.source.cohort, self.source.group), (self.cohort.name, 'G1'))
        self.assertEqual(allocation.pool.cohort_id, str(self.cohort.pk))
        self.row.refresh_from_db()
        self.assertEqual(self.row.review['programmeAssignment']['cohortId'], str(self.cohort.pk))

    def test_missing_next_intake_requires_review_without_changing_saved_cohort(self):
        self.assertEqual(submit_onboarding(self.source.pk, today=date(2027, 2, 16))['status'], 'review_required')
        self.source.refresh_from_db(); self.row.refresh_from_db()
        self.assertEqual(self.source.cohort, self.cohort.name)
        self.assertEqual(self.row.review['allocationStatus']['reason'], 'current_intake_missing_or_ambiguous')

    def test_rollover_uses_named_intake_not_unrelated_training_date(self):
        unavailable = self.make_cohort('March 2027', '2027-03-01')
        next_cohort = self.make_cohort('June 2027', '2027-06-01')
        self.make_group(next_cohort, 'G1', 1)
        self.verify_empty(next_cohort)
        result = submit_onboarding(self.source.pk, today=date(2027, 2, 16))
        self.assertEqual(result['current']['cohortId'], str(next_cohort.pk))
        self.assertNotEqual(result['current']['cohortId'], str(unavailable.pk))
        self.assertFalse(CohortGroupAllocation.objects.exists())

    def test_unverified_occupancy_never_uses_empty_pool_as_zero(self):
        CatalogGroup.objects.filter(pk__in=[group.pk for group in self.groups]).update(
            occupancy_verified_at=None,
        )
        allocation = submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        self.assertEqual(allocation['status'], 'review_required')
        self.assertIsNone(group_availability(self.groups[0])['available'])
        self.assertIsNone(group_availability(self.groups[0])['assigned'])

    def test_selected_empty_group_can_activate_without_certifying_siblings(self):
        legacy_roster = self.pool.verified_members.copy()
        historical = self.make_learner(9903)
        historical.group = self.groups[0].name
        historical.save(update_fields=['group'])
        LearnerProfile.objects.create(
            id=9904, enrolment_id=historical.pk, full_name='Existing learner',
            email='existing9903@example.test', programme=self.programme.name,
            programme_id=str(self.programme.pk), cohort=self.cohort.name,
            cohort_id=str(self.cohort.pk), group_name=self.groups[0].name,
            group_id=str(self.groups[0].pk), lifecycle_status='onboarding',
        )
        CatalogGroup.objects.filter(pk__in=[group.pk for group in self.groups]).update(
            allocation_enabled=False, occupancy_verified_members=None,
            occupancy_verified_at=None, occupancy_verification_evidence='',
        )
        with self.assertRaises(AllocationError):
            configure_group(self.groups[1].pk, maximum_capacity=20, accept_new_learners=True)
        verified = verify_memberships(self.cohort.pk, {str(self.groups[1].pk): []},
                                      actor='admin', evidence='New empty group checked')
        self.assertTrue(verified['verified'])
        self.assertEqual(verified['groups'], 1)
        configure_group(self.groups[1].pk, maximum_capacity=25, accept_new_learners=True)
        placed = submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        self.assertEqual((placed.group_id, placed.seat), (str(self.groups[1].pk), 1))
        self.assertIsNone(group_availability(self.groups[0])['available'])
        self.groups[1].refresh_from_db()
        self.assertEqual(group_availability(self.groups[1])['available'], 24)
        historical.refresh_from_db()
        self.assertEqual(historical.group, self.groups[0].name)
        self.assertFalse(CohortGroupAllocation.objects.filter(learner_id=historical.pk).exists())
        self.pool.refresh_from_db()
        self.assertEqual(self.pool.verified_members, legacy_roster)

    def test_occupied_group_must_raise_capacity_before_activation(self):
        self.set_group_baseline({str(self.groups[0].pk): list(range(1, 22)),
                                 str(self.groups[1].pk): [], str(self.groups[2].pk): []})
        with self.assertRaises(AllocationError) as failure:
            configure_group(self.groups[0].pk, maximum_capacity=20, accept_new_learners=True)
        self.assertEqual(failure.exception.code, 'capacity_below_occupancy')
        value = configure_group(self.groups[0].pk, maximum_capacity=25, accept_new_learners=True)
        self.assertEqual((value['assigned'], value['available']), (21, 4))

    def test_occupied_group_rejects_false_zero_and_requires_only_its_roster(self):
        historical = self.make_learner(9903)
        historical.group = self.groups[0].name
        historical.save(update_fields=['group'])
        LearnerProfile.objects.create(
            id=9904, enrolment_id=historical.pk, full_name='Existing learner',
            email='existing9903@example.test', programme=self.programme.name,
            programme_id=str(self.programme.pk), cohort=self.cohort.name,
            cohort_id=str(self.cohort.pk), group_name=self.groups[0].name,
            group_id=str(self.groups[0].pk), lifecycle_status='onboarding',
        )
        CatalogGroup.objects.filter(pk__in=[group.pk for group in self.groups]).update(
            occupancy_verified_members=None, occupancy_verified_at=None,
            occupancy_verification_evidence='',
        )
        result = verify_memberships(self.cohort.pk, {str(self.groups[0].pk): []},
                                    actor='admin', evidence='Incorrect empty count')
        self.assertFalse(result['verified'])
        self.assertFalse(CohortGroupAllocation.objects.exists())
        result = verify_memberships(self.cohort.pk, {str(self.groups[0].pk): [historical.pk]},
                                    actor='admin', evidence='Group-specific roster')
        self.assertTrue(result['verified'])
        self.groups[0].refresh_from_db()
        self.assertEqual(group_availability(self.groups[0])['assigned'], 1)
        self.assertIsNone(group_availability(self.groups[1])['available'])
        self.assertFalse(CohortGroupAllocation.objects.exists())

    def test_zero_rejected_when_unlinked_profile_has_same_group_name(self):
        LearnerProfile.objects.create(
            id=9904, enrolment_id=None, full_name='Unlinked historical learner',
            email='unlinked9904@example.test', programme=self.programme.name,
            cohort=self.cohort.name, group_name=self.groups[0].name,
            lifecycle_status='active',
        )
        result = verify_memberships(self.cohort.pk, {str(self.groups[0].pk): []},
                                    actor='admin', evidence='Incorrect zero roster')
        self.assertFalse(result['verified'])
        self.assertEqual(result['unresolved'][0]['reason'], 'unlinked_profile_placement')
        self.assertFalse(CohortGroupAllocation.objects.exists())

    def test_preexisting_allocation_row_is_not_adopted(self):
        legacy = CohortGroupAllocation.objects.create(
            learner_id=self.source.pk, learner_kind='apprenticeship', pool=self.pool,
            group_id=str(self.groups[0].pk), group_name=self.groups[0].name, seat=1,
            pathway='marketing', academic_ids=[], offerings=[], configuration_version=1,
            selection_revision=1,
        )
        self.assertFalse(legacy.managed_by_auto_allocation)
        self.assertEqual(submit_onboarding(self.source.pk, today=date(2027, 1, 15)).pk, legacy.pk)
        with self.assertRaises(AllocationError):
            manual_change(self.source.pk, self.cohort.pk, self.groups[1].pk,
                          actor='admin', reason='Attempted change')
        with self.assertRaises(AllocationError):
            withdraw(self.source.pk, actor='admin', reason='Attempted withdrawal')
        legacy.refresh_from_db()
        self.assertEqual((legacy.group_id, legacy.seat, legacy.status), (str(self.groups[0].pk), 1, 'assigned'))
        self.assertFalse(CohortGroupAllocationEvent.objects.exists())

    def test_existing_ungrouped_learner_is_not_manually_adopted(self):
        self.source.onboarding_status = 'Completed'
        self.source.save(update_fields=['onboarding_status'])
        with self.assertRaises(AllocationError) as failure:
            manual_change(self.source.pk, self.cohort.pk, self.groups[0].pk,
                          actor='admin', reason='Historical ungrouped learner')
        self.assertEqual(failure.exception.code, 'forward_only')
        self.assertFalse(CohortGroupAllocation.objects.exists())
        self.source.refresh_from_db()
        self.assertEqual((self.source.onboarding_status, self.source.group), ('Completed', ''))

    def test_manual_reassignment_and_withdrawal_release_previous_seat(self):
        CatalogDelivery.objects.filter(group=self.groups[1]).update(start_date='2027-03-01')
        submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        moved = manual_change(self.source.pk, self.cohort.pk, self.groups[1].pk,
                              actor='admin', reason='Schedule agreed')
        self.assertEqual((moved.group_id, moved.seat), (str(self.groups[1].pk), 1))
        self.source.refresh_from_db()
        self.assertEqual(self.source.learning_plan[0]['groupName'], 'G2')
        self.assertEqual(self.source.learning_plan[0]['startDate'], '2027-03-01')
        self.assertEqual(group_availability(self.groups[0])['assigned'], 0)
        self.assertEqual(group_availability(self.groups[1])['assigned'], 1)
        self.assertIsNone(allocation_payload(self.source.pk)['curriculumChangeReview'])
        withdrawn = withdraw(self.source.pk, actor='admin', reason='Learner withdrawn')
        self.assertEqual((withdrawn.status, withdrawn.seat), ('withdrawn', None))
        self.assertEqual(group_availability(self.groups[1])['assigned'], 0)
        self.assertEqual(len(allocation_payload(self.source.pk)['history']), 3)

    def test_withdrawal_with_ambiguous_profile_rolls_back_all_placement_changes(self):
        assigned = submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        for identifier in (9902, 9903):
            LearnerProfile.objects.create(
                id=identifier, enrolment_id=self.source.pk, full_name=f'Synthetic {identifier}',
                email=f'learner{identifier}@example.test', programme=self.programme.name,
                cohort=self.cohort.name, group_name='G1', group_id=str(self.groups[0].pk),
                lifecycle_status='onboarding',
            )
        with self.assertRaises(AllocationError) as failure:
            withdraw(self.source.pk, actor='admin', reason='Learner withdrew')
        self.assertEqual(failure.exception.code, 'profile_ambiguous')
        assigned.refresh_from_db(); self.source.refresh_from_db()
        self.assertEqual((assigned.status, self.source.programme_status, self.source.group),
                         ('assigned', 'Onboarding', 'G1'))

    def test_capacity_cannot_be_reduced_below_current_occupancy(self):
        submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        with self.assertRaises(AllocationError):
            configure_group(self.groups[0].pk, maximum_capacity=0, accept_new_learners=True)
        configure_group(self.groups[0].pk, maximum_capacity=30, accept_new_learners=True)
        configure_group(self.groups[0].pk, maximum_capacity=1, accept_new_learners=True)
        self.groups[0].refresh_from_db()
        self.assertEqual(group_availability(self.groups[0])['status'], 'Full')

    def test_verified_historical_learner_withdrawal_is_outside_new_workflow(self):
        historical = self.make_learner(9903)
        historical.group = self.groups[0].name
        historical.save(using='default', update_fields=['group'])
        LearnerProfile.objects.create(
            id=9904, enrolment_id=historical.pk, full_name='Historical learner',
            email='historical9903@example.test', programme=self.programme.name,
            programme_id=str(self.programme.pk), cohort=self.cohort.name,
            cohort_id=str(self.cohort.pk), group_name=self.groups[0].name,
            group_id=str(self.groups[0].pk), lifecycle_status='onboarding',
        )
        self.set_group_baseline({str(group.pk): [historical.pk] if group == self.groups[0] else []
                                 for group in self.groups})
        self.assertEqual(group_availability(self.groups[0])['assigned'], 1)
        with self.assertRaises(AllocationError):
            withdraw(historical.pk, actor='admin', reason='Learner withdrew')
        historical.refresh_from_db()
        self.assertEqual((historical.programme_status, historical.group), ('Onboarding', self.groups[0].name))
        self.assertEqual(group_availability(self.groups[0])['assigned'], 1)

    def test_historical_membership_blocks_group_archival_without_a_ledger_row(self):
        from .allocation_service import has_active_assignments
        historical = self.make_learner(9903)
        historical.group = self.groups[0].name
        historical.save(using='default', update_fields=['group'])
        self.assertTrue(has_active_assignments(self.groups[0]))

    def test_profile_only_historical_membership_blocks_group_archival(self):
        from .allocation_service import has_active_assignments

        LearnerProfile.objects.create(
            id=9904, enrolment_id=self.source.pk, full_name='Profile-only historical learner',
            email='profile9904@example.test', programme=self.programme.name,
            programme_id=str(self.programme.pk), cohort=self.cohort.name,
            cohort_id=str(self.cohort.pk), group_name=self.groups[0].name,
            group_id=str(self.groups[0].pk), lifecycle_status='active',
        )
        self.assertTrue(has_active_assignments(self.groups[0]))
        self.assertFalse(CohortGroupAllocation.objects.exists())

    def test_unverified_historical_withdrawal_does_not_silently_release_a_seat(self):
        historical = self.make_learner(9903)
        historical.group = self.groups[0].name
        historical.save(using='default', update_fields=['group'])
        with self.assertRaises(AllocationError):
            withdraw(historical.pk, actor='admin', reason='Learner withdrew')
        historical.refresh_from_db()
        self.assertEqual((historical.programme_status, historical.group), ('Onboarding', self.groups[0].name))

    def test_manual_change_does_not_adopt_historical_member(self):
        self.set_group_baseline({str(group.pk): [self.source.pk] if group == self.groups[0] else []
                                 for group in self.groups})
        self.source.group = self.groups[0].name
        self.source.save(update_fields=['group'])
        with self.assertRaises(AllocationError):
            manual_change(self.source.pk, self.cohort.pk, self.groups[0].pk,
                          actor='admin', reason='Existing membership')
        self.assertFalse(CohortGroupAllocation.objects.filter(learner_id=self.source.pk).exists())

    def test_verified_roster_requires_stable_group_identity(self):
        self.groups[0].occupancy_verified_at = None
        self.groups[0].save(update_fields=['occupancy_verified_at'])
        roster = {str(group.pk): [] for group in self.groups}
        roster[str(self.groups[0].pk)] = [self.source.pk]
        result = verify_memberships(self.cohort.pk, roster, actor='admin', evidence='Roster export')
        self.assertFalse(result['verified'])
        self.assertEqual(result['unresolved'][0]['reason'], 'stable_group_identity_unresolved')
        LearnerProfile.objects.create(id=9902, enrolment_id=self.source.pk, full_name='Synthetic learner',
                                      email='learner9901@example.test', programme=self.programme.name,
                                      programme_id=str(self.programme.pk), cohort=self.cohort.name,
                                      cohort_id=str(self.cohort.pk), group_name=self.groups[0].name,
                                      group_id=str(self.groups[0].pk), lifecycle_status='onboarding')
        self.source.group = self.groups[0].name
        self.source.save(using='default', update_fields=['group'])
        self.groups[0].maximum_capacity = 1
        self.groups[0].save(update_fields=['maximum_capacity'])
        verified = verify_memberships(self.cohort.pk, roster, actor='admin', evidence='Roster export')
        self.assertTrue(verified['verified'])
        self.assertTrue(membership_report(self.cohort)['verified'])

    def test_differing_pinned_revisions_need_reference_before_group(self):
        first = CatalogDelivery.objects.get(group=self.groups[0])
        different = CatalogModuleRevision.objects.create(
            module=first.module, number=2, name='Different curriculum', weeks=5,
            ksbs=[], weekly_topics=[],
        )
        CatalogDelivery.objects.filter(group=self.groups[1]).update(module_revision=different)
        self.assertTrue(curriculum_reference_options(self.cohort)['referenceRequired'])
        self.assertEqual(resolve_curriculum_group(self.cohort, self.source.pk)[1], 'curriculum_reference_required')
        self.cohort.reference_group = self.groups[1]
        self.cohort.save(update_fields=['reference_group'])
        group, mode = resolve_curriculum_group(self.cohort, self.source.pk)
        self.assertEqual((group.pk, mode), (self.groups[1].pk, 'reference'))
        with self.assertRaises(AllocationError):
            submit_onboarding(self.source.pk, today=date(2027, 1, 15))

    def test_equivalent_pinned_revisions_need_no_reference_setting(self):
        first = CatalogDelivery.objects.get(group=self.groups[0])
        CatalogDelivery.objects.filter(group__in=self.groups[1:]).update(
            module=first.module, module_revision=first.module_revision,
        )
        self.assertFalse(curriculum_reference_options(self.cohort)['referenceRequired'])
        group, mode = resolve_curriculum_group(self.cohort, self.source.pk)
        self.assertEqual((group.pk, mode), (self.groups[0].pk, 'common'))

    def test_concurrent_final_seat_submissions_do_not_overbook(self):
        script = Path(__file__).with_name('allocation_concurrency_fixture.py')
        result = subprocess.run(
            [sys.executable, str(script)], cwd=script.parents[1],
            capture_output=True, text=True, timeout=35,
            env={**os.environ, 'DJANGO_SETTINGS_MODULE': 'programme_suitability.test_settings'},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {'assigned': 2, 'groups': 2})

    @override_settings(ROOT_URLCONF='enrollment_service.urls')
    def test_allocation_settings_api_requires_admin_and_validates_ids(self):
        def session(identifier, role):
            StaffUser.objects.create(id=identifier, username=f'Synthetic {role}',
                                     access='super-admin' if role == 'admin' else 'enrolment')
            account = LoginAccount.objects.create(
                id=identifier, subject_type='staff', subject_id=identifier, role=role,
                email=f'allocation-{identifier}@example.test', is_active=True,
            )
            client = Client(enforce_csrf_checks=True)
            client.cookies[COOKIE_NAME] = issue_session(account)[0]
            csrf = client.get('/learner_api/enrollment-csrf/').json()['csrfToken']
            return client, csrf
        staff, staff_csrf = session(99301, 'staff')
        admin, admin_csrf = session(99302, 'admin')
        path = f'/enrolment_api/programme-structure/catalog/programmes/{self.programme.pk}/groups/{self.groups[0].pk}/allocation/'
        data = {'maximum_capacity': 28, 'accept_new_learners': True}
        self.assertEqual(staff.patch(path, data, content_type='application/json',
                                     HTTP_X_CSRFTOKEN=staff_csrf).status_code, 403)
        response = admin.patch(path, data, content_type='application/json',
                               HTTP_X_CSRFTOKEN=admin_csrf)
        self.assertEqual(response.status_code, 200, response.content[:500])
        self.assertEqual(response.json()['maximumCapacity'], 28)
        allocation_path = f'/enrolment_api/programme-structure/catalog/learners/{self.source.pk}/allocation/'
        response = admin.post(allocation_path, {'cohort_id': 'bad-uuid', 'group_id': None, 'reason': 'Review'},
                              content_type='application/json', HTTP_X_CSRFTOKEN=admin_csrf)
        self.assertEqual(response.status_code, 400, response.content[:500])
        curriculum_path = (f'/enrolment_api/programme-structure/catalog/programmes/{self.programme.pk}'
                           f'/cohorts/{self.cohort.pk}/intake/')
        self.assertFalse(admin.get(curriculum_path).json()['referenceRequired'])
        response = admin.patch(curriculum_path, {'reference_group_id': str(self.groups[0].pk)},
                               content_type='application/json', HTTP_X_CSRFTOKEN=admin_csrf)
        self.assertEqual(response.status_code, 400, response.content[:500])

    @override_settings(ENROLMENT_PROGRAMME_SOURCE='catalogue', ROOT_URLCONF='enrollment_service.urls')
    def test_learner_finish_http_submits_and_allocates_once(self):
        account = LoginAccount.objects.create(
            id=99401, subject_type='learner', subject_id=self.source.pk, role='learner',
            email='finish-learner@example.test', is_active=True,
        )
        client = Client()
        client.cookies[COOKIE_NAME] = issue_session(account)[0]
        path = f'/learner_api/enrolment-users/{self.source.pk}/'
        with patch('programme_suitability.completion.submission_error', return_value=None):
            combined = client.patch(path, {'onboardingStatus': 'Submitted', 'phone': '07123456789'},
                                    content_type='application/json')
            self.assertEqual(combined.status_code, 400, combined.content[:500])
            self.assertFalse(CohortGroupAllocation.objects.exists())
            for _ in range(2):
                response = client.patch(path, {'onboardingStatus': 'Submitted',
                                               'assignHomeCohortModules': True},
                                        content_type='application/json')
                self.assertEqual(response.status_code, 200, response.content[:500])
                self.assertEqual(response.json()['programme']['allocationStatus'], 'assigned')
                self.assertEqual(response.json()['programme']['cohort'], self.cohort.name)
                self.assertEqual(response.json()['contact']['groupMembership'], 'G1')
        self.source.refresh_from_db()
        self.assertEqual((self.source.onboarding_status, self.source.group), ('Submitted', 'G1'))
        self.assertEqual(CohortGroupAllocation.objects.count(), 1)
        self.assertEqual(CohortGroupAllocationEvent.objects.count(), 1)
        StaffUser.objects.create(id=99402, username='Synthetic Admin', access='super-admin')
        staff_account = LoginAccount.objects.create(
            id=99402, subject_type='staff', subject_id=99402, role='admin',
            email='finish-admin@example.test', is_active=True,
        )
        staff = Client()
        staff.cookies[COOKIE_NAME] = issue_session(staff_account)[0]
        with patch('programme_suitability.completion.submission_error', return_value=None):
            response = staff.patch(path, {'onboardingStatus': 'Submitted'}, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content[:500])
        self.assertEqual(CohortGroupAllocation.objects.count(), 1)
