"""Local ownership on isolated PostgreSQL, with real staff identities and FKs."""
from copy import deepcopy
from datetime import date, timedelta
from unittest import skipUnless
from unittest.mock import patch, Mock
from uuid import uuid4

from django.conf import settings
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from learner_api.models import StaffUser, TrainingPlanDocument, LearnerProfile
from login.models import LoginAccount
from programme_suitability.catalog_models import CatalogDelivery, CatalogGroup, CatalogCohort, CatalogModuleRevision
from programme_suitability import staff_assignments
from . import ownership, service, occurrences, reservations
from .models import LearningCalendar, LearningCalendarRevision, MeetingReservation
from .requirements import requirements
from .scheduling import options
from .test_occurrences import fixture, NOW


@skipUnless(getattr(settings, 'PERSONAL_CALENDAR_OCCURRENCE_STORAGE', False), 'Isolated PostgreSQL required')
class OwnershipTests(TestCase):
    databases = {'default', 'enrolment'}

    def setUp(self):
        self.coach = self.person(72001, 'Admin', 'coach')
        self.first = self.person(72002, 'Tutor', 'tutor')
        self.second = self.person(72003, 'Tutor', 'curriculum', 'tutor')
        self.context()
        for mocked in [patch('personal_calendar.academic.resolve', side_effect=lambda *a, **k: deepcopy(self.academic)),
                       patch('personal_calendar.sessions.project', return_value=([], [], [], 'ownership-sessions')),
                       patch('personal_calendar.service.timezone.now', return_value=NOW)]:
            mocked.start(); self.addCleanup(mocked.stop)

    def person(self, pk, position, access, extra=''):
        row = StaffUser.objects.create(id=pk, username=f'Staff {pk}', email=f'{pk}@example.invalid',
                                       position=position, access=access, access_extra=extra, status='Active')
        LoginAccount.objects.create(id=pk, subject_type='staff', subject_id=pk, role='staff', email=row.email, is_active=True)
        return row

    def context(self, code='PCP_L6', learner_id=5001):
        self.learner, self.academic = fixture(code, learner_id)
        self.group = CatalogGroup.objects.get(pk=self.academic['deliveries'][0]['groupId'])
        self.group.local_skills_coach = self.coach; self.group.save(update_fields=['local_skills_coach'])
        self.academic['learnerGroup'] = self.group.name
        self.deliveries = [CatalogDelivery.objects.get(pk=d['id']) for d in self.academic['deliveries']]
        for delivery, tutor in zip(self.deliveries, (self.first, self.second)):
            delivery.local_tutor = tutor; delivery.save(update_fields=['local_tutor'])
        self.deliveries[-1].end_date_override = date(2028, 1, 31)
        self.deliveries[-1].save(update_fields=['end_date_override'])
        self.academic['deliveries'][-1]['end'] = '2028-01-31'

    def build(self):
        return service.build('apprenticeship', self.learner.pk)

    def save(self):
        current = self.build()
        project = self.academic['confirmedProgrammeId'] in ('PCP_L6', 'APM_L4')
        return service.save('apprenticeship', self.learner.pk, {'action': 'save_recurring',
            'revision': current['revision'], 'contextKey': current['contextKey'],
            'recurring': {'coaching': {'key': 'last:4' if project else 'weekday:3:2027-02-25', 'time': '11:00'},
                          'progress': {'key': '4' if project else '1', 'time': '13:00'}}}, 'ownership-test')

    def owner(self, kind, day, delivery=None, module=None):
        item = {'type': kind, 'deliveryId': delivery or self.academic['deliveries'][0]['id'],
                'moduleId': module or self.academic['deliveries'][0]['academicModuleId']}
        return ownership.resolve(self.academic, ownership.load(self.academic, 'apprenticeship', self.learner.pk), item, day)

    def test_all_four_programmes_persist_real_responsible_uuids_and_stable_occurrences(self):
        for i, code in enumerate(('ME_L4', 'MM_L6', 'APM_L4', 'PCP_L6')):
            if i: self.context(code, 5001 + i)
            else: self.academic['confirmedProgrammeId'] = code
            current = self.save()
            calendar = LearningCalendar.objects.get(learner_id=self.learner.pk)
            rows = occurrences.rows(calendar)
            self.assertEqual(len(rows), 16)
            self.assertEqual(len([r for r in rows if r.preference_key == 'coaching']), 12)
            for row in rows:
                owner = row.metadata['ownership']
                self.assertEqual(owner['status'], 'resolved')
                if code in ('ME_L4', 'MM_L6'):
                    self.assertEqual(owner['staffUuid'], str(self.coach.uuid))
                elif row.preference_key == 'progress':
                    self.assertEqual(owner['deliveryId'], str(row.module_delivery_id))
                else:
                    expected = self.first if row.actual_date <= date(2027, 6, 20) else self.second
                    self.assertEqual(owner['staffUuid'], str(expected.uuid))
                self.assertEqual(row.end_at-row.start_at, timedelta(minutes=50))
            ids = [r.pk for r in rows]
            self.assertEqual(self.save()['revision'], current['revision'])
            self.assertEqual([r.pk for r in occurrences.rows(calendar)], ids)

    def test_mcm_actual_date_transition_retains_original_coaching_month(self):
        data = self.build()
        # June's next-week meeting takes place in July, under Module B's Tutor.
        preview = service.preview(data, {'coaching': {'key': 'next:4', 'time': '11:00'}})
        meeting = preview['preferences']['coaching:2027-06']
        self.assertEqual(meeting['date'], '2027-07-02')
        self.assertEqual(meeting['ownership']['staffUuid'], str(self.second.uuid))
        self.assertEqual(meeting['requirement']['month'], '2027-06')
        self.assertEqual(self.owner('coaching', '2027-06-20')['staffUuid'], str(self.first.uuid))
        self.assertEqual(self.owner('coaching', '2027-06-21')['staffUuid'], str(self.second.uuid))

    def test_pr_uses_exact_review_delivery_despite_another_active_module(self):
        day = '2027-07-02'
        self.assertEqual(self.owner('progress', day)['staffUuid'], str(self.first.uuid))
        self.assertEqual(self.owner('coaching', day)['staffUuid'], str(self.second.uuid))

    def test_alternative_cohort_and_authoritative_older_pinned_revision(self):
        cohort = CatalogCohort.objects.create(programme_id=self.academic['programmeId'], name='Alternative', start_date=date(2027,2,1), training_end_date=date(2028,1,31))
        group = CatalogGroup.objects.create(cohort=cohort, name='Other group')
        delivery = self.deliveries[0]
        delivery.group = group; delivery.save(update_fields=['group'])
        selected = self.academic['deliveries'][0]
        selected.update(groupId=str(group.pk), cohortId=str(cohort.pk))
        newer = CatalogModuleRevision.objects.create(module_id=delivery.module_id, number=2, name='Newer', weeks=20)
        delivery.module_revision = newer; delivery.save(update_fields=['module_revision'])
        self.assertNotEqual(selected['revisionId'], str(newer.pk))
        self.academic['status'] = 'approved'
        owner = self.owner('progress', '2027-03-05')
        self.assertEqual(owner['status'], 'resolved')
        self.assertEqual(owner['staffUuid'], str(self.first.uuid))
        self.assertEqual(owner['groupId'], str(group.pk))
        self.assertEqual(owner['revisionId'], selected['revisionId'])

    def test_missing_overlap_gap_inactive_and_revoked_tutor_access_are_not_bookable(self):
        self.assertEqual(self.owner('coaching', '2027-01-29')['code'], 'delivery_gap')
        self.academic['deliveries'][1]['start'] = '2027-06-01'
        self.assertEqual(self.owner('coaching', '2027-06-18')['code'], 'delivery_overlap')
        self.deliveries[0].local_tutor = None; self.deliveries[0].save(update_fields=['local_tutor'])
        data = self.build()
        item = next(r for r in data['requirements'] if r['id']=='coaching:2027-02')
        provider = Mock(); provider.available.return_value = True
        slots = options(item, [], [], {}, provider=provider, now=NOW)
        self.assertFalse(any(slot['verified'] or slot['bookable'] for day in slots.values() for slot in day))
        provider.available.assert_not_called()
        self.deliveries[0].local_tutor = self.first; self.deliveries[0].save(update_fields=['local_tutor'])
        self.first.status = 'Inactive'; self.first.save(update_fields=['status'])
        self.assertEqual(self.owner('progress', '2027-03-05')['code'], 'staff_ineligible')
        self.first.status = 'Active'; self.first.access = 'curriculum'; self.first.save(update_fields=['status','access'])
        self.assertEqual(self.owner('progress', '2027-03-05')['code'], 'staff_ineligible')

    def test_marketing_uses_real_membership_not_reference_group_or_global_coach(self):
        self.academic['confirmedProgrammeId'] = 'ME_L4'
        other = CatalogGroup.objects.create(cohort=self.group.cohort, name='Actually assigned', local_skills_coach=self.first)
        self.academic['coach'] = {'name': 'Legacy default', 'email': 'default@example.invalid'}
        self.academic['learnerGroup'] = ''
        self.assertEqual(self.owner('coaching', '2027-02-25')['code'], 'group_unresolved')
        LearnerProfile.objects.create(enrolment_id=self.learner.pk, full_name='Synthetic learner', email='learner@example.invalid',
                                      lifecycle_status='Onboarding', group_id=str(other.pk), cohort_id=str(other.cohort_id))
        # A Tutor who is not an Admin cannot become a Skills Coach by inference.
        self.assertEqual(self.owner('coaching', '2027-02-25')['code'], 'staff_ineligible')
        other.local_skills_coach = self.coach; other.save(update_fields=['local_skills_coach'])
        self.assertEqual(self.owner('coaching', '2027-02-25')['groupId'], str(other.pk))

    def test_staff_change_revalidates_provisional_but_preserves_document_commitment(self):
        self.save(); calendar = LearningCalendar.objects.get(learner_id=self.learner.pk)
        old = {r.pk: deepcopy(r.metadata) for r in occurrences.rows(calendar)}
        TrainingPlanDocument.objects.create(learner_kind='apprenticeship', learner_id=self.learner.pk, otjh={})
        staff_assignments.assign(CatalogDelivery.objects.filter(pk=self.deliveries[0].pk), str(self.second.uuid), 0, 'admin')
        current = self.build()
        self.assertTrue(any(i['protected'] for i in current['ownershipIssues']))
        service.save('apprenticeship', self.learner.pk, {'action':'reconcile','revision':current['revision'],'contextKey':current['contextKey']}, 'review')
        self.assertEqual({r.pk: r.metadata for r in occurrences.rows(calendar)}, old)
        self.assertFalse(self.build()['reconciliationRequired'])

    def test_noncommitted_staff_change_requires_explicit_save_keeps_uuid_and_history(self):
        self.save(); calendar = LearningCalendar.objects.get(learner_id=self.learner.pk)
        old = {r.pk: deepcopy(r.metadata) for r in occurrences.rows(calendar)}
        staff_assignments.assign(CatalogDelivery.objects.filter(pk=self.deliveries[0].pk), str(self.second.uuid), 0, 'admin')
        current = self.build()
        self.assertEqual({r.pk: r.metadata for r in occurrences.rows(calendar)}, old)
        service.save('apprenticeship', self.learner.pk, {'action':'reconcile','revision':current['revision'],'contextKey':current['contextKey']}, 'review')
        rows = occurrences.rows(calendar)
        self.assertEqual({r.pk for r in rows}, set(old))
        self.assertTrue(all(r.metadata['ownership']['staffUuid']==str(self.second.uuid) for r in rows))
        self.assertEqual(LearningCalendarRevision.objects.filter(calendar=calendar).count(), 2)

    def test_shared_staff_resource_identity_and_scoped_assignment_queries(self):
        self.deliveries[1].local_tutor = self.first; self.deliveries[1].save(update_fields=['local_tutor'])
        self.save(); calendar = LearningCalendar.objects.get(learner_id=self.learner.pk)
        keys = {ownership.LocalStaffResources().resources(row) for row in occurrences.rows(calendar)}
        self.assertEqual(keys, {('staff:'+str(self.first.uuid),)})
        self.person(72999, 'Admin', 'tutor')
        with CaptureQueriesContext(connection) as captured:
            context = ownership.load(self.academic, 'apprenticeship', self.learner.pk)
        self.assertTrue(context['deliveries'])
        staff_reads = [q['sql'] for q in captured if 'FROM "enrolment"."Staff_users"' in q['sql']]
        self.assertEqual(len(staff_reads), 1)
        self.assertTrue(all('WHERE' in q and str(self.first.uuid).replace('-','') in q.replace('-','') for q in staff_reads))
        self.assertEqual(len(captured), 5)  # readiness 2, selected deliveries 1, staff 1, sign-in 1

    @override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True)
    @patch('personal_calendar.on_demand.fetch',return_value={'status':'ready','token':None})
    def test_default_reservation_rejects_unresolved_owner_atomically(self,_availability):
        self.deliveries[0].local_tutor = None; self.deliveries[0].save(update_fields=['local_tutor'])
        current = self.build()
        _availability.side_effect=self.signed_test_availability
        with self.assertRaises(reservations.ScheduleNeedsChanges):
            reservations.reserve('apprenticeship', self.learner.pk, {'requestId':str(uuid4()), 'revision':current['revision'],
                'contextKey':current['contextKey'], 'recurring':{'coaching':{'key':'last:4','time':'11:00'},'progress':{'key':'4','time':'13:00'}}}, 'learner')
        self.assertFalse(MeetingReservation.objects.exists())
        self.assertFalse(LearningCalendar.objects.exists())

    @override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True)
    @patch('personal_calendar.on_demand.fetch',return_value={'status':'ready','token':None})
    def test_active_lease_owner_is_frozen_even_when_feature_is_later_disabled(self,_availability):
        current = self.build()
        _availability.side_effect=self.signed_test_availability
        result = reservations.reserve('apprenticeship', self.learner.pk, {'requestId':str(uuid4()), 'revision':current['revision'],
            'contextKey':current['contextKey'], 'recurring':{'coaching':{'key':'last:4','time':'11:00'},'progress':{'key':'4','time':'13:00'}}}, 'learner')
        lease = MeetingReservation.objects.get(pk=result['id'])
        original = {r.pk: deepcopy(r.metadata['ownership']) for r in occurrences.rows(lease.calendar)}
        bindings = deepcopy(lease.resource_bindings)
        self.assertTrue(all(keys and keys[0].startswith('staff:') for keys in bindings.values()))
        staff_assignments.assign(CatalogDelivery.objects.filter(pk=self.deliveries[0].pk), str(self.second.uuid), 0, 'admin')
        with override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=False):
            current = self.build()
            self.assertTrue(any(i['protected'] for i in current['ownershipIssues']))
            service.save('apprenticeship', self.learner.pk, {'action':'reconcile','revision':current['revision'],'contextKey':current['contextKey']}, 'review')
        self.assertEqual({r.pk:r.metadata['ownership'] for r in occurrences.rows(lease.calendar)}, original)
        lease.refresh_from_db()
        self.assertEqual(lease.resource_bindings, bindings)
        self.assertEqual(lease.expires_at-lease.created_at, timedelta(hours=48))

    def signed_test_availability(self,current,kind,learner_id,actor,**kwargs):
        # This ownership-only TestCase uses no external transport. Its former
        # None-token shortcut is no longer a valid fresh-reservation preflight.
        from django.core import signing
        from .on_demand import SALT
        allowed={r['id']:{day:[v['time'] for v in slots] for day,slots in r['options'].items()} for r in current['requirements']}
        return {'status':'ready','token':signing.dumps({'kind':kind,'learner':learner_id,'actor':actor,
            'context':current['contextKey'],'checked':NOW.timestamp(),'allowed':allowed},salt=SALT,compress=True)}

    def test_same_staff_can_be_tutor_and_coach_without_role_or_resource_identity_collision(self):
        self.coach.access_extra = 'tutor'; self.coach.save(update_fields=['access_extra'])
        self.deliveries[0].local_tutor = self.coach; self.deliveries[0].save(update_fields=['local_tutor'])
        project = self.owner('coaching', '2027-02-26')
        self.academic['confirmedProgrammeId'] = 'MM_L6'
        marketing = self.owner('coaching', '2027-02-25')
        self.assertEqual(project['staffUuid'], marketing['staffUuid'])
        self.assertEqual((project['role'], marketing['role']), ('tutor', 'coach'))
