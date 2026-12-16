"""Home-cohort support ownership before allocation; isolated PostgreSQL only."""
from copy import deepcopy
from datetime import date
import inspect
import json
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

from django.conf import settings
from django.db import connection
from django.test import TransactionTestCase, RequestFactory
from django.test.utils import CaptureQueriesContext
from learner_api.models import LearnerProfile, TrainingPlanDocument
from programme_suitability import staff_assignments
from programme_suitability.catalog_models import CatalogCohort, CatalogGroup
from programme_suitability.models import CohortGroupAllocation
from . import ownership, service, on_demand, views
from . import test_ownership as fixtures
from . import test_on_demand as demand_fixtures
from .test_graph_availability import config, Transport
from .graph_availability import Client, Provider


@skipUnless(getattr(settings, 'PERSONAL_CALENDAR_OCCURRENCE_STORAGE', False), 'Isolated PostgreSQL required')
class SupportOwnershipTests(TransactionTestCase):
    databases = {'default', 'enrolment'}
    setUp = fixtures.OwnershipTests.setUp
    person = fixtures.OwnershipTests.person
    context = fixtures.OwnershipTests.context
    build = fixtures.OwnershipTests.build
    save = fixtures.OwnershipTests.save
    owner = fixtures.OwnershipTests.owner
    _fixture_teardown = demand_fixtures.OnDemandTests._fixture_teardown

    def marketing(self, code='MM_L6'):
        self.academic['confirmedProgrammeId'] = code
        self.academic['learnerGroup'] = ''

    def test_single_home_group_resolves_before_allocation_without_opening_admissions(self):
        for code in ('ME_L4', 'MM_L6'):
            self.marketing(code)
            self.assertFalse(self.group.accept_new_learners)
            self.assertIsNone(self.group.occupancy_verified_at)
            current = self.build()
            self.assertEqual(current['supportOwnership']['staffUuid'], str(self.coach.uuid))
            self.assertTrue(all(owner['staffUuid'] == str(self.coach.uuid)
                for item in current['requirements'] for owner in item['ownershipByDate'].values()))
            self.assertFalse(CohortGroupAllocation.objects.exists())
            self.assertFalse(LearnerProfile.objects.exists())
            self.group.refresh_from_db()
            self.assertFalse(self.group.accept_new_learners)
            self.assertFalse(self.group.allocation_enabled)
            self.assertIsNone(self.group.occupancy_verified_at)

    def test_no_ppl_mixed_multiple_and_all_alternative_deliveries_keep_home_coach(self):
        other_coach = self.person(72004, 'Admin', 'coach')
        for code in ('ME_L4', 'MM_L6'):
            self.marketing(code)
            original = deepcopy(self.academic['deliveries'])
            for count in (0, 1, 2):
                for i, delivery in enumerate(self.deliveries):
                    if i < count:
                        cohort = CatalogCohort.objects.create(programme_id=self.academic['programmeId'],
                            name=f'Alternative {code}-{count}-{i}', start_date=date(2026, 10, 1), training_end_date=date(2028, 1, 31))
                        group = CatalogGroup.objects.create(cohort=cohort, name='Other cohort group', local_skills_coach=other_coach)
                    else:
                        group = self.group
                    delivery.group = group
                    delivery.save(update_fields=['group'])
                    self.academic['deliveries'][i].update(groupId=str(group.pk), cohortId=str(group.cohort_id))
                current = self.build()
                for item in current['requirements']:
                    self.assertTrue(all(o['staffUuid'] == str(self.coach.uuid) and o['groupId'] == str(self.group.pk)
                                        for o in item['ownershipByDate'].values()))
                    if item['type'] == 'progress':
                        self.assertIn(item['deliveryId'], {d['id'] for d in self.academic['deliveries']})
                provider = Provider(Client(config(), Transport()))
                result = on_demand.fetch(current, 'apprenticeship', self.learner.pk, 'synthetic', provider=provider)
                self.assertEqual(result['status'], 'ready')
                self.assertEqual(set(provider.observations), {self.coach.email.casefold()})
                self.assertLess(provider.client.metrics['scheduleRequests'], 24)
            self.academic['deliveries'] = original

    def test_ambiguous_home_groups_and_stale_explicit_membership_never_pick_another_coach(self):
        self.marketing()
        other = CatalogGroup.objects.create(cohort=self.group.cohort, name='Second', local_skills_coach=self.coach)
        self.assertEqual(self.owner('coaching', '2027-02-25')['code'], 'group_unresolved')
        with patch('personal_calendar.on_demand.Provider', side_effect=AssertionError('No Graph without ownership')):
            result = on_demand.fetch(self.build(), 'apprenticeship', self.learner.pk, 'synthetic')
        self.assertEqual(result['status'], 'attention_required')
        self.assertEqual(result['metrics']['mailboxes'], 0)
        other.delete()
        self.academic['learnerGroup'] = 'A stale group name'
        self.assertEqual(self.owner('coaching', '2027-02-25')['code'], 'group_unresolved')
        self.academic['learnerGroup'] = ''
        LearnerProfile.objects.create(enrolment_id=self.learner.pk, full_name='Synthetic', email='learner@example.invalid',
            lifecycle_status='Onboarding', group_id='unknown-group', cohort_id=str(self.group.cohort_id))
        self.assertEqual(self.owner('coaching', '2027-02-25')['code'], 'group_unresolved')

    def test_missing_or_inactive_coach_is_not_replaced_by_tutor(self):
        self.marketing()
        self.group.local_skills_coach = None
        self.group.save(update_fields=['local_skills_coach'])
        self.assertEqual(self.owner('progress', '2027-03-05')['code'], 'staff_missing')
        self.group.local_skills_coach = self.coach
        self.group.save(update_fields=['local_skills_coach'])
        self.coach.status = 'Inactive'
        self.coach.save(update_fields=['status'])
        self.assertEqual(self.owner('coaching', '2027-02-25')['code'], 'staff_ineligible')

    def test_marketing_assignment_revision_invalidates_availability_but_preserves_commitments(self):
        self.marketing()
        self.save()
        old = self.build()
        TrainingPlanDocument.objects.create(learner_kind='apprenticeship', learner_id=self.learner.pk, otjh={})
        replacement = self.person(72004, 'Admin', 'coach')
        staff_assignments.assign(CatalogGroup.objects.filter(pk=self.group.pk), str(replacement.uuid), 0, 'admin')
        updated = self.build()
        self.assertNotEqual(old['contextKey'], updated['contextKey'])
        self.assertEqual(updated['supportOwnership']['staffUuid'], str(replacement.uuid))
        self.assertTrue(updated['ownershipIssues'])
        self.assertTrue(all(i['protected'] for i in updated['ownershipIssues']))
        self.assertTrue(all(p['ownership']['staffUuid'] == str(self.coach.uuid) for p in updated['preferences'].values()))

    def test_stale_context_is_rejected_before_any_graph_request(self):
        request = RequestFactory().get('/availability/?context=old-context')
        with patch('personal_calendar.views.build', return_value={'contextKey':'new-context'}), patch('personal_calendar.on_demand.fetch') as fetch:
            response = inspect.unwrap(views.meeting_availability)(request, 'apprenticeship', 5001)
        self.assertEqual(response.status_code, 409)
        fetch.assert_not_called()

    def test_marketing_weekday_only_working_hours_require_explicit_monthly_exceptions(self):
        self.marketing()
        self.academic['period']['end'] = '2028-06-30'
        self.academic['homeCohort']['end'] = '2028-06-30'
        self.academic['deliveries'][-1]['end'] = '2028-06-30'
        current = self.build()
        self.assertEqual(sum(item['type'] == 'coaching' for item in current['requirements']), 17)
        result = on_demand.fetch(current, 'apprenticeship', self.learner.pk, 'synthetic',
            provider=Provider(Client(config(), Transport())))
        self.assertEqual(result['status'], 'ready')
        self.assertFalse(result['issues'])
        self.assertTrue(all(option['disabled']==(option['weekday']>4) for option in result['recurringOptions']['coaching']))
        self.assertTrue(any(not option['disabled'] for option in result['recurringOptions']['progress']))
        # Do not move weekend dates or silently choose a different calendar day.
        february = next(item for item in current['requirements'] if item['id'] == 'coaching:2027-02')
        self.assertEqual(february['dates'], [f'2027-02-{day}' for day in range(20, 29)])

    def test_bounded_queries_and_real_fixture_for_browser(self):
        self.marketing()
        with CaptureQueriesContext(connection) as captured:
            owner = ownership.load(self.academic, 'apprenticeship', self.learner.pk)
        self.assertEqual(owner['group']['status'], 'resolved')
        self.assertLessEqual(len(captured), 12)
        current = self.build()
        provider = Provider(Client(config(), Transport()))
        availability = on_demand.fetch(current, 'apprenticeship', self.learner.pk, 'synthetic', provider=provider)
        current['recurringOptions'] = availability['recurringOptions']
        # Optional ignored artefact, generated only from this synthetic local DB.
        if getattr(settings, 'SUPPORT_BROWSER_EVIDENCE', False):
            # A separate, explicitly seven-day synthetic working-hours case is
            # used to exercise the enabled controls in the browser. The normal
            # weekday-only case is covered above and must remain blocked.
            def seven_day_transport(url, **kwargs):
                response = Transport()(url, **kwargs)
                if not url.endswith('/token'):
                    for row in response.json()['value']:
                        row['workingHours']['daysOfWeek'] = ['monday','tuesday','wednesday','thursday','friday','saturday','sunday']
                return response
            availability = on_demand.fetch(current, 'apprenticeship', self.learner.pk, 'synthetic',
                provider=Provider(Client(config(), seven_day_transport)))
            current['recurringOptions'] = availability['recurringOptions']
            folder = Path(__file__).resolve().parents[2] / 'private/support-meetings'
            folder.mkdir(parents=True, exist_ok=True)
            (folder/'fixture.json').write_text(json.dumps(current, default=str), encoding='utf-8')
