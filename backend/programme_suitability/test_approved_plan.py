"""Real catalogue/plan writes in isolated fixtures; no shared learner mutation."""
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.db import transaction
from django.test import TestCase, RequestFactory, override_settings
from django.utils import timezone

from learner_api.models import LearnerProfile, EnrolmentUser
from learner_api.catalogue_training_plan import read
from learner_api.learning_plan import effective_training_plan
from . import test_allocation_service as fixtures
from .allocation_service import submit_onboarding, manual_change, withdraw, configure_group, AllocationError
from .approved_plan import state, guest_members
from .catalog_models import CatalogDelivery, CatalogModuleRevision, CatalogModule, CatalogGroup
from .models import SuitabilityRplReport
from .rpl_report import _save_report, ReportInputError
from .rpl_review import catalogue_baseline, calculate
from .test_rpl_report import base_payload, source_snapshot


@override_settings(ENROLMENT_PROGRAMME_SOURCE='catalogue')
class ApprovedPlanTests(TestCase):
    databases = {'default', 'enrolment'}
    make_cohort = fixtures.CatalogueAllocationTests.make_cohort
    make_group = fixtures.CatalogueAllocationTests.make_group
    make_learner = fixtures.CatalogueAllocationTests.make_learner
    verify_empty = fixtures.CatalogueAllocationTests.verify_empty

    def setUp(self):
        # This fixture provisions the approval graph, not the legacy review
        # signing tables. Keep the Delivery gate closed while testing approval.
        signer = patch('learner_api.learner_progression.delivery_signatures_complete', return_value=False)
        signer.start()
        self.addCleanup(signer.stop)
        # These approval fixtures assume an independently confirmed meeting
        # schedule; schedule expiry is covered by document readiness tests.
        schedule = patch('personal_calendar.reservations.document_schedule',
                         return_value={'monthlyCoachingMeetings': [], 'progressReviews': []})
        schedule.start()
        self.addCleanup(schedule.stop)
        fixtures.CatalogueAllocationTests.setUp(self)
        self.cohort.training_duration_months = 12
        self.cohort.epa_period = 5
        self.cohort.epa_unit = 'months'
        self.cohort.save(update_fields=['training_duration_months', 'epa_period', 'epa_unit', 'updated_at'])
        self.programme.funding_band_maximum = Decimal('8000.00')
        self.programme.epao = 'Fictional Assessment Organisation'
        self.programme.epao_registration_number = 'EPA0000'
        self.programme.save(update_fields=['funding_band_maximum', 'epao',
                                           'epao_registration_number', 'updated_at'])
        self.profile = LearnerProfile.objects.create(enrolment_id=self.source.pk,
            programme=self.programme.name, programme_id=str(self.programme.pk),
            cohort=self.cohort.name, cohort_id=str(self.cohort.pk), lifecycle_status='onboarding')
        revision = CatalogModuleRevision.objects.get()
        revision.source_curriculum = {'description': 'Verified synthetic curriculum', 'planned_otj_hours': '138.00',
            'weeks': [{'id': 'week-one', 'week': 1, 'content': 'Learning', 'planned_otj_hours': '138.00',
                       'components': [{'id': 'component-one', 'type': 'Teaching', 'source_status': 'active', 'planned_otj_hours': '138.00'}]}]}
        revision.save()
        self.second = CatalogModule.objects.create(programme=self.programme, name='Second requirement', weeks=4)
        second_revision = CatalogModuleRevision.objects.create(module=self.second, number=1,
            name=self.second.name, weeks=4, source_curriculum={**revision.source_curriculum, 'planned_otj_hours': '109.99'})
        for group in self.groups:
            CatalogDelivery.objects.create(group=group, module=self.second, module_revision=second_revision, start_date='2027-04-01')
        submit_onboarding(self.source.pk, today=date(2027, 1, 15))
        self.source.refresh_from_db()
        self.row.refresh_from_db()
        self.profile.refresh_from_db()
        self.request = RequestFactory().put('/')
        self.request.login_account = SimpleNamespace(id=9, pk=9, role='admin', display_name='Test Assessor')
        self.context = dict(key='a' * 64, programmeId='ME_L4', programmeName=self.programme.name,
            enrolmentReference='TEST', practicalStartDate='2027-02-01', _sourceProgrammeId='ME_L4', _referenceNumber='TEST')
        self.snapshot = source_snapshot()
        self.snapshot['trainingPlan'] = catalogue_baseline('apprenticeship', self.source.pk)
        self.snapshot['proposedPlan'] = None
        self.assertTrue(self.snapshot['trainingPlan']['available'], self.snapshot['trainingPlan'])

    def save(self, payload):
        with patch('programme_suitability.rpl_report.build_source_snapshot', return_value=(self.snapshot, {})):
            return _save_report(self.request, self.source, 'apprenticeship', self.context, self.row, payload)

    def finalise(self, reductions=None, selections=None, confirm=False, confirm_dates=True, financial_override=None):
        reducing = bool(reductions)
        payload = base_payload(relevantPriorLearning=reducing, reductionJustified=reducing,
            reductions=reductions or [], deliverySelections=selections or [])
        draft = self.save(payload)
        if reducing:
            result = draft.source_versions['rplAssessment']
            payload.update(financialReduction=financial_override or result['suggestedDiscount'],
                           financialContext=result['contextKey'],
                           financialReason='Assessor-confirmed alternative amount' if financial_override else '')
            draft = self.save({**payload, 'revision': draft.revision})
        if confirm_dates:
            self.source.learner_start_date = '2027-02-01'
            self.source.learner_end_date = '2028-01-31'
            self.source.save(update_fields=['learner_start_date', 'learner_end_date'])
        self.row.refresh_from_db()
        self.row.review = {**self.row.review,
            **({'programmeDatesApproval': {'status': 'approved', 'startDate': '2027-02-01',
                'endDate': '2028-01-31', 'approvedBy': 9, 'approvedAt': '2026-12-16T12:00:00Z'}}
               if confirm_dates else {})}
        self.row.save(update_fields=['review'])
        self.final_payload = {**payload, 'revision': draft.revision, 'finalise': True, 'confirmReviewedPlan': confirm}
        return self.save(self.final_payload)

    def test_suitable_report_requires_dates_in_same_finalisation(self):
        with self.assertRaisesRegex(ReportInputError, 'Select and confirm programme dates'):
            self.finalise(confirm_dates=False)
        self.source.refresh_from_db()
        self.assertEqual(self.source.programme_status, 'Onboarding')
        self.assertFalse(SuitabilityRplReport.objects.filter(
            learner_id=self.source.pk, status='finalised').exists())
        report = self.save({**self.final_payload, 'programmeDates': {
            'source': 'admin_selected', 'startDate': '2027-02-01'}})
        self.assertEqual(report.status, 'finalised')
        self.source.refresh_from_db()
        self.assertEqual(self.source.programme_status, 'Ready to enrol')

    def test_http_unified_finalisation_confirms_dates_and_stops_at_ready(self):
        from .models import CohortGroupAllocation

        payload = base_payload()
        draft = self.save(payload)
        final = {**payload, 'revision': draft.revision, 'finalise': True,
                 'confirmReviewedPlan': True, 'programmeDates': {
                     'source': 'admin_selected', 'startDate': '2027-02-01'}}
        result = self._http_finalise(final)
        self.assertEqual(result.status_code, 200, result.content)
        self.source.refresh_from_db(); self.row.refresh_from_db()
        self.assertEqual(self.source.programme_status, 'Ready to enrol')
        self.assertEqual(self.source.learner_start_date, '2027-02-01')
        self.assertEqual(self.source.learner_end_date, self.source.practical_period_end_date)
        self.assertEqual(self.source.apprenticeship_end_date, '2028-06-30')
        from enrolment_api.document_templates.learner_sources import (
            document_dates, lms_cohort_end, lms_apprenticeship_end)
        self.assertEqual(document_dates(self.source)[:2], (date(2027, 2, 1), date(2028, 1, 31)))
        self.assertEqual(lms_cohort_end(self.source), (date(2028, 1, 31), ''))
        self.assertEqual(lms_apprenticeship_end(self.source), (date(2028, 6, 30), ''))
        self.assertEqual(self.row.review['programmeDatesApproval']['startSource'], 'admin_selected')
        self.assertNotIn('learningStartEvidence', self.row.review['programmeDatesApproval'])
        self.assertEqual(CohortGroupAllocation.objects.filter(learner_id=self.source.pk,
            status='assigned').count(), 1)
        second = self._http_finalise(final)
        self.assertEqual(second.status_code, 200, second.content)
        self.assertEqual(CohortGroupAllocation.objects.filter(learner_id=self.source.pk,
            status='assigned').count(), 1)

    def test_http_unified_finalisation_missing_start_date_rolls_back(self):
        from .models import CohortGroupAllocation
        payload = base_payload()
        draft = self.save(payload)
        final = {**payload, 'revision': draft.revision, 'finalise': True,
                 'confirmReviewedPlan': True, 'programmeDates': {
                     'source': 'admin_selected', 'startDate': ''}}
        response = self._http_finalise(final)
        self.assertEqual(response.status_code, 400, response.content)
        self.source.refresh_from_db(); self.row.refresh_from_db()
        self.assertEqual(self.source.programme_status, 'Onboarding')
        self.assertFalse(SuitabilityRplReport.objects.filter(learner_id=self.source.pk,
            status='finalised').exists())
        self.assertFalse(CohortGroupAllocation.objects.filter(learner_id=self.source.pk,
            status='assigned').exists())
        self.assertNotIn('programmeDatesApproval', self.row.review)

    def test_finalise_saves_current_unsaved_review_and_approves_plan_atomically(self):
        from .models import CohortGroupAllocation

        draft = self.save(base_payload())
        changed = base_payload(
            revision=draft.revision, finalise=True, confirmReviewedPlan=True,
            suitabilityJustification='The assessor reviewed updated role evidence and confirms this programme is suitable.',
            rplJustification='The assessor reviewed updated prior learning evidence and retains the complete training plan.',
            finalSummary='Final assessor decision after reviewing the latest text.',
            programmeDates={'source': 'admin_selected', 'startDate': '2027-02-01'},
        )
        response = self._http_finalise(changed)
        self.assertEqual(response.status_code, 200, response.content)
        final = SuitabilityRplReport.objects.get(pk=draft.pk)
        self.source.refresh_from_db(); self.row.refresh_from_db()
        self.assertEqual(final.status, 'finalised')
        self.assertEqual(final.suitability_justification, changed['suitabilityJustification'])
        self.assertEqual(final.rpl_justification, changed['rplJustification'])
        self.assertIsNotNone(final.suitability_reviewed_at)
        self.assertIsNotNone(final.rpl_reviewed_at)
        self.assertEqual(self.row.review['trainingPlanApproval']['reportId'], final.pk)
        self.assertEqual(self.row.review['learnerPriceApproval']['reportId'], final.pk)
        self.assertEqual(self.row.review['programmeDatesApproval']['startDate'], '2027-02-01')
        self.assertEqual(self.source.programme_status, 'Ready to enrol')
        self.assertEqual(CohortGroupAllocation.objects.filter(learner_id=self.source.pk, status='assigned').count(), 1)

    def test_http_unified_finalisation_accepts_verified_booking_without_changing_it(self):
        from learner_api.models import StaffUser
        from .models import ExternalFirstSessionBooking
        staff = StaffUser.objects.create(username='Isolated Coach', email='coach@example.invalid', access='coach')
        booking = ExternalFirstSessionBooking.objects.create(
            learner_id=self.source.pk, staff=staff, directory_id=1, business_id='isolated-business',
            service_id='isolated-service', booking_staff_id='isolated-staff', appointment_id='isolated-appointment',
            status='confirmed', start_at=timezone.make_aware(datetime(2027, 2, 1, 10, 0)),
            end_at=timezone.make_aware(datetime(2027, 2, 1, 10, 30)))
        payload = base_payload()
        draft = self.save(payload)
        final = {**payload, 'revision': draft.revision, 'finalise': True,
                 'confirmReviewedPlan': True, 'programmeDates': {
                     'source': 'verified_booking', 'startDate': '2027-02-01',
                     'bookingAppointmentId': booking.appointment_id}}
        result = self._http_finalise(final)
        self.assertEqual(result.status_code, 200, result.content)
        booking.refresh_from_db(); self.source.refresh_from_db(); self.row.refresh_from_db()
        self.assertEqual(booking.status, 'confirmed')
        self.assertEqual(booking.appointment_id, 'isolated-appointment')
        self.assertEqual(self.source.learner_start_date, '2027-02-01')
        self.assertEqual(self.row.review['programmeDatesApproval']['bookingAppointmentId'], 'isolated-appointment')

    def reduction(self, hours='109.99'):
        return {'moduleId': str(self.second.pk), 'reducedHours': hours, 'ksbCodes': [],
                'evidence': 'Verified prior learning', 'assessorComments': 'Assessor decision'}

    def test_finish_pending_and_standard_finalisation_persists_all_projections(self):
        from enrolment_api.document_templates.service import issue_blocker
        self.assertIn('Approve a suitable', issue_blocker('training-plan', self.source))
        self.assertEqual(issue_blocker('ilr', self.source), '')
        self.assertIsNone(self.source.learning_plan)
        self.assertEqual(state(self.source.pk)['status'], 'awaiting_assessment')
        self.assertEqual(read(self.source)['modules'], [])
        self.assertEqual(effective_training_plan(self.source), [])
        result = self.finalise()
        self.source.refresh_from_db(); self.profile.refresh_from_db()
        self.assertEqual(result.status, 'finalised')
        self.assertEqual(self.source.learning_plan, self.profile.learning_plan)
        self.assertEqual(len(self.source.learning_plan), 2)
        self.assertEqual(self.profile.plan_modules.count(), 2)
        self.assertEqual(self.profile.plan_modules.first().weeks.count(), 1)
        self.assertEqual(self.profile.plan_modules.first().weeks.first().components.count(), 1)
        self.assertEqual(self.profile.planned_hours, Decimal('247.99'))
        self.assertEqual(len(read(self.source)['modules']), 2)
        self.assertFalse(read(self.source)['blockers'])
        self.assertEqual(effective_training_plan(self.source), self.source.learning_plan)
        from enrolment_api.document_templates.learner_sources import plan_modules
        self.assertEqual(plan_modules(self.source), self.source.learning_plan)

        self.assertEqual(state(self.source.pk)['status'], 'approved')
        self.assertEqual(issue_blocker('training-plan', self.source), '')
        self.source.learner_start_date = '2027-02-02'
        self.assertIn('Confirm the exact learner-specific', issue_blocker('training-plan', self.source))
        again = self.save(self.final_payload)
        self.assertEqual(again.pk, result.pk)
        self.assertEqual(self.profile.plan_modules.count(), 2)

    def test_relational_plan_uses_explicit_database_alias_with_production_router(self):
        from learner_api.active_users import replace_training_plan
        from learner_api.models import LearnerTrainingPlanModule

        self.finalise()
        self.source.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertEqual(self.profile._state.db, 'default')
        with override_settings(DATABASE_ROUTERS=['learner_api.routers.EnrolmentRouter']):
            with self.assertRaisesRegex(ValueError, 'router prevents this relation'):
                LearnerTrainingPlanModule(learner=self.profile, position=1)
            replace_training_plan(self.profile, self.source.learning_plan, using='default')
        self.assertEqual(self.profile.plan_modules.using('default').count(), 2)
        self.assertEqual(self.profile.plan_modules.using('default').first().weeks.using('default').count(), 1)

    def test_relational_plan_failure_rolls_back_report_allocation_and_price(self):
        from .models import CohortGroupAllocation

        with patch('learner_api.active_users.replace_training_plan',
                   side_effect=ValueError('synthetic relational write failure')):
            with self.assertRaisesRegex(ValueError, 'synthetic relational write failure'):
                self.finalise()
        self.source.refresh_from_db()
        self.row.refresh_from_db()
        self.assertEqual(self.source.group, '')
        self.assertIsNone(self.source.learning_plan)
        self.assertFalse(SuitabilityRplReport.objects.filter(learner_id=self.source.pk, status='finalised').exists())
        self.assertFalse(CohortGroupAllocation.objects.filter(learner_id=self.source.pk, status='assigned').exists())
        self.assertNotIn('learnerPriceApproval', self.row.review)

    def _prepared_http_finalisation(self):
        _, alternative, selection = self.marketing_alternative()
        payload = base_payload(relevantPriorLearning=True, reductionJustified=True,
            reductions=[self.reduction()], deliverySelections=selection)
        draft = self.save(payload)
        calculation = draft.source_versions['rplAssessment']
        payload.update(financialReduction=calculation['suggestedDiscount'],
                       financialContext=calculation['contextKey'])
        draft = self.save({**payload, 'revision': draft.revision})
        self.source.learner_start_date = '2027-02-01'
        self.source.learner_end_date = '2028-01-31'
        self.source.save(update_fields=['learner_start_date', 'learner_end_date'])
        self.row.refresh_from_db()
        self.row.review = {**self.row.review, 'programmeDatesApproval': {
            'status': 'approved', 'startDate': '2027-02-01', 'endDate': '2028-01-31',
            'approvedBy': 9, 'approvedAt': '2026-12-16T12:00:00Z'}}
        self.row.save(update_fields=['review'])
        return alternative, {**payload, 'revision': draft.revision, 'finalise': True,
                             'confirmReviewedPlan': True}

    def _http_finalise(self, payload):
        import json
        from unittest.mock import patch

        path = f'/enrolment_api/programme-suitability/apprenticeship/{self.source.pk}/suitability-rpl/'
        with override_settings(MIDDLEWARE=[], ROOT_URLCONF='enrollment_service.urls'), \
             patch('login.permissions.authenticate_request', return_value=self.request.login_account), \
             patch('programme_suitability.rpl_report._learner', return_value=self.source), \
             patch('programme_suitability.rpl_report._programme_assessment', return_value=self.row), \
             patch('programme_suitability.rpl_report._context', return_value=self.context):
            return self.client.put(path, data=json.dumps(payload), content_type='application/json')

    def test_http_finalisation_is_idempotent_with_home_seat_and_alternative_attendance(self):
        from .models import CohortGroupAllocation, CohortGroupAllocationEvent

        alternative, payload = self._prepared_http_finalisation()
        first = self._http_finalise(payload)
        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(first.json()['report']['status'], 'finalised')
        self.source.refresh_from_db()
        self.row.refresh_from_db()
        self.assertEqual(self.source.cohort, self.cohort.name)
        self.assertEqual(self.source.group, 'G1')
        self.assertEqual(self.source.learning_plan[1]['catalogueDeliveryId'], str(alternative.pk))
        self.assertEqual(CohortGroupAllocation.objects.filter(learner_id=self.source.pk,
            status='assigned').count(), 1)
        self.assertEqual(guest_members(alternative.group_id), {})
        self.assertEqual(self.row.review['learnerPriceApproval']['reportId'], int(first.json()['report']['id']))
        before_events = CohortGroupAllocationEvent.objects.filter(allocation__learner_id=self.source.pk).count()
        before_modules = self.profile.plan_modules.count()
        before_price = deepcopy(self.row.review['learnerPriceApproval'])
        second = self._http_finalise(payload)
        self.assertEqual(second.status_code, 200, second.content)
        self.assertEqual(second.json()['report']['id'], first.json()['report']['id'])
        self.row.refresh_from_db()
        self.assertEqual(CohortGroupAllocationEvent.objects.filter(allocation__learner_id=self.source.pk).count(), before_events)
        self.assertEqual(self.profile.plan_modules.count(), before_modules)
        self.assertEqual(self.row.review['learnerPriceApproval'], before_price)

    def test_http_response_failure_after_commit_can_be_reconciled_without_reapplying(self):
        from .models import CohortGroupAllocationEvent

        _, payload = self._prepared_http_finalisation()
        with patch('programme_suitability.rpl_report._report_json', side_effect=ValueError('synthetic response failure')):
            failed_response = self._http_finalise(payload)
        self.assertEqual(failed_response.status_code, 500)
        self.assertEqual(failed_response.json()['code'], 'report_response_failed')
        report = SuitabilityRplReport.objects.get(learner_id=self.source.pk)
        self.assertEqual(report.status, 'finalised')
        before_events = CohortGroupAllocationEvent.objects.filter(allocation__learner_id=self.source.pk).count()
        recovered = self._http_finalise(payload)
        self.assertEqual(recovered.status_code, 200, recovered.content)
        self.assertEqual(recovered.json()['report']['id'], str(report.pk))
        self.assertEqual(CohortGroupAllocationEvent.objects.filter(allocation__learner_id=self.source.pk).count(), before_events)

    def test_http_projection_failure_rolls_back_and_returns_retriable_error(self):
        from .models import CohortGroupAllocation

        _, payload = self._prepared_http_finalisation()
        with patch('learner_api.active_users.replace_training_plan',
                   side_effect=ValueError('synthetic relational write failure')):
            response = self._http_finalise(payload)
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()['code'], 'report_transaction_failed')
        self.source.refresh_from_db()
        self.row.refresh_from_db()
        self.assertEqual(self.source.group, '')
        self.assertFalse(SuitabilityRplReport.objects.filter(
            learner_id=self.source.pk, status='finalised').exists())
        self.assertFalse(CohortGroupAllocation.objects.filter(
            learner_id=self.source.pk, status='assigned').exists())
        self.assertNotIn('learnerPriceApproval', self.row.review)

    def test_programme_dates_require_explicit_admin_confirmation_and_stale_values_block_issue(self):
        import json
        from enrolment_api.document_templates.service import issue_blocker
        from .programme_dates import programme_dates
        self.finalise()
        self.row.refresh_from_db()
        self.row.review = {**self.row.review, 'programmeDatesApproval': {}}
        self.row.save(update_fields=['review'])
        self.source.learner_start_date = '2027-02-01'
        self.source.learner_end_date = '2028-01-31'
        self.source.save(update_fields=['learner_start_date', 'learner_end_date'])
        self.assertIn('Confirm the exact', issue_blocker('training-plan', self.source))
        request = RequestFactory().post('/', data=json.dumps({
            'confirm': True, 'startDate': '2027-02-01', 'endDate': '2028-01-31',
            'reason': 'Reviewed against approved plan and first session.'}),
            content_type='application/json')
        request.login_account = self.request.login_account
        request._dont_enforce_csrf_checks = True
        result = programme_dates(request, 'apprenticeship', self.source.pk)
        self.assertEqual(result.status_code, 200, result.content)
        self.assertTrue(json.loads(result.content)['confirmed'])
        self.assertEqual(issue_blocker('training-plan', self.source), '')
        self.assertEqual(issue_blocker('written-agreement', self.source), '')
        from learner_api.written_agreement import _programme_costs
        self.assertEqual(_programme_costs(self.source)['total'], float(self.programme.total_cost))
        self.source.learner_start_date = '2027-02-02'
        self.source.save(update_fields=['learner_start_date'])
        self.assertIn('Confirm the exact', issue_blocker('training-plan', self.source))

    def test_finalisation_freezes_approved_programme_price_without_second_form(self):
        from .learner_price import approved_quote
        from .models import CohortGroupAllocation
        from enrolment_api.document_templates.service import issue_blocker
        from learner_api.written_agreement import _programme_costs

        original = self.programme.total_cost
        report = self.finalise()
        self.row.refresh_from_db()
        marker = self.row.review['learnerPriceApproval']
        quote = approved_quote(self.row.review)
        self.assertIsNotNone(quote, marker)
        self.assertEqual(marker['source'], 'finalised_rpl_report')
        self.assertEqual(marker['reportId'], report.pk)
        self.assertEqual(marker['approvedBy'], 9)
        self.assertEqual(quote['total_cost'], format(original, '.2f'))
        self.assertEqual(quote['allocations']['epa'], format(self.programme.epa_cost, '.2f'))
        self.assertEqual(sum(Decimal(v) for v in quote['allocations'].values()), Decimal(quote['total_cost']))
        self.assertEqual(_programme_costs(self.source)['total'], float(original))
        self.assertEqual(issue_blocker('written-agreement', self.source), '')
        self.assertTrue(CohortGroupAllocation.objects.filter(learner_id=self.source.pk, status='assigned').exists())
        self.programme.refresh_from_db()
        self.assertEqual(self.programme.total_cost, original)
        self.assertEqual(self.save(self.final_payload).pk, report.pk)
        self.row.refresh_from_db()
        self.assertEqual(self.row.review['learnerPriceApproval'], marker)

    def test_confirmed_reduction_is_applied_once_with_epa_unchanged(self):
        from .learner_price import approved_quote
        from learner_api.written_agreement import _programme_costs

        self.programme.total_cost = Decimal('9000.00')
        self.programme.epa_cost = Decimal('1350.00')
        self.programme.funding_band_maximum = Decimal('10000.00')
        self.programme.save()
        self.snapshot['trainingPlan'] = catalogue_baseline('apprenticeship', self.source.pk)
        report = self.finalise([self.reduction()])
        self.row.refresh_from_db()
        quote = approved_quote(self.row.review)
        assessment = report.source_versions['rplAssessment']
        self.assertEqual(Decimal(quote['total_cost']), Decimal('9000.00') - Decimal(assessment['confirmedDiscount']))
        self.assertEqual(quote['allocations']['epa'], '1350.00')
        self.assertEqual(Decimal(quote['base_cost']), Decimal(quote['total_cost']) - Decimal('1350.00'))
        self.assertEqual(sum(Decimal(v) for v in quote['allocations'].values()), Decimal(quote['total_cost']))
        self.assertEqual(_programme_costs(self.source)['pricingSnapshot'], quote)
        self.programme.refresh_from_db()
        self.assertEqual(self.programme.total_cost, Decimal('9000.00'))

    def test_assessor_override_freezes_example_price_and_keeps_history(self):
        from .learner_price import approved_quote
        from learner_api.written_agreement import _programme_costs

        self.programme.total_cost = Decimal('9000.00')
        self.programme.epa_cost = Decimal('1350.00')
        self.programme.funding_band_maximum = Decimal('10000.00')
        self.programme.save()
        self.snapshot['trainingPlan'] = catalogue_baseline('apprenticeship', self.source.pk)
        payload = base_payload(relevantPriorLearning=True, reductionJustified=True,
            reductions=[self.reduction()], deliverySelections=[])
        draft = self.save(payload)
        payload.update(financialReduction='1931.26',
            financialContext=draft.source_versions['rplAssessment']['contextKey'],
            financialReason='Assessor confirmed a different reduction after evidence review.')
        draft = self.save({**payload, 'revision': draft.revision})
        self.row.refresh_from_db()
        historical = {'status': 'reviewed', 'reportId': draft.pk, 'approvedTotal': '8000.00'}
        self.source.learner_start_date = '2027-02-01'
        self.source.learner_end_date = '2028-01-31'
        self.source.save(update_fields=['learner_start_date', 'learner_end_date'])
        self.row.review = {**self.row.review, 'learnerPriceApproval': historical,
                           'programmeDatesApproval': {'status': 'approved',
                               'startDate': '2027-02-01', 'endDate': '2028-01-31'}}
        self.row.save(update_fields=['review'])
        report = self.save({**payload, 'revision': draft.revision, 'finalise': True})
        self.row.refresh_from_db()
        marker = self.row.review['learnerPriceApproval']
        quote = approved_quote(self.row.review)
        self.assertEqual(report.source_versions['rplAssessment']['confirmedDiscount'], '1931.26')
        self.assertEqual(marker['confirmedReduction'], '1931.26')
        self.assertEqual(quote['total_cost'], '7068.74')
        self.assertEqual(quote['base_cost'], '5718.74')
        self.assertEqual(quote['allocations']['epa'], '1350.00')
        self.assertEqual(sum(Decimal(v) for v in quote['allocations'].values()), Decimal('7068.74'))
        self.assertEqual(marker['history'][0], historical)
        self.assertEqual(_programme_costs(self.source)['total'], 7068.74)
        self.assertEqual(quote['allocation_percentages'], {
            'kbc_training': 40, 'distance_training': 40, 'assessment': 15, 'materials': 5})
        type(self.programme).objects.filter(pk=self.programme.pk).update(total_cost=Decimal('11000.00'))
        self.assertEqual(_programme_costs(self.source)['pricingSnapshot'], quote)

    def test_missing_funding_band_rolls_back_finalisation(self):
        self.programme.funding_band_maximum = None
        self.programme.save()
        self.snapshot['trainingPlan'] = catalogue_baseline('apprenticeship', self.source.pk)
        with self.assertRaisesRegex(ReportInputError, 'funding band maximum'):
            self.finalise()
        self.assertFalse(SuitabilityRplReport.objects.filter(learner_id=self.source.pk, status='finalised').exists())
        self.row.refresh_from_db()
        self.assertNotIn('learnerPriceApproval', self.row.review)

    def test_retired_manual_price_endpoint_cannot_override_finalised_report(self):
        import json
        from .learner_price import learner_price

        self.finalise()
        self.row.refresh_from_db()
        before = deepcopy(self.row.review['learnerPriceApproval'])
        request = RequestFactory().post('/', data=json.dumps({'confirm': True, 'total': '1.00'}),
                                        content_type='application/json')
        request.login_account = self.request.login_account
        request._dont_enforce_csrf_checks = True
        response = learner_price(request, 'apprenticeship', self.source.pk)
        self.assertEqual(response.status_code, 405)
        self.row.refresh_from_db()
        self.assertEqual(self.row.review['learnerPriceApproval'], before)

    def test_approved_price_seeds_draft_ilr_tnp_once_without_touching_master(self):
        from .learner_ilr_models import IlrAimFinancialRecord, IlrLearnerEpisode, IlrLearningDelivery
        from .learner_price import seed_draft_tnp

        self.programme.total_cost = Decimal('9000.00')
        self.programme.epa_cost = Decimal('1350.00')
        self.programme.funding_band_maximum = Decimal('10000.00')
        self.programme.save()
        self.snapshot['trainingPlan'] = catalogue_baseline('apprenticeship', self.source.pk)
        self.finalise([self.reduction()], financial_override='1931.26')
        self.row.refresh_from_db()
        episode = IlrLearnerEpisode.objects.create(
            learner_id=self.source.pk, learner_uuid=uuid4(), catalogue_programme=self.programme,
            collection_year='2026-27', learning_start_date=date(2027, 2, 1),
            episode_number=1, idempotency_key=uuid4(), created_by='Synthetic Admin')
        aim = IlrLearningDelivery.objects.create(
            episode=episode, learner_id=self.source.pk, aim_type='1',
            aim_seq_number=1, learn_aim_ref='ZPROG001', funding_model='36',
            programme_type='25', standard_code='123', start_date=date(2027, 2, 1),
            created_by='Synthetic Admin', updated_by='Synthetic Admin')
        self.assertEqual(seed_draft_tnp(self.source.pk, self.row.review, 'Synthetic Admin'), 1)
        rows = list(IlrAimFinancialRecord.objects.filter(aim=aim).order_by('financial_code'))
        self.assertEqual([(r.financial_type, r.financial_code, r.amount, r.state) for r in rows],
            [('TNP', '1', 5719, 'draft'), ('TNP', '2', 1350, 'draft')])
        self.assertEqual(seed_draft_tnp(self.source.pk, self.row.review, 'Synthetic Admin'), 0)
        self.assertEqual(IlrAimFinancialRecord.objects.filter(aim=aim).count(), 2)
        self.assertEqual(episode.events.filter(event_type='financial_seeded').count(), 1)
        rows[0].amount = 5700
        rows[0].source = 'staff_correction'
        rows[0].save(update_fields=['amount', 'source'])
        self.assertEqual(seed_draft_tnp(self.source.pk, self.row.review, 'Synthetic Admin'), 0)
        rows[0].refresh_from_db()
        self.assertEqual((rows[0].amount, rows[0].source), (5700, 'staff_correction'))

    def test_full_and_partial_reductions_preserve_distinct_meaning(self):
        result = self.finalise([self.reduction()])
        self.source.refresh_from_db()
        self.assertEqual(len(self.source.learning_plan), 1)
        self.assertEqual(Decimal(self.source.planned_hours), Decimal('138'))
        self.assertEqual(result.source_versions['rplAssessment']['reductionHours'], '109.99')

    def test_approved_readers_keep_exact_revision_dates_and_hours_after_catalogue_update(self):
        self.finalise()
        self.source.refresh_from_db()
        entry = self.source.learning_plan[0]
        delivery = CatalogDelivery.objects.get(pk=entry['catalogueDeliveryId'])
        original = delivery.module_revision
        replacement = CatalogModuleRevision.objects.create(module=delivery.module,
            number=original.number + 1, name='Later curriculum', weeks=original.weeks,
            source_curriculum={**original.source_curriculum, 'planned_otj_hours': '999.00'})
        delivery.module_revision = replacement
        delivery.start_date = date(2028, 2, 1)
        delivery.save()
        rendered = next(m for m in read(self.source)['modules']
                        if m['catalogueDeliveryId'] == str(delivery.pk))
        self.assertEqual(rendered['catalogueRevisionId'], entry['catalogueRevisionId'])
        self.assertEqual(rendered['startDate'], entry['startDate'])
        self.assertEqual(Decimal(str(rendered['moduleTotalOtjHours'])), Decimal(str(entry['hours'])))
        self.assertEqual(effective_training_plan(self.source), self.source.learning_plan)

    def test_missing_profile_is_created_without_activating_or_skipping_documents(self):
        # This empty fixture has no legacy progress tables/children to cascade.
        from django.db import connection
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM "Learner"."learners" WHERE id=%s', [self.profile.pk])
        self.source.email = 'new-assessment@example.invalid'
        self.source.save(update_fields=['email'])
        self.finalise()
        profile = LearnerProfile.objects.get(enrolment_id=self.source.pk)
        self.source.refresh_from_db()
        self.assertEqual(profile.uuid, self.source.uuid)
        self.assertEqual(profile.lifecycle_status, 'onboarding')
        self.assertEqual(profile.learning_plan, self.source.learning_plan)
        self.assertEqual(profile.plan_modules.count(), 2)
        from learner_api.active_users import hydrate_source_training_plan
        with patch('learner_api.active_users.hydrate_training_plan', side_effect=AssertionError('No live hydration')):
            self.assertEqual(hydrate_source_training_plan(self.source), self.source.learning_plan)

    def test_unlinked_historical_profile_identity_requires_reconciliation(self):
        self.source.email = 'historical@example.invalid'; self.source.save(update_fields=['email'])
        self.profile.email = self.source.email; self.profile.enrolment_id = None
        self.profile.save(update_fields=['email', 'enrolment_id'])
        with self.assertRaisesRegex(ReportInputError, 'unlinked profile'):
            self.finalise()
        self.profile.refresh_from_db()
        self.assertIsNone(self.profile.enrolment_id)

    def test_partial_reduction_keeps_module_with_approved_hours(self):
        self.finalise([self.reduction('9.99')])
        self.source.refresh_from_db()
        self.assertEqual(len(self.source.learning_plan), 2)
        self.assertEqual(Decimal(self.source.planned_hours), Decimal('238'))
        second = next(m for m in read(self.source)['modules'] if m['academicModuleId'] == str(self.second.pk))
        self.assertEqual(second['moduleTotalOtjHours'], 100)
        self.assertEqual(second['approvedRplHours'], 9.99)

    def test_multiple_full_reductions_leave_explicit_empty_approved_plan(self):
        first = self.snapshot['trainingPlan']['modules'][0]
        self.finalise([self.reduction(), {**self.reduction('138'), 'moduleId': first['moduleId']}])
        self.source.refresh_from_db(); self.profile.refresh_from_db()
        self.assertEqual(self.source.learning_plan, [])
        self.assertEqual(self.profile.learning_plan, [])
        self.assertEqual(self.profile.plan_modules.count(), 0)
        self.assertEqual(effective_training_plan(self.source), [])
        self.assertEqual(Decimal(self.source.planned_hours), 0)

    def proposal(self):
        modules = self.snapshot['trainingPlan']['modules']
        proposal = {'data': {'modules': [], 'offerings': []},
                    'state': {'excludedModuleIds': [str(self.second.pk)], 'fixedModuleIds': [modules[0]['moduleId']]},
                    'saved': {'selections': []}, 'status': 'provisional'}
        self.row.review['yourModulesProposal'] = proposal
        self.row.save(update_fields=['review'])
        self.snapshot['proposedPlan'] = deepcopy(proposal)

    def test_standard_outcome_ignores_proposed_exclusion(self):
        self.proposal()
        self.finalise()
        self.source.refresh_from_db()
        self.assertEqual(len(self.source.learning_plan), 2)

    def test_different_exclusions_require_explicit_finalise_confirmation(self):
        self.proposal()
        with self.assertRaisesRegex(ReportInputError, 'differs from the submitted proposal'):
            self.finalise([self.reduction('9.99')])
        draft = SuitabilityRplReport.objects.get()
        payload = {**self.final_payload, 'revision': draft.revision, 'confirmReviewedPlan': True}
        self.assertEqual(self.save(payload).status, 'finalised')

    def test_missing_onboarding_and_database_alias_mismatch_block_finalisation(self):
        EnrolmentUser.all_learners.filter(pk=self.source.pk).update(onboarding_status='In progress')
        with self.assertRaisesRegex(ReportInputError, 'Complete onboarding'):
            self.finalise()
        EnrolmentUser.all_learners.filter(pk=self.source.pk).update(onboarding_status='Submitted')
        from .programme_assignment import ProgrammeAssignmentError
        with patch('programme_suitability.programme_assignment.assignment_database',
                   side_effect=ProgrammeAssignmentError('same database required')):
            with self.assertRaisesRegex(ReportInputError, 'same database'):
                self.save(self.final_payload)

    def test_waiting_group_stale_source_and_conflicting_plan_rollback(self):
        from .models import CohortGroupAllocation
        with transaction.atomic():
            self.assertEqual(CohortGroupAllocation.objects.get(learner_id=self.source.pk).status, 'awaiting_group')
            self.assertEqual(self.finalise().status, 'finalised')
            self.assertEqual(CohortGroupAllocation.objects.get(learner_id=self.source.pk).status, 'assigned')
            transaction.set_rollback(True)
        for change, message in [('stale', 'pricing changed'), ('plan', 'existing official')]:
            with self.subTest(change=change), transaction.atomic():
                if change == 'stale':
                    self.programme.total_cost = 7000; self.programme.save()
                else:
                    EnrolmentUser.all_learners.filter(pk=self.source.pk).update(learning_plan=[{'moduleId': 'manual'}])
                with self.assertRaisesRegex(ReportInputError, message):
                    self.finalise()
                self.assertFalse(SuitabilityRplReport.objects.filter(status='finalised').exists())
                transaction.set_rollback(True)

    def test_projection_failure_rolls_back_report_plan_and_approval(self):
        with patch('learner_api.active_users.replace_training_plan', side_effect=RuntimeError('projection failed')):
            with self.assertRaisesRegex(RuntimeError, 'projection failed'):
                self.finalise()
        self.source.refresh_from_db(); self.profile.refresh_from_db()
        self.assertIsNone(self.source.learning_plan)
        self.assertIsNone(self.profile.learning_plan)
        self.assertFalse(SuitabilityRplReport.objects.filter(status='finalised').exists())
        self.assertEqual(state(self.source.pk)['status'], 'awaiting_assessment')
        draft = SuitabilityRplReport.objects.get()
        self.final_payload['revision'] = draft.revision
        self.assertEqual(self.save(self.final_payload).status, 'finalised')

    def test_manual_placement_before_approval_cannot_take_a_seat(self):
        with self.assertRaisesRegex(AllocationError, 'Approve a suitable RPL report'):
            manual_change(self.source.pk, self.cohort.pk, self.groups[1].pk, actor='admin', reason='Schedule agreed')
        self.source.refresh_from_db()
        self.assertEqual(self.source.group, '')
        self.assertIsNone(self.source.learning_plan)
        self.assertEqual(self.profile.plan_modules.count(), 0)

    def test_approved_plan_cannot_be_silently_reassigned_or_amended(self):
        final = self.finalise()
        with self.assertRaisesRegex(AllocationError, 'Reconcile'):
            manual_change(self.source.pk, self.cohort.pk, self.groups[1].pk, actor='admin', reason='Move')
        with self.assertRaisesRegex(ReportInputError, 'approved operational plan'):
            draft = self.save(base_payload(newVersion=True, amendmentReason='Review amendment'))
            self.save(base_payload(revision=draft.revision, finalise=True))
        self.source.refresh_from_db()
        self.assertTrue(all(m['approvedReportId'] == final.pk for m in self.source.learning_plan))

    def test_cross_cohort_delivery_uses_only_home_group_seat(self):
        from .models import CohortGroupAllocation, CohortGroupPool
        other = self.make_cohort('Oct 2026', '2026-10-01')
        group = self.make_group(other, 'G1', 1)
        self.verify_empty(other)
        group.refresh_from_db()
        delivery = CatalogDelivery.objects.get(group=group)
        delivery.start_date = date(2027, 3, 1); delivery.save()
        group.maximum_capacity = 1
        group.occupancy_verified_members = [9002]
        group.save(update_fields=['maximum_capacity', 'occupancy_verified_members'])
        existing = EnrolmentUser.all_learners.create(
            id=9002, programme=self.programme.name, cohort=other.name, group='G1',
            learner_type='apprenticeship', programme_status='Onboarding', onboarding_status='Submitted')
        LearnerProfile.objects.create(enrolment_id=existing.pk, email='october-member@example.invalid',
            programme=self.programme.name,
            programme_id=str(self.programme.pk), cohort=other.name, cohort_id=str(other.pk),
            group_name='G1', group_id=str(group.pk))
        pool = CohortGroupPool.objects.get(cohort_id=str(other.pk))
        pool.verified_members = {str(group.pk): [existing.pk]}
        pool.save(update_fields=['verified_members'])
        self.snapshot['trainingPlan'] = catalogue_baseline('apprenticeship', self.source.pk)
        first = self.snapshot['trainingPlan']['modules'][0]
        selection = [{'moduleId': first['moduleId'], 'deliveryId': str(delivery.pk)}]
        self.finalise([self.reduction()], selection)
        self.source.refresh_from_db()
        self.assertEqual(self.source.cohort, self.cohort.name)
        self.assertEqual(self.source.group, 'G1')
        self.assertEqual(self.source.learning_plan[0]['cohortId'], str(other.pk))
        self.assertEqual(read(self.source)['modules'][0]['catalogueDeliveryId'], str(delivery.pk))
        self.assertEqual(guest_members(group.pk), {})
        allocation = CohortGroupAllocation.objects.get(learner_id=self.source.pk, status='assigned')
        self.assertEqual(allocation.pool.cohort_id, str(self.cohort.pk))
        self.assertEqual(allocation.group_id, str(self.groups[0].pk))
        from .allocation_service import group_availability
        self.assertEqual(group_availability(group)['available'], 0)
        self.assertEqual(group_availability(group)['confirmedLearners'], 1)
        withdraw(self.source.pk, actor='admin', reason='Withdrawn')
        self.assertEqual(guest_members(group.pk), {})
        self.source.refresh_from_db()
        self.assertEqual(len(self.source.learning_plan), 1)  # Historical plan retained.

    def test_home_group_full_does_not_silently_allocate_another_group(self):
        from .models import CohortGroupAllocation, CohortGroupPool
        home = self.groups[0]
        home.maximum_capacity = 1
        home.occupancy_verified_members = [9003]
        home.save(update_fields=['maximum_capacity', 'occupancy_verified_members'])
        existing = EnrolmentUser.all_learners.create(
            id=9003, programme=self.programme.name, cohort=self.cohort.name, group=home.name,
            learner_type='apprenticeship', programme_status='Onboarding', onboarding_status='Submitted')
        LearnerProfile.objects.create(enrolment_id=existing.pk, email='february-member@example.invalid',
            programme=self.programme.name, programme_id=str(self.programme.pk),
            cohort=self.cohort.name, cohort_id=str(self.cohort.pk),
            group_name=home.name, group_id=str(home.pk))
        pool = CohortGroupPool.objects.get(cohort_id=str(self.cohort.pk))
        pool.verified_members = {**pool.verified_members, str(home.pk): [existing.pk]}
        pool.save(update_fields=['verified_members'])
        with self.assertRaisesRegex(ReportInputError, 'selected home group differs'):
            self.finalise()
        self.source.refresh_from_db()
        self.assertEqual(self.source.group, '')
        self.assertIsNone(self.source.learning_plan)
        self.assertFalse(CohortGroupAllocation.objects.filter(learner_id=self.source.pk, status='assigned').exists())

    def test_unresolved_requirement_is_not_approved(self):
        first = self.snapshot['trainingPlan']['deliveries'][0]
        first['equivalence'] = 'unverified'; first['academicModuleId'] = None
        first['requiredModuleId'] = None
        with patch('programme_suitability.rpl_review.catalogue_baseline', return_value=self.snapshot['trainingPlan']):
            with self.assertRaisesRegex(ReportInputError, 'required programme module'):
                self.finalise()

    def marketing_alternative(self):
        """Isolated example with genuinely different module/revision/KSB/content."""
        first = CatalogModule.objects.get(name='Shared cohort curriculum')
        first.name = 'Marketing Impact and Planning'; first.save()
        CatalogModuleRevision.objects.filter(module=first).update(name=first.name, weeks=20)
        CatalogDelivery.objects.filter(module=first).update(end_date_override=date(2027, 6, 20))
        self.second.name = 'Social Media'; self.second.save()
        CatalogModuleRevision.objects.filter(module=self.second).update(name=self.second.name)
        CatalogDelivery.objects.filter(module=self.second).update(
            start_date=date(2027, 6, 21), end_date_override=date(2027, 9, 26))
        self.programme.epa_cost = 900; self.programme.save()
        home = CatalogModule.objects.create(programme=self.programme,
            name='Marketing Technology (MarTech)', weeks=15, external_id='synthetic-home-tech')
        curriculum = {'description': 'Home technology content', 'planned_otj_hours': '110.01',
            'weeks': [{'id': 'home-tech-week', 'week': 1, 'content': 'Home teaching',
                'planned_otj_hours': '110.01', 'components': [{'id': 'home-tech-component',
                'type': 'Teaching', 'source_status': 'active', 'planned_otj_hours': '110.01'}]}]}
        revision = CatalogModuleRevision.objects.create(module=home, number=1,
            name=home.name, weeks=15, ksbs=[{'code': 'K1'}], source_curriculum=curriculum)
        for group in self.groups:
            CatalogDelivery.objects.create(group=group, module=home, module_revision=revision,
                start_date=date(2027, 9, 28), end_date_override=date(2028, 1, 4))
        cohort = self.make_cohort('October 2026', '2026-10-01')
        group = CatalogGroup.objects.create(cohort=cohort, name='G1', allocation_priority=1,
            weekday=2, start_time='09:00', end_time='11:00')
        self.verify_empty(cohort)
        alternative = CatalogModule.objects.create(programme=self.programme, name='MarTech', weeks=14,
            external_id='synthetic-alternative-tech', source_cohort_external_id=str(cohort.pk))
        alternate_curriculum = {'description': 'October technology content', 'planned_otj_hours': '98.26',
            'weeks': [{'id': 'oct-tech-week', 'week': 1, 'content': 'October teaching',
                'planned_otj_hours': '98.26', 'components': [{'id': 'oct-tech-component',
                'type': 'Workshop', 'source_status': 'active', 'planned_otj_hours': '98.26'}]}]}
        alternate_revision = CatalogModuleRevision.objects.create(module=alternative, number=3,
            name=alternative.name, weeks=14, ksbs=[{'code': 'K2'}], source_curriculum=alternate_curriculum)
        delivery = CatalogDelivery.objects.create(group=group, module=alternative,
            module_revision=alternate_revision, start_date=date(2027, 6, 10), end_date_override=date(2027, 9, 15))
        self.snapshot['trainingPlan'] = catalogue_baseline('apprenticeship', self.source.pk)
        selection = [{'moduleId': str(home.pk), 'deliveryId': str(delivery.pk)}]
        proposal = {'data': {}, 'state': {'fixedModuleIds': [str(first.pk)],
            'excludedModuleIds': [str(self.second.pk)]}, 'saved': {'selections': selection}, 'status': 'provisional'}
        self.row.refresh_from_db()
        self.row.review['yourModulesProposal'] = proposal; self.row.save(update_fields=['review'])
        self.snapshot['proposedPlan'] = deepcopy(proposal)
        return home, delivery, selection

    def test_different_curriculum_uses_your_modules_match_and_persists_236_26_hours(self):
        home, alternative, selection = self.marketing_alternative()
        offer = next(o for o in self.snapshot['trainingPlan']['deliveries'] if o['id'] == str(alternative.pk))
        self.assertEqual(offer['requiredModuleId'], str(home.pk))
        self.assertEqual(offer['relevanceBasis'], 'title_candidate')
        self.assertEqual(offer['equivalence'], 'unverified')  # Equality is not required.
        report = self.finalise([self.reduction()])  # Reuses the submitted proposal.
        self.source.refresh_from_db(); self.profile.refresh_from_db()
        self.assertEqual(self.source.cohort, 'Feb 2027')
        self.assertEqual(self.source.group, 'G1')
        self.assertEqual(Decimal(self.source.planned_hours), Decimal('236.26'))
        self.assertEqual(self.profile.planned_hours, Decimal('236.26'))
        self.assertEqual(self.source.learning_plan, self.profile.learning_plan)
        self.assertEqual(self.profile.plan_modules.count(), 2)
        plan = self.source.learning_plan[1]
        self.assertEqual(plan['catalogueModuleId'], str(alternative.module_id))
        self.assertEqual(plan['moduleId'], 'synthetic-alternative-tech')
        self.assertEqual(plan['catalogueRevisionId'], str(alternative.module_revision_id))
        self.assertEqual(plan['catalogueDeliveryId'], str(alternative.pk))
        self.assertEqual(plan['cohortId'], str(alternative.group.cohort_id))
        self.assertEqual(plan['groupId'], str(alternative.group_id))
        self.assertEqual(plan['durationWeeks'], 14)
        self.assertEqual(plan['startDate'], '2027-06-10')
        self.assertEqual(plan['endDate'], '2027-09-15')
        self.assertEqual(plan['weeks'][0]['components'][0]['componentId'], 'oct-tech-component')
        reader = read(self.source)
        self.assertFalse(reader['blockers'])
        self.assertEqual(reader['modules'][1]['moduleTotalOtjHours'], 98.26)
        self.assertEqual(reader['modules'][1]['coveredKsbs'], [{'code': 'K2', 'description': None}])
        self.assertEqual(reader['modules'][1]['description'], 'October technology content')
        calculation = report.source_versions['rplAssessment']
        for key, expected in {'originalHours': '358', 'reductionHours': '109.99',
                'remainingHours': '248.01', 'deliveryHoursDifference': '-11.75',
                'projectedDeliveryHours': '236.26', 'suggestedDiscount': '1566.90',
                'confirmedDiscount': '1566.90', 'epaCost': '900'}.items():
            self.assertEqual(Decimal(calculation[key]), Decimal(expected), key)
        self.assertEqual(self.save(self.final_payload).pk, report.pk)
        self.assertEqual(guest_members(alternative.group_id), {})
        self.assertEqual(report.source_versions['planApplication']['moduleAttendance'], [{
            'cohortId': str(alternative.group.cohort_id), 'groupId': str(alternative.group_id),
            'deliveryId': str(alternative.pk)}])
        from learner_api.mappers import to_board
        from enrolment_api.document_templates.learner_sources import plan_modules
        self.assertEqual(to_board(self.source)['trainingPlanReview']['modules'], self.source.learning_plan)
        self.assertEqual(plan_modules(self.source), self.source.learning_plan)
        from io import BytesIO
        from pypdf import PdfReader
        from .server_pdf import render_report
        pdf_text = ' '.join(' '.join(page.extract_text() or '' for page in
                                    PdfReader(BytesIO(render_report(report))).pages).split())
        self.assertIn('Finalise approved', pdf_text)
        self.assertIn('236.26 hours', pdf_text)
        self.assertIn('109.99 hours', pdf_text)
        self.assertIn('1,566.90', pdf_text)

    def test_admin_approved_alternative_survives_group_closure(self):
        _, alternative, selection = self.marketing_alternative()
        alternative.group.refresh_from_db()
        alternative.group.accept_new_learners = False
        alternative.group.allocation_enabled = False
        alternative.group.save(update_fields=['accept_new_learners', 'allocation_enabled'])
        report = self.finalise([self.reduction()])
        self.source.refresh_from_db()
        self.assertEqual(report.status, 'finalised')
        self.assertEqual(report.source_snapshot['proposedPlan']['saved']['selections'], selection)
        self.assertEqual(report.source_versions['rplAssessment']['deliverySelections'], selection)
        self.assertEqual(self.source.learning_plan[1]['catalogueDeliveryId'], str(alternative.pk))
        self.assertEqual(Decimal(report.source_versions['rplAssessment']['reductionHours']), Decimal('109.99'))
        self.assertFalse(alternative.group.accept_new_learners)
        self.assertFalse(alternative.group.allocation_enabled)

    def test_admin_approved_alternative_survives_start_date_passing(self):
        _, alternative, selection = self.marketing_alternative()
        self.snapshot['capturedAt'] = '2027-07-01T12:00:00+00:00'
        self.snapshot['trainingPlanAsOf'] = '2027-01-15'
        self.snapshot['trainingPlan'] = catalogue_baseline('apprenticeship', self.source.pk,
                                                            as_of=date(2027, 1, 15))
        current = catalogue_baseline('apprenticeship', self.source.pk, as_of=date(2027, 7, 1))
        self.assertNotIn(str(alternative.pk), {offer['id'] for offer in current['deliveries']})
        report = self.finalise([self.reduction()])
        self.source.refresh_from_db()
        self.assertEqual(report.status, 'finalised')
        self.assertEqual(report.source_versions['rplAssessment']['deliverySelections'], selection)
        self.assertEqual(self.source.learning_plan[1]['catalogueDeliveryId'], str(alternative.pk))

    def test_new_unused_catalogue_option_does_not_reopen_admin_selection(self):
        other = self.make_cohort('Oct 2026', '2026-10-01')
        group = self.make_group(other, 'G1', 1)
        self.verify_empty(other)
        offer = CatalogDelivery.objects.get(group=group)
        offer.start_date = date(2027, 3, 1)
        offer.save(update_fields=['start_date', 'updated_at'])
        self.assertIn(str(offer.pk), {item['id'] for item in catalogue_baseline(
            'apprenticeship', self.source.pk)['deliveries']})
        report = self.finalise()
        self.assertEqual(report.status, 'finalised')
        self.source.refresh_from_db()
        self.assertNotIn(str(offer.pk), {item['catalogueDeliveryId'] for item in self.source.learning_plan})

    def test_archived_approved_delivery_blocks_with_actionable_error(self):
        _, alternative, _ = self.marketing_alternative()
        CatalogDelivery.objects.filter(pk=alternative.pk).update(archived_at=timezone.now())
        with self.assertRaisesRegex(ReportInputError, 'approved delivery is unavailable or archived'):
            self.finalise([self.reduction()])
        self.source.refresh_from_db()
        self.assertIsNone(self.source.learning_plan)

    def test_alternative_guest_load_does_not_consume_group_admission_seats(self):
        _, alternative, _ = self.marketing_alternative()
        group_id = alternative.group_id
        def occupied_guests(group, using):
            return {str(alternative.pk): set(range(2000, 2021))} if group == group_id else {}
        with patch('programme_suitability.approved_plan.guest_members', side_effect=occupied_guests):
            report = self.finalise([self.reduction()])
        self.source.refresh_from_db()
        self.assertEqual(report.status, 'finalised')
        self.assertEqual(self.source.learning_plan[1]['catalogueDeliveryId'], str(alternative.pk))
        self.assertEqual(guest_members(group_id), {})

    def test_admin_accepted_sequence_is_not_rechecked_as_learner_selection(self):
        _, alternative, selection = self.marketing_alternative()
        # The alternative begins before the fixed home module but overlaps less
        # than two months. The Admin accepts the exact reviewed delivery.
        CatalogDelivery.objects.filter(module__name='Marketing Impact and Planning', group__cohort=self.cohort).update(
            start_date=date(2027, 7, 20), end_date_override=date(2027, 8, 10))
        CatalogDelivery.objects.filter(module=self.second).update(
            start_date=date(2027, 8, 11), end_date_override=date(2027, 9, 26))
        self.snapshot['trainingPlan'] = catalogue_baseline('apprenticeship', self.source.pk)
        report = self.finalise([self.reduction()])
        self.source.refresh_from_db()
        self.assertEqual(report.status, 'finalised')
        self.assertEqual(report.source_versions['rplAssessment']['deliverySelections'], selection)
        self.assertEqual(self.source.learning_plan[0]['catalogueDeliveryId'], str(alternative.pk))
