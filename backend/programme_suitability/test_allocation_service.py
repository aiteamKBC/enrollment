"""Isolated catalogue allocation regressions; no LMS or shared database access."""
from datetime import date, timedelta
from decimal import Decimal
import json
import os
import socket
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
from unittest.mock import Mock, patch

from django.test import Client, LiveServerTestCase, RequestFactory, TestCase, override_settings
from django.core.exceptions import ValidationError
from django.db import connections, transaction
from django.utils import timezone

from learner_api.models import EnrolmentUser, LearnerProfile, StaffUser
from learner_api.mappers import to_board
from enrolment_api.document_templates.service import final_learner_document_ready
from login.models import LoginAccount
from login.coach_directory import rows as directory_rows, save_configuration, validate_first_session_link
from login.sessions import COOKIE_NAME, issue_session
from .allocation_service import (
    AllocationError, allocation_payload, configure_group, group_availability, manual_change,
    membership_report, curriculum_reference_options, resolve_curriculum_group,
    profile_placement, submit_onboarding, acknowledge_cohort_review, verify_memberships, withdraw,
    _assign,
)
from .catalog_models import CatalogCohort, CatalogDelivery, CatalogGroup, CatalogModule, CatalogModuleRevision, CatalogProgramme
from .configuration import defaults
from .models import Assessment, CohortGroupAllocation, CohortGroupAllocationEvent, CohortGroupPool
from .wizard_finish import FinishModulesError
from learner_api.coach_assignment_state import effective as effective_coach, first_session_coach, set_assignment, sync_group_change
from programme_suitability.models import CoachDirectoryConfiguration, LearnerCoachAssignment
from . import staff_assignments


# The isolated test runner blocks outbound sockets. Retain the original socket
# method for a loopback-only HTTP request to Django's ephemeral live server.
_loopback_connect = socket.socket.connect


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
        self.source = self.make_learner(getattr(self, 'learner_id', 9901))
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

    def remove_capacity_baselines(self):
        self.cohort.groups.update(occupancy_verified_members=None, occupancy_verified_at=None,
                                  occupancy_verification_evidence='')
        self.pool.verified_members = None
        self.pool.verified_at = None
        self.pool.verification_evidence = ''
        self.pool.save(update_fields=['verified_members', 'verified_at', 'verification_evidence'])
        for group in self.groups:
            group.refresh_from_db()

    def approve_placement(self, learner=None, *, today=date(2027, 1, 15)):
        """Exercise the allocation operation at the later suitability approval stage."""
        learner = learner or self.source
        submitted = submit_onboarding(learner.pk, today=today)
        if isinstance(submitted, dict) or submitted.status != 'awaiting_group':
            return submitted
        with transaction.atomic(using='default'):
            row = Assessment.objects.using('default').select_for_update().get(learner_id=learner.pk)
            source = EnrolmentUser.all_learners.using('default').select_for_update().get(pk=learner.pk)
            return _assign(row, source, self.cohort if today == date(2027, 1, 15) else
                           CatalogCohort.objects.get(name=source.cohort),
                           actor='synthetic-assessor', reason='Suitable approval test')

    def test_consistent_group_without_manual_baseline_counts_and_allocates(self):
        self.remove_capacity_baselines()
        group = self.groups[0]
        configure_group(group.pk, maximum_capacity=1, accept_new_learners=False)
        group.refresh_from_db()
        before = group_availability(group)
        self.assertEqual((before['assigned'], before['available'], before['status']), (0, 1, 'Inactive'))
        enabled = configure_group(group.pk, maximum_capacity=1, accept_new_learners=True)
        group.refresh_from_db()
        self.assertEqual((enabled['assigned'], enabled['available']), (0, 1))
        self.assertEqual(self.approve_placement().status, 'assigned')
        self.assertEqual((group_availability(group)['assigned'], group_availability(group)['available']), (1, 0))
        self.assertIsNone(group.occupancy_verified_at)

    def test_unreconciled_historical_placement_blocks_implicit_capacity(self):
        self.remove_capacity_baselines()
        self.source.group = 'G1'
        self.source.save(update_fields=['group'])
        state = group_availability(self.groups[0])
        self.assertIsNone(state['available'])
        self.assertEqual(state['status'], 'Review existing group placements.')
        with self.assertRaisesMessage(AllocationError, 'Resolve this group'):
            configure_group(self.groups[0].pk, maximum_capacity=20, accept_new_learners=True)
        self.source.group = ''
        self.source.save(update_fields=['group'])
        LearnerProfile.objects.create(id=99501, full_name='Unlinked historical learner',
            email='historical@example.test', programme=self.programme.name,
            programme_id=str(self.programme.pk), cohort=self.cohort.name,
            cohort_id=str(self.cohort.pk), group_name='G1', group_id=str(self.groups[0].pk))
        self.assertEqual(group_availability(self.groups[0])['status'],
                         'Review learner profiles without a linked enrolment.')

    def test_saved_group_baseline_without_pool_is_not_counted_as_empty(self):
        self.pool.delete()
        state = group_availability(self.groups[0])
        self.assertIsNone(state['assigned'])
        self.assertEqual(state['status'], 'Review existing group placements.')

    def test_implicit_capacity_rejects_a_second_learner_when_full(self):
        self.remove_capacity_baselines()
        self.groups[0].maximum_capacity = 1
        self.groups[0].save(update_fields=['maximum_capacity'])
        self.assertEqual(self.approve_placement().group_id,
                         str(self.groups[0].pk))
        second = self.make_learner(99504)
        Assessment.objects.create(learner_id=second.pk, learner_kind='apprenticeship',
            configuration_version=1, configuration=defaults(), pathway='marketing',
            selected_programme='ME_L4', confirmed_at=timezone.now(),
            selection_confirmed_at=timezone.now(), review={'programmeAssignment': {
                'status': 'APPLIED', 'cohortId': str(self.cohort.pk), 'cohortName': self.cohort.name}})
        self.assertEqual(self.approve_placement(second).group_id,
                         str(self.groups[1].pk))
        with self.assertRaisesMessage(AllocationError, 'no available seat'):
            manual_change(second.pk, self.cohort.pk, self.groups[0].pk,
                          actor='admin', reason='Attempt to exceed group capacity')
        self.assertEqual((group_availability(self.groups[0])['assigned'],
                          group_availability(self.groups[0])['available']), (1, 0))

    def test_group_capacity_does_not_depend_on_coach_access(self):
        self.remove_capacity_baselines()
        admin_only = self.make_skills_coach(99502, access='super-admin')
        self.groups[0].local_skills_coach = admin_only
        self.groups[0].save(update_fields=['local_skills_coach'])
        self.assertEqual(group_availability(self.groups[0])['available'], 20)
        result = self.approve_placement()
        self.assertEqual(result.status, 'assigned')
        self.assertEqual(effective_coach(self.source)['source'], 'inherit')
        self.assertIsNone(effective_coach(self.source)['staffUuid'])

    def test_confirmed_ledger_remains_counted_after_baseline_is_removed(self):
        self.approve_placement()
        self.remove_capacity_baselines()
        self.assertEqual(group_availability(self.groups[0])['assigned'], 1)
        manual_change(self.source.pk, self.cohort.pk, self.groups[1].pk,
                      actor='admin', reason='Supported transfer')
        self.assertEqual((group_availability(self.groups[0])['assigned'],
                          group_availability(self.groups[1])['assigned']), (0, 1))
        withdraw(self.source.pk, actor='admin', reason='Supported withdrawal')
        self.assertEqual(group_availability(self.groups[1])['assigned'], 0)

    def test_submission_waits_for_approval_and_staff_completion_does_not_add_a_seat(self):
        self.assertFalse(final_learner_document_ready(self.source))
        first = submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        self.assertEqual((first.status, first.group_id, first.seat), ('awaiting_group', '', None))
        self.source.refresh_from_db()
        self.assertEqual((self.source.onboarding_status, self.source.group), ('Submitted', ''))
        self.assertEqual(group_availability(self.groups[0])['assigned'], 0)
        self.assertTrue(final_learner_document_ready(self.source))
        self.assertIsNone(self.source.learning_plan)
        self.row.refresh_from_db()
        self.assertEqual(self.row.review['trainingPlanApproval']['status'], 'awaiting_assessment')
        self.assertEqual(submit_onboarding(self.source.pk, today=date(2027, 1, 15)).pk, first.pk)
        EnrolmentUser.all_learners.using('default').filter(pk=self.source.pk).update(onboarding_status='Completed')
        self.source.refresh_from_db()
        self.assertTrue(final_learner_document_ready(self.source))
        self.assertEqual(submit_onboarding(self.source.pk, today=date(2027, 1, 15)).pk, first.pk)
        self.assertEqual(CohortGroupAllocation.objects.count(), 1)
        self.assertEqual(CohortGroupAllocationEvent.objects.count(), 1)

    def make_skills_coach(self, identifier, *, access='coach', status='Active'):
        return StaffUser.objects.using('default').create(
            id=identifier, username=f'Coach {identifier}', email=f'coach{identifier}@example.test',
            position='Coach', access=access, status=status,
        )

    def _submit_with_coaches(self, *coaches):
        with patch('learner_api.skills_coach_eligibility.active_staff_ids',
                   return_value={coach.pk for coach in coaches}):
            return submit_onboarding(self.source.pk, today=date(2027, 1, 15))

    def _confirmed_baselines(self, *counts):
        for group, count in zip(self.groups, counts):
            group.occupancy_verified_members = [group.allocation_priority * 100000 + n
                                                 for n in range(count)]
            group.save(update_fields=['occupancy_verified_members'])

    def test_one_distinct_coach_is_assigned_even_when_group_loads_differ(self):
        gamal = self.make_skills_coach(99601)
        for group in self.groups:
            group.local_skills_coach = gamal
            group.save(update_fields=['local_skills_coach'])
        self._confirmed_baselines(8, 4, 6)
        allocation = self._submit_with_coaches(gamal)
        state = LearnerCoachAssignment.objects.get(learner_id=self.source.pk)
        self.assertEqual((allocation.status, allocation.seat, state.mode, state.staff_id, state.group_id),
                         ('awaiting_group', None, 'provisional', gamal.uuid, None))
        self.assertEqual(group_availability(self.groups[0])['assigned'], 8)
        self.assertEqual(LearnerCoachAssignment.objects.count(), 1)
        self._submit_with_coaches(gamal)
        state.refresh_from_db()
        self.assertEqual((state.revision, len(state.history)), (1, 1))

    def test_multiple_coaches_choose_fewest_confirmed_members(self):
        gamal, ahmed = self.make_skills_coach(99601), self.make_skills_coach(99602)
        for group, staff in zip(self.groups, (gamal, ahmed, gamal)):
            group.local_skills_coach = staff
            group.save(update_fields=['local_skills_coach'])
        self._confirmed_baselines(8, 4, 6)
        self._submit_with_coaches(gamal, ahmed)
        state = LearnerCoachAssignment.objects.get(learner_id=self.source.pk)
        self.assertEqual((state.staff_id, state.group_id), (ahmed.uuid, self.groups[1].pk))
        self.assertEqual(effective_coach(self.source)['selectionGroupName'], 'G2')
        self.assertEqual(group_availability(self.groups[1])['assigned'], 4)

    def test_guest_capacity_load_does_not_replace_confirmed_member_count(self):
        gamal, ahmed = self.make_skills_coach(99601), self.make_skills_coach(99602)
        for group, staff in zip(self.groups[:2], (gamal, ahmed)):
            group.local_skills_coach = staff
            group.save(update_fields=['local_skills_coach'])
        self._confirmed_baselines(0, 1, 0)
        from programme_suitability.approved_plan import capacity_load
        with patch('programme_suitability.approved_plan.capacity_load',
                   side_effect=lambda group, members, using='default':
                       5 if group.pk == self.groups[0].pk else capacity_load(group, members, using)):
            self._submit_with_coaches(gamal, ahmed)
        self.assertEqual(LearnerCoachAssignment.objects.get(learner_id=self.source.pk).group_id,
                         self.groups[0].pk)

    def test_equal_load_uses_pending_then_stable_group_id(self):
        gamal, ahmed = self.make_skills_coach(99601), self.make_skills_coach(99602)
        for group, staff in zip(self.groups[:2], (gamal, ahmed)):
            group.local_skills_coach = staff
            group.save(update_fields=['local_skills_coach'])
        self._confirmed_baselines(5, 5, 0)
        LearnerCoachAssignment.objects.create(learner_id=99801, mode='provisional',
                                               group=self.groups[0], staff=gamal)
        self._submit_with_coaches(gamal, ahmed)
        self.assertEqual(LearnerCoachAssignment.objects.get(learner_id=self.source.pk).group_id,
                         self.groups[1].pk)

    def test_no_eligible_coach_leaves_submission_and_admin_issue(self):
        inactive = self.make_skills_coach(99601, status='Inactive')
        self.groups[0].local_skills_coach = inactive
        self.groups[0].save(update_fields=['local_skills_coach'])
        allocation = self._submit_with_coaches(inactive)
        self.source.refresh_from_db()
        self.assertEqual((allocation.status, self.source.onboarding_status), ('awaiting_group', 'Submitted'))
        self.assertFalse(LearnerCoachAssignment.objects.filter(learner_id=self.source.pk).exists())
        self.assertIn('No eligible Skills Coach', effective_coach(self.source)['assignmentIssue'])

    def test_cohort_without_group_coaches_stays_unassigned(self):
        allocation = submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        self.source.refresh_from_db()
        self.assertEqual((allocation.status, self.source.onboarding_status), ('awaiting_group', 'Submitted'))
        self.assertFalse(LearnerCoachAssignment.objects.filter(learner_id=self.source.pk).exists())
        self.assertIn('No eligible Skills Coach', effective_coach(self.source)['assignmentIssue'])

    def test_unverified_group_is_excluded_from_multi_coach_selection(self):
        gamal, ahmed = self.make_skills_coach(99601), self.make_skills_coach(99602)
        for group, staff in zip(self.groups[:2], (gamal, ahmed)):
            group.local_skills_coach = staff
            group.save(update_fields=['local_skills_coach'])
        self.groups[0].occupancy_verified_members = None
        self.groups[0].save(update_fields=['occupancy_verified_members'])
        self._submit_with_coaches(gamal, ahmed)
        self.assertEqual(LearnerCoachAssignment.objects.get(learner_id=self.source.pk).group_id,
                         self.groups[1].pk)

    def test_equal_load_and_pending_count_uses_stable_group_identifier(self):
        gamal, ahmed = self.make_skills_coach(99601), self.make_skills_coach(99602)
        for group, staff in zip(self.groups[:2], (gamal, ahmed)):
            group.local_skills_coach = staff
            group.save(update_fields=['local_skills_coach'])
        self._submit_with_coaches(gamal, ahmed)
        self.assertEqual(LearnerCoachAssignment.objects.get(learner_id=self.source.pk).group_id,
                         min((self.groups[0].pk, self.groups[1].pk), key=str))

    def test_existing_booking_is_not_reassigned_without_provenance(self):
        gamal = self.make_skills_coach(99601)
        self.groups[0].local_skills_coach = gamal
        self.groups[0].save(update_fields=['local_skills_coach'])
        with connections['default'].cursor() as cursor:
            cursor.execute('INSERT INTO Coach.coach_calendar_event (learner_id, learner_email, owner_email, status) VALUES (%s, %s, %s, %s)',
                           [self.source.pk, 'learner@example.test', 'original-organiser@example.test', 'scheduled'])
        self._submit_with_coaches(gamal)
        self.assertFalse(LearnerCoachAssignment.objects.filter(learner_id=self.source.pk).exists())
        with connections['default'].cursor() as cursor:
            cursor.execute('SELECT owner_email FROM Coach.coach_calendar_event WHERE learner_id=%s', [self.source.pk])
            self.assertEqual(cursor.fetchone()[0], 'original-organiser@example.test')

    def test_multiple_coaches_exclude_closed_and_full_groups(self):
        gamal, ahmed = self.make_skills_coach(99601), self.make_skills_coach(99602)
        for group, staff in zip(self.groups[:2], (gamal, ahmed)):
            group.local_skills_coach = staff
            group.save(update_fields=['local_skills_coach'])
        self.groups[0].accept_new_learners = False
        self.groups[0].save(update_fields=['accept_new_learners'])
        self.groups[1].maximum_capacity = 1
        self.groups[1].save(update_fields=['maximum_capacity'])
        self._confirmed_baselines(0, 1, 0)
        self._submit_with_coaches(gamal, ahmed)
        self.assertFalse(LearnerCoachAssignment.objects.filter(learner_id=self.source.pk).exists())
        self.assertIn('verified available capacity', effective_coach(self.source)['assignmentIssue'])

    def test_explicit_override_survives_finish(self):
        gamal, ahmed = self.make_skills_coach(99601), self.make_skills_coach(99602)
        self.groups[0].local_skills_coach = gamal
        self.groups[0].save(update_fields=['local_skills_coach'])
        with patch('learner_api.skills_coach_eligibility.active_staff_ids', return_value={gamal.pk, ahmed.pk}):
            set_assignment(self.source.pk, mode='individual', staff_uuid=str(ahmed.uuid), using='default')
            submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        state = LearnerCoachAssignment.objects.get(learner_id=self.source.pk)
        self.assertEqual((state.mode, state.staff_id, len(state.history)), ('individual', ahmed.uuid, 1))

    def test_final_allocation_prefers_provisional_coach_and_flags_mismatch(self):
        gamal, ahmed = self.make_skills_coach(99601), self.make_skills_coach(99602)
        for group, staff in zip(self.groups[:2], (gamal, ahmed)):
            group.local_skills_coach = staff
            group.save(update_fields=['local_skills_coach'])
        self.groups[0].accept_new_learners = False
        self.groups[0].save(update_fields=['accept_new_learners'])
        with patch('learner_api.skills_coach_eligibility.active_staff_ids', return_value={gamal.pk, ahmed.pk}):
            submit_onboarding(self.source.pk, today=date(2027, 1, 15))
            self.assertEqual(LearnerCoachAssignment.objects.get(learner_id=self.source.pk).staff_id,
                             ahmed.uuid)
            self.groups[0].accept_new_learners = True
            self.groups[0].save(update_fields=['accept_new_learners'])
            with transaction.atomic(using='default'):
                row = Assessment.objects.select_for_update().get(pk=self.row.pk)
                source = EnrolmentUser.all_learners.select_for_update().get(pk=self.source.pk)
                allocation = _assign(row, source, self.cohort, actor='test-approval')
            self.assertEqual(allocation.group_id, str(self.groups[1].pk))
            # Once every consistent group is full, placement may use another
            # group, but the original coach remains assigned for review.
            with transaction.atomic(using='default'):
                row = Assessment.objects.select_for_update().get(pk=self.row.pk)
                source = EnrolmentUser.all_learners.select_for_update().get(pk=self.source.pk)
                allocation = _assign(row, source, self.cohort, actor='test-transfer',
                                     requested_group=self.groups[0], auto=False)
            self.source.refresh_from_db()
            state = effective_coach(self.source)
            self.assertEqual((allocation.group_id, state['staffUuid'], state['groupCoachMismatch']),
                             (str(self.groups[0].pk), str(ahmed.uuid), True))

    def test_group_assignment_uses_coach_access_uuid_and_history(self):
        coach = self.make_skills_coach(99501)
        admin_only = self.make_skills_coach(99502, access='super-admin')
        with patch('learner_api.skills_coach_eligibility.active_staff_ids', return_value={coach.pk, admin_only.pk}), \
             patch('programme_suitability.staff_assignments.active_staff_ids', return_value={coach.pk, admin_only.pk}):
            with self.assertRaisesMessage(ValidationError, 'Coach access'):
                staff_assignments.assign(CatalogGroup.objects.filter(pk=self.groups[0].pk),
                                         str(admin_only.uuid), 0, 'synthetic-admin')
            for group in self.groups[:2]:
                result = staff_assignments.assign(CatalogGroup.objects.filter(pk=group.pk),
                                                  str(coach.uuid), 0, 'synthetic-admin')
                self.assertEqual(result['selected']['id'], str(coach.uuid))
            result = staff_assignments.assign(CatalogGroup.objects.filter(pk=self.groups[0].pk),
                                              None, 1, 'synthetic-admin')
            coach.status = 'Inactive'
            coach.save(update_fields=['status'])
            with self.assertRaisesMessage(ValidationError, 'Coach access'):
                staff_assignments.assign(CatalogGroup.objects.filter(pk=self.groups[2].pk),
                                         str(coach.uuid), 0, 'synthetic-admin')
        self.assertIsNone(result['selected'])
        self.groups[0].refresh_from_db()
        self.groups[1].refresh_from_db()
        self.assertEqual(len(self.groups[0].staff_assignment_history), 2)
        self.assertEqual(self.groups[1].local_skills_coach_id, coach.uuid)
        self.assertFalse(staff_assignments.describe(self.groups[1])['selected']['eligible'])

    def test_inheritance_override_unassigned_and_booking_readiness(self):
        first = self.make_skills_coach(99511)
        second = self.make_skills_coach(99512)
        self.groups[0].local_skills_coach = first
        self.groups[0].save(update_fields=['local_skills_coach'])
        with patch('learner_api.skills_coach_eligibility.active_staff_ids', return_value={first.pk, second.pk}), \
             patch('learner_api.coach_assignment_state._has_booking', return_value=False):
            self.approve_placement()
            self.source.refresh_from_db()
            self.assertEqual(self.source.onboarding_status, 'Submitted')
            state = LearnerCoachAssignment.objects.get(learner_id=self.source.pk)
            self.assertEqual((state.mode, state.staff_id), ('provisional', first.uuid))
            set_assignment(self.source.pk, mode='inherit', actor='synthetic-admin', using='default')
            state.refresh_from_db()
            self.assertEqual((state.mode, state.staff_id), ('inherit', first.uuid))
            self.assertEqual(self.source.coach_email, first.email)
            self.assertEqual(effective_coach(self.source)['booking']['status'], 'incomplete')
            CoachDirectoryConfiguration.objects.create(directory_id=99511, staff=first,
                                                       internal_first_session_enabled=True)
            booking = effective_coach(self.source)['booking']
            self.assertEqual((booking['status'], booking['mailbox'], booking['connectivity']),
                             ('ready', first.email, 'not_verified'))
            self.groups[0].local_skills_coach = second
            self.groups[0].save(update_fields=['local_skills_coach'])
            sync_group_change(self.groups[0], actor='synthetic-admin')
            state.refresh_from_db()
            self.assertEqual(state.staff_id, second.uuid)
            set_assignment(self.source.pk, mode='individual', staff_uuid=first.uuid,
                           actor='synthetic-admin', using='default')
            sync_group_change(self.groups[0], actor='synthetic-admin')
            self.assertEqual(effective_coach(self.source)['staffUuid'], str(first.uuid))
            with patch('learner_api.coach_assignment_state._has_booking', return_value=False):
                set_assignment(self.source.pk, mode='inherit', actor='synthetic-admin', using='default')
            self.assertEqual(effective_coach(self.source)['staffUuid'], str(second.uuid))
            set_assignment(self.source.pk, mode='unassigned', actor='synthetic-admin', using='default')
            sync_group_change(self.groups[0], actor='synthetic-admin')
            self.assertEqual(effective_coach(self.source)['source'], 'unassigned')
            self.assertEqual(effective_coach(self.source)['coachEmail'], '')
            self.source.refresh_from_db()
            self.assertEqual(self.source.onboarding_status, 'Submitted')

    def test_historical_coach_is_not_adopted_and_booked_inheritor_needs_review(self):
        first = self.make_skills_coach(99521)
        second = self.make_skills_coach(99522)
        self.groups[0].local_skills_coach = first
        self.groups[0].save(update_fields=['local_skills_coach'])
        self.source.coach_name, self.source.coach_email = 'Historical Coach', 'old@example.test'
        self.source.save(update_fields=['coach_name', 'coach_email'])
        with patch('learner_api.skills_coach_eligibility.active_staff_ids', return_value={first.pk, second.pk}):
            self.approve_placement()
            self.assertFalse(LearnerCoachAssignment.objects.filter(learner_id=self.source.pk).exists())
            self.source.refresh_from_db()
            self.assertEqual(self.source.coach_email, 'old@example.test')
            self.assertEqual(effective_coach(self.source)['source'], 'legacy')
            with patch('learner_api.coach_assignment_state._has_booking', return_value=False):
                set_assignment(self.source.pk, mode='inherit', actor='synthetic-admin', using='default')
            self.groups[0].local_skills_coach = second
            self.groups[0].save(update_fields=['local_skills_coach'])
            with patch('learner_api.coach_assignment_state._has_booking', return_value=True):
                sync_group_change(self.groups[0], actor='synthetic-admin')
            state = LearnerCoachAssignment.objects.get(learner_id=self.source.pk)
            self.assertEqual(state.staff_id, first.uuid)
            self.assertTrue(state.booking_review_required)
            self.assertEqual(effective_coach(self.source)['groupDefault']['staffUuid'], str(second.uuid))
            self.groups[0].local_skills_coach = first
            self.groups[0].save(update_fields=['local_skills_coach'])
            sync_group_change(self.groups[0], actor='synthetic-admin')
            state.refresh_from_db()
            self.assertFalse(state.booking_review_required)

    def test_directory_configuration_uses_staff_identity_without_external_url(self):
        coach = self.make_skills_coach(99531)
        with patch('learner_api.skills_coach_eligibility.active_staff_ids', return_value={coach.pk}):
            save_configuration(37, {'staffUuid': str(coach.uuid),
                                    'internalFirstSessionEnabled': True}, using='default')
            row = directory_rows(SimpleNamespace(fetchall=lambda: [
                (37, 'Old public name', 'old-public-name', {'support_session': 'https://example.test/support'}, 2),
            ]), using='default')[0]
            self.assertEqual((row['staffUuid'], row['name'], row['staffEmail']),
                             (str(coach.uuid), coach.username, coach.email))
            self.assertEqual((row['bookingReadiness'], row['connectivity']), ('ready', 'not_verified'))
            self.assertEqual(row['links']['support_session'], 'https://example.test/support')
            self.assertEqual(row['links']['first_session'], '')
            with self.assertRaisesMessage(ValueError, 'already has a directory page'):
                save_configuration(38, {'staffUuid': str(coach.uuid),
                                        'internalFirstSessionEnabled': False}, using='default')
            save_configuration(37, {'staffUuid': str(coach.uuid),
                                    'internalFirstSessionEnabled': False}, using='default')
            self.assertEqual(directory_rows(SimpleNamespace(fetchall=lambda: [
                (37, 'Old public name', 'old-public-name', {}, 3),
            ]), using='default')[0]['bookingReadiness'], 'disabled')

    def test_new_public_first_session_link_requires_eligible_linked_coach(self):
        link = {'first_session': 'https://bookings.example.test/med/first-session'}
        with self.assertRaisesMessage(ValueError, 'Link an eligible Skills Coach'):
            validate_first_session_link(37, link, using='default')
        admin_only = self.make_skills_coach(99532, access='super-admin')
        CoachDirectoryConfiguration.objects.create(directory_id=37, staff=admin_only)
        with self.assertRaisesMessage(ValueError, 'Coach access required'):
            validate_first_session_link(37, link, using='default')
        CoachDirectoryConfiguration.objects.filter(directory_id=37).delete()
        coach = self.make_skills_coach(99533)
        CoachDirectoryConfiguration.objects.create(directory_id=37, staff=coach)
        with patch('learner_api.skills_coach_eligibility.active_staff_ids', return_value={coach.pk}):
            validate_first_session_link(37, link, using='default')
            with self.assertRaisesMessage(ValueError, 'same Microsoft Bookings business'):
                validate_first_session_link(37, {
                    'first_session': 'https://outlook.office.com/book/Other@example.test/s/first',
                    'support_session': 'https://outlook.office.com/book/StudentSupport@example.test/s/support',
                }, using='default')
            validate_first_session_link(37, {
                'first_session': 'https://outlook.office.com/book/StudentSupport@example.test/s/first',
                'support_session': 'https://outlook.office.com/book/StudentSupport@example.test/s/support',
            }, using='default')
        # Existing public links remain intact when another directory field is edited.
        validate_first_session_link(38, link, previous=link['first_session'], using='default')
        validate_first_session_link(38, {'first_session': ''}, using='default')

    def test_directory_can_identify_ineligible_staff_without_enabling_booking(self):
        admin_only = self.make_skills_coach(99534, access='super-admin')
        save_configuration(39, {'staffUuid': str(admin_only.uuid),
                                'internalFirstSessionEnabled': False}, using='default')
        row = directory_rows(SimpleNamespace(fetchall=lambda: [
            (39, 'Gamal', 'gamal', {}, 1),
        ]), using='default')[0]
        self.assertEqual(row['staffUuid'], str(admin_only.uuid))
        self.assertEqual(row['bookingReadiness'], 'disabled')
        self.assertIn('Coach access required', row['bookingIssue'])
        with self.assertRaisesMessage(ValueError, 'Coach access required'):
            save_configuration(39, {'staffUuid': str(admin_only.uuid),
                                    'internalFirstSessionEnabled': True}, using='default')
        self.assertFalse(CoachDirectoryConfiguration.objects.get(directory_id=39).internal_first_session_enabled)

    def test_individual_coach_can_be_ready_before_any_group_seat_is_assigned(self):
        coach = self.make_skills_coach(99535)
        with patch('learner_api.skills_coach_eligibility.active_staff_ids', return_value={coach.pk}), \
             patch('learner_api.coach_assignment_state._has_booking', return_value=False):
            self.assertIsNone(first_session_coach(self.source)[0])
            set_assignment(self.source.pk, mode='individual', staff_uuid=coach.uuid,
                           actor='synthetic-admin', using='default')
            self.assertIsNone(first_session_coach(self.source)[0])
            CoachDirectoryConfiguration.objects.create(directory_id=99535, staff=coach,
                                                       internal_first_session_enabled=True)
            self.assertEqual(first_session_coach(self.source)[0].uuid, coach.uuid)
            self.assertFalse(CohortGroupAllocation.objects.filter(learner_id=self.source.pk).exists())

    def test_no_group_default_remains_unassigned_and_ambiguous_history_is_not_guessed(self):
        self.approve_placement()
        self.source.refresh_from_db()
        self.assertEqual(self.source.onboarding_status, 'Submitted')
        self.assertEqual(effective_coach(self.source)['coachName'], '')
        self.assertEqual(LearnerCoachAssignment.objects.get(learner_id=self.source.pk).mode, 'inherit')
        first = self.make_skills_coach(99541)
        second = self.make_skills_coach(99542)
        second.email = first.email
        second.save(update_fields=['email'])
        other = self.make_learner(99543)
        other.coach_name, other.coach_email = first.username, first.email
        other.save(update_fields=['coach_name', 'coach_email'])
        current = effective_coach(other)
        self.assertEqual((current['source'], current['mappingStatus'], current['staffUuid']),
                         ('legacy', 'ambiguous', None))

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
        self.assertEqual((assigned.status, self.source.onboarding_status), ('awaiting_group', 'Submitted'))
        self.assertIsNone(self.source.learning_plan)
        self.row.refresh_from_db()
        accepted = self.row.review['yourModulesProposal']
        self.assertEqual(accepted['saved'], proposal['saved'])
        self.assertEqual(accepted['status'], 'provisional')
        submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        self.row.refresh_from_db()
        self.assertEqual(self.row.review['yourModulesProposal'], accepted)

    def test_normal_finish_requires_no_proposal_and_defers_assignment(self):
        with patch('programme_suitability.your_modules.learner_data', return_value={'status': 'ready'}), \
             patch('programme_suitability.your_modules_proposal.context', return_value={'excludedModuleIds': []}):
            assigned = submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        self.source.refresh_from_db()
        self.row.refresh_from_db()
        self.assertEqual(assigned.status, 'awaiting_group')
        self.assertEqual(self.source.onboarding_status, 'Submitted')
        self.assertIsNone(self.source.learning_plan)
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

        allocation = self.approve_placement()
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
        self.assertEqual((placed.status, placed.group_id), ('awaiting_group', ''))
        self.source.refresh_from_db()
        self.assertEqual((self.source.onboarding_status, self.source.group), ('Submitted', ''))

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
        allocation = self.approve_placement()
        self.assertEqual((allocation.group_id, allocation.seat), (str(self.groups[2].pk), 1))
        self.assertEqual(group_availability(self.groups[2])['available'], 34)

    def test_numbered_group_order_ignores_legacy_priority_setting(self):
        self.groups[0].allocation_priority = 999
        self.groups[0].save(update_fields=['allocation_priority'])
        self.groups[1].allocation_priority = 1
        self.groups[1].save(update_fields=['allocation_priority'])
        allocation = self.approve_placement()
        self.assertEqual(allocation.group_id, str(self.groups[0].pk))

    def test_closed_groups_wait_and_manual_placement_requires_suitability_approval(self):
        CatalogGroup.objects.filter(pk__in=[group.pk for group in self.groups]).update(
            accept_new_learners=False, allocation_enabled=False,
        )
        allocation = submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        self.assertEqual(allocation.status, 'awaiting_group')
        with self.assertRaisesMessage(AllocationError, 'Approve a suitable RPL report'):
            manual_change(self.source.pk, self.cohort.pk, self.groups[0].pk,
                          actor='admin', reason='Manual place in closed group')
        self.assertEqual(group_availability(self.groups[0])['assigned'], 0)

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
        with self.assertRaisesMessage(AllocationError, 'Approve a suitable RPL report'):
            manual_change(self.source.pk, self.cohort.pk, self.groups[0].pk,
                          actor='admin', reason='Capacity approved')
        with transaction.atomic(using='default'):
            assigned = _assign(self.row, self.source, self.cohort, actor='synthetic-assessor',
                               reason='Capacity approved after suitable decision')
        self.assertEqual((assigned.status, assigned.seat), ('assigned', 2))

    def test_started_cohort_stays_selected_until_intake_window_closes(self):
        next_cohort = self.make_cohort('June 2027', '2027-06-01')
        self.make_group(next_cohort, 'G1', 1)
        self.verify_empty(next_cohort)
        allocation = submit_onboarding(self.source.pk, today=date(2027, 2, 1))
        self.source.refresh_from_db()
        self.assertEqual((self.source.cohort, self.source.group), (self.cohort.name, ''))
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
        self.assertEqual(allocation.status, 'awaiting_group')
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
        placed = self.approve_placement()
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
        self.approve_placement()
        moved = manual_change(self.source.pk, self.cohort.pk, self.groups[1].pk,
                              actor='admin', reason='Schedule agreed')
        self.assertEqual((moved.group_id, moved.seat), (str(self.groups[1].pk), 1))
        self.source.refresh_from_db()
        self.assertEqual(self.source.group, 'G2')
        self.assertIsNone(self.source.learning_plan)
        self.assertEqual(group_availability(self.groups[0])['assigned'], 0)
        self.assertEqual(group_availability(self.groups[1])['assigned'], 1)
        self.assertIsNone(allocation_payload(self.source.pk)['curriculumChangeReview'])
        withdrawn = withdraw(self.source.pk, actor='admin', reason='Learner withdrawn')
        self.assertEqual((withdrawn.status, withdrawn.seat), ('withdrawn', None))
        self.assertEqual(group_availability(self.groups[1])['assigned'], 0)
        self.assertEqual(len(allocation_payload(self.source.pk)['history']), 4)

    def test_withdrawal_with_ambiguous_profile_rolls_back_all_placement_changes(self):
        assigned = self.approve_placement()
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
        self.approve_placement()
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

    @override_settings(ENROLMENT_PROGRAMME_SOURCE='catalogue', ROOT_URLCONF='enrollment_service.urls',
                       PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True)
    def test_learner_finish_http_submits_without_allocating_a_seat(self):
        account = LoginAccount.objects.create(
            id=99401, subject_type='learner', subject_id=self.source.pk, role='learner',
            email='finish-learner@example.test', is_active=True,
        )
        client = Client()
        client.cookies[COOKIE_NAME] = issue_session(account)[0]
        path = f'/learner_api/enrolment-users/{self.source.pk}/'
        expired = SimpleNamespace(status='expired', expires_at=timezone.now() - timedelta(hours=1))
        with patch('programme_suitability.completion.submission_error', return_value=None), \
             patch('personal_calendar.reservations.current', return_value=expired):
            from personal_calendar.reservations import progression_error
            request = RequestFactory().patch(path)
            request.login_account = account
            blocked = progression_error(request, 'enrolment_user_finish')
            self.assertEqual(blocked.status_code, 409)
            self.assertEqual(json.loads(blocked.content)['code'], 'meeting_rebooking_required')
            for protected_view in ('complete_wizard_step', 'issue_training_plan',
                                   'sign_training_plan', 'sign_revision', 'finalize_revision'):
                self.assertEqual(progression_error(request, protected_view).status_code, 409)
            self.assertIsNone(progression_error(request, 'enrolment_user_detail'))
            combined = client.patch(path, {'onboardingStatus': 'Submitted', 'phone': '07123456789'},
                                    content_type='application/json')
            self.assertEqual(combined.status_code, 409, combined.content[:500])
            self.assertFalse(CohortGroupAllocation.objects.exists())
            for _ in range(2):
                # Programme meeting reservation expiry belongs to downstream
                # documents, never the onboarding Submit action. The second
                # request also verifies a retry does not allocate twice.
                response = client.patch(path, {'onboardingStatus': 'Submitted',
                                               'assignHomeCohortModules': True},
                                        content_type='application/json')
                self.assertEqual(response.status_code, 200, response.content[:500])
                self.assertEqual(response.json()['programme']['allocationStatus'], 'awaiting_group')
                self.assertEqual(response.json()['programme']['cohort'], self.cohort.name)
                self.assertEqual(response.json()['contact']['groupMembership'], 'Awaiting Group Assignment')
        self.source.refresh_from_db()
        self.assertEqual((self.source.onboarding_status, self.source.group), ('Submitted', ''))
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


@override_settings(ENROLMENT_PROGRAMME_SOURCE='catalogue', ROOT_URLCONF='enrollment_service.urls',
                   PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True)
class SubmissionReservationLiveHttpTests(LiveServerTestCase):
    """Socket-level submission regression on isolated in-memory SQLite."""

    databases = {'default', 'enrolment'}

    def _fixture_teardown(self):
        # SuitabilityRunner builds only the feature tables in a private memory
        # database; post-migrate auth signals expect unrelated auth tables.
        from django.core.management import call_command
        for alias in self._databases_names(include_mirrors=False):
            call_command('flush', verbosity=0, interactive=False, database=alias,
                         inhibit_post_migrate=True)

    make_cohort = CatalogueAllocationTests.make_cohort
    make_group = CatalogueAllocationTests.make_group
    make_learner = CatalogueAllocationTests.make_learner
    verify_empty = CatalogueAllocationTests.verify_empty
    def setUp(self):
        # The unmanaged learner table survives SQLite flush between live HTTP
        # cases, so each case uses a different synthetic learner identifier.
        self.learner_id = 9902 if self._testMethodName.startswith('test_cv_') else 9901
        CatalogueAllocationTests.setUp(self)

    def request_live(self, token, method, path, payload=None):
        from urllib.parse import urlparse
        target = urlparse(self.live_server_url)

        class LoopbackConnection(HTTPConnection):
            def connect(self):
                if self.host not in ('localhost', '127.0.0.1', '::1'):
                    raise AssertionError('Only the isolated local test server is allowed.')
                self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                _loopback_connect(self.sock, ('127.0.0.1', self.port))

        connection = LoopbackConnection('127.0.0.1', target.port, timeout=10)
        connection.request(method, path, body=json.dumps(payload) if payload is not None else None, headers={
            'Content-Type': 'application/json', 'Cookie': f'{COOKIE_NAME}={token}',
            'X-Requested-With': 'XMLHttpRequest',
        })
        response = connection.getresponse()
        result = response.status, json.loads(response.read())
        connection.close()
        return result

    def test_expired_schedule_does_not_block_real_http_submission(self):
        account = LoginAccount.objects.create(
            id=99401, subject_type='learner', subject_id=self.source.pk, role='learner',
            email='finish-learner@example.test', is_active=True,
        )
        token = issue_session(account)[0]
        expired = SimpleNamespace(status='expired', expires_at=timezone.now() - timedelta(hours=1))
        submit_path = f'/learner_api/enrolment-users/{self.source.pk}/'
        booking_path = f'/learner_api/calendar/apprenticeship/{self.source.pk}/first-session/'
        from learner_api import calendar
        events = Mock()
        events.filter.return_value.exclude.return_value.order_by.return_value.first.return_value = None
        booking_mocks = (
            patch.object(calendar.CoachCalendarEvent, 'objects', events),
            patch.object(calendar, '_first_session_owner',
                         return_value=('coach@example.test', 'Eligible Coach', 9, '')),
            patch.object(calendar, 'external_first_session', return_value=(None, '')),
            patch.object(calendar, '_case_owner_contact', return_value=('', '')),
        )
        with patch('personal_calendar.reservations.current', return_value=expired):
            self.row.selection_confirmed_at = None
            self.row.save(update_fields=['selection_confirmed_at'])
            with patch('enrolment_api.wizard_layout.current_layout',
                       return_value={'programmeSuitability': {'enabled': True}}):
                status, body = self.request_live(token, 'PATCH', submit_path,
                    {'onboardingStatus': 'Submitted', 'assignHomeCohortModules': True})
            self.assertEqual(status, 409, body)
            self.assertIn('Programme Suitability Assessment', body['error'])
            self.row.selection_confirmed_at = timezone.now()
            self.row.save(update_fields=['selection_confirmed_at'])
            from contextlib import ExitStack
            with ExitStack() as stack:
                for context in booking_mocks:
                    stack.enter_context(context)
                status, before = self.request_live(token, 'GET', booking_path)
                self.assertEqual(status, 200, before)
                self.assertFalse(before['canBook'])
            status, body = self.request_live(token, 'PATCH', submit_path,
                {'onboardingStatus': 'Submitted', 'assignHomeCohortModules': True})
            self.assertEqual(status, 200, body)
            self.assertEqual(body['programme']['onboardingStatus'], 'Submitted')
            self.assertEqual(body['programme']['allocationStatus'], 'awaiting_group')
            with ExitStack() as stack:
                for context in booking_mocks:
                    stack.enter_context(context)
                status, after = self.request_live(token, 'GET', booking_path)
                self.assertEqual(status, 200, after)
                self.assertEqual(after['access'], 'book')
                self.assertTrue(after['canBook'])
            status, body = self.request_live(token, 'PATCH', submit_path,
                {'onboardingStatus': 'Submitted', 'assignHomeCohortModules': True})
            self.assertEqual(status, 200, body)
        self.source.refresh_from_db()
        self.assertEqual((self.source.onboarding_status, self.source.group), ('Submitted', ''))
        self.assertEqual(CohortGroupAllocation.objects.count(), 1)
        self.assertEqual(CohortGroupAllocationEvent.objects.count(), 1)

    def test_cv_programme_answers_are_checked_before_submit_and_retry_is_idempotent(self):
        from enrolment_api.models import ExtendedIlr
        account = LoginAccount.objects.create(
            id=99402, subject_type='learner', subject_id=self.source.pk, role='learner',
            email='cv-learner@example.test', is_active=True,
        )
        token = issue_session(account)[0]
        row = ExtendedIlr.objects.create(
            learner_kind='apprenticeship', learner_id=self.source.pk,
            learner_name='Synthetic Learner', answers={}, wizard_draft={},
        )
        self.row.selection_confirmed_at = timezone.now()
        self.row.save(update_fields=['selection_confirmed_at'])
        path = f'/learner_api/enrolment-users/{self.source.pk}/'
        payload = {'onboardingStatus': 'Submitted', 'assignHomeCohortModules': True}
        status, body = self.request_live(token, 'PATCH', path, payload)
        self.assertEqual(status, 400, body)
        self.assertIn('cvJob.programmeUnderstanding', body['error'])
        self.source.refresh_from_db()
        self.assertNotEqual(self.source.onboarding_status, 'Submitted')
        row.wizard_draft = {'custom': {
            'cf_understanding_of_the_programme': 'Synthetic programme understanding',
            'cf_career_progression': 'Synthetic career progression',
            'cf_job_role_and_the_programme': 'Synthetic role relationship',
        }}
        row.save(update_fields=['wizard_draft'])
        status, body = self.request_live(token, 'PATCH', path, payload)
        self.assertEqual(status, 200, body)
        row.wizard_draft = {'cvJob': {'programmeUnderstanding': ''}}
        row.save(update_fields=['wizard_draft'])
        status, body = self.request_live(token, 'PATCH', path, payload)
        self.assertEqual(status, 200, body)
