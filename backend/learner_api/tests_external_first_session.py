"""Microsoft Bookings identity and persistence; all Graph calls are simulated."""
import inspect
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from django.test import RequestFactory, SimpleTestCase, TestCase

from . import calendar, external_first_session as booking
from .coach_assignment_state import set_assignment
from .models import EnrolmentUser, StaffUser
from programme_suitability.models import (CoachDirectoryConfiguration, ExternalFirstSessionBooking,
                                          LearnerCoachAssignment)
from programme_suitability.programme_dates import external_booking_status


BUSINESS = 'Firstlearningsession@kentbusinesscollege.com'
URL = ('https://bookings.cloud.microsoft/book/' + BUSINESS +
       '/s/ZKxvPiDF_kWX9yEePTTSgg2?ismsaljsauthenabled')
SERVICE = {'id': 'service-gamal', 'webUrl': 'https://outlook.office.com/book/' + BUSINESS +
           '/s/ZKxvPiDF_kWX9yEePTTSgg2', 'staffMemberIds': ['staff-gamal']}
STAFF = {'id': 'staff-gamal', 'emailAddress': 'Gamal.Ahmed@kentbusinesscollege.com'}


class ExternalBookingEvidenceTests(SimpleTestCase):
    def test_supplied_service_has_only_the_expected_staff_member(self):
        with patch.object(booking, 'microsoft_graph_request', side_effect=[
            {'value': [SERVICE]}, {'value': [STAFF]},
        ]):
            self.assertEqual(booking._service_identity(URL, STAFF['emailAddress']),
                             (BUSINESS, 'service-gamal', 'staff-gamal'))

    def test_service_with_another_staff_member_is_refused(self):
        with patch.object(booking, 'microsoft_graph_request', side_effect=[
            {'value': [{**SERVICE, 'staffMemberIds': ['staff-gamal', 'staff-other']}]},
        ]):
            with self.assertRaisesMessage(ValueError, 'one Skills Coach'):
                booking._service_identity(URL, STAFF['emailAddress'])

    def test_appointment_requires_exact_service_staff_and_learner_email(self):
        now = datetime.now(timezone.utc)
        base = {'id': 'appointment-1', 'serviceId': 'service-gamal',
                'staffMemberIds': ['staff-gamal'], 'customerEmailAddress': 'learner@example.test',
                'customerName': 'Example Learner', 'createdDateTime': now.isoformat(),
                'start': {'dateTime': (now + timedelta(days=1)).isoformat(), 'timeZone': 'UTC'}}
        with patch.object(booking, '_graph_pages', return_value=[
            base, {**base, 'id': 'wrong-staff', 'staffMemberIds': ['staff-other']},
            {**base, 'id': 'wrong-service', 'serviceId': 'service-other'},
            {**base, 'id': 'wrong-learner', 'customerEmailAddress': 'other@example.test'},
        ]):
            found = booking._matching_appointments(BUSINESS, 'service-gamal', 'staff-gamal',
                                                   'LEARNER@example.test', 'Example Learner',
                                                   earliest_created_at=now - timedelta(minutes=1))
        self.assertEqual([item['id'] for item in found], ['appointment-1'])

    def test_same_email_with_different_customer_name_is_not_a_verified_match(self):
        now = datetime.now(timezone.utc)
        with patch.object(booking, '_graph_pages', return_value=[{
            'id': 'another-person', 'serviceId': 'service-gamal',
            'staffMemberIds': ['staff-gamal'], 'customerEmailAddress': 'learner@example.test',
            'customerName': 'Another Person', 'createdDateTime': now.isoformat(),
            'start': {'dateTime': (now + timedelta(days=1)).isoformat(), 'timeZone': 'UTC'}}]):
            self.assertEqual(booking._matching_appointments(
                BUSINESS, 'service-gamal', 'staff-gamal', 'learner@example.test', 'Example Learner',
                earliest_created_at=now - timedelta(minutes=1)), [])

    def test_pinned_appointment_is_retrieved_by_id_and_rechecks_identity(self):
        appointment = {'id': 'saved-id', 'serviceId': 'service-gamal',
                       'staffMemberIds': ['staff-gamal'], 'customerEmailAddress': 'learner@example.test'}
        with patch.object(booking, 'microsoft_graph_request', return_value=appointment) as graph:
            self.assertEqual(booking._matching_appointments(BUSINESS, 'service-gamal', 'staff-gamal',
                'learner@example.test', pinned_id='saved-id'), [appointment])
        self.assertIn('/appointments/saved-id', graph.call_args.args[1])
        with patch.object(booking, 'microsoft_graph_request', return_value={**appointment,
                'customerEmailAddress': ''}):
            self.assertEqual(booking._matching_appointments(BUSINESS, 'service-gamal', 'staff-gamal',
                'learner@example.test', pinned_id='saved-id'), [])

    def test_new_discovery_rejects_historical_or_missing_creation_time(self):
        now = datetime.now(timezone.utc)
        base = {'id': 'old', 'serviceId': 'service-gamal', 'staffMemberIds': ['staff-gamal'],
                'customerEmailAddress': 'learner@example.test', 'customerName': 'Example Learner',
                'start': {'dateTime': (now + timedelta(days=1)).isoformat(), 'timeZone': 'UTC'}}
        with patch.object(booking, '_graph_pages', return_value=[
            {**base, 'createdDateTime': (now - timedelta(days=10)).isoformat()},
            {**base, 'id': 'missing-created'},
            {**base, 'id': 'new', 'createdDateTime': now.isoformat()},
        ]):
            found = booking._matching_appointments(BUSINESS, 'service-gamal', 'staff-gamal',
                'learner@example.test', 'Example Learner', earliest_created_at=now - timedelta(minutes=1))
        self.assertEqual([item['id'] for item in found], ['new'])

    def test_provider_time_is_normalised_to_utc(self):
        self.assertEqual(booking._appointment_time(
            {'dateTime': '2027-02-10T10:00:00', 'timeZone': 'GMT Standard Time'}),
            datetime(2027, 2, 10, 10, tzinfo=timezone.utc))


class ExternalBookingPersistenceTests(TestCase):
    databases = {'default', 'enrolment'}

    def setUp(self):
        self.factory = RequestFactory()
        self.staff = StaffUser.objects.create(
            id=7769, username='Gamal Ahmed', email='gamal.ahmed@kentbusinesscollege.com',
            access='super-admin', access_extra='coach', status='Active')
        self.learner = EnrolmentUser.all_learners.create(
            id=771631, username='Example Learner', email='learner@example.test',
            learner_type='apprenticeship', onboarding_status='Submitted',
            programme_status='Onboarding')
        CoachDirectoryConfiguration.objects.create(directory_id=13, staff=self.staff)

    def action(self, value):
        request = self.factory.post('/external-first-session/',
                                    data=json.dumps({'action': value}), content_type='application/json',
                                    HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        with patch.object(booking, 'external_first_session', return_value=(self.staff, URL)):
            response = inspect.unwrap(booking.external_first_session_action)(
                request, 'apprenticeship', self.learner.pk)
        return response, json.loads(response.content)

    def test_begin_is_idempotent_and_does_not_claim_confirmation(self):
        first = self.action('begin')
        second = self.action('begin')
        self.assertEqual((first[0].status_code, second[0].status_code), (200, 200))
        self.assertEqual((first[1]['status'], second[1]['status']), ('pending', 'pending'))
        self.assertEqual(ExternalFirstSessionBooking.objects.filter(learner_id=self.learner.pk).count(), 1)

    def test_ambiguous_match_requires_review_and_graph_outage_preserves_status(self):
        self.action('begin')
        same = {'id': 'booking-1', 'start': {'dateTime': '2027-02-10T10:00:00Z', 'timeZone': 'UTC'},
                'end': {'dateTime': '2027-02-10T10:30:00Z', 'timeZone': 'UTC'}}
        with patch.object(booking, '_service_identity', return_value=(BUSINESS, 'service-gamal', 'staff-gamal')), \
             patch.object(booking, '_matching_appointments', return_value=[same, {**same, 'id': 'booking-2'}]):
            response, state = self.action('verify')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(state['status'], 'review_required')
        self.assertIsNone(state['appointmentId'])
        with patch.object(booking, '_service_identity', side_effect=RuntimeError('Graph unavailable')):
            response, _ = self.action('verify')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(ExternalFirstSessionBooking.objects.get(learner_id=self.learner.pk).status,
                         'review_required')

    def test_opening_link_is_pending_then_matching_graph_appointment_confirms(self):
        opened, state = self.action('begin')
        self.assertEqual(opened.status_code, 200)
        self.assertEqual(state['status'], 'pending')
        self.assertIsNone(state['provisionalStartDate'])
        appointment = {'id': 'booking-1', 'start': {'dateTime': '2027-02-10T10:00:00Z', 'timeZone': 'UTC'},
                       'end': {'dateTime': '2027-02-10T11:00:00Z', 'timeZone': 'UTC'},
                       'joinWebUrl': 'https://teams.microsoft.com/example'}
        with patch.object(booking, '_service_identity', return_value=(BUSINESS, 'service-gamal', 'staff-gamal')), \
             patch.object(booking, '_matching_appointments', return_value=[appointment]):
            verified, state = self.action('verify')
        self.assertEqual(verified.status_code, 200)
        self.assertEqual(state['status'], 'confirmed')
        self.assertEqual(state['provisionalStartDate'], '2027-02-10')
        self.assertEqual(state['durationMinutes'], 60)
        self.assertEqual(state['appointmentId'], 'booking-1')
        saved = ExternalFirstSessionBooking.objects.get(learner_id=self.learner.pk)
        self.assertEqual(saved.appointment_id, 'booking-1')
        self.assertEqual(saved.staff_id, self.staff.uuid)
        self.assertEqual([item['status'] for item in saved.history], ['pending', 'confirmed'])
        admin = external_booking_status(self.learner.pk)
        self.assertEqual(admin['externalBooking']['skillsCoach'], 'Gamal Ahmed')
        self.assertEqual(admin['externalBooking']['durationMinutes'], 60)
        self.assertEqual(admin['externalBooking']['meetingLink'], 'https://teams.microsoft.com/example')
        self.learner.refresh_from_db()
        self.assertEqual(self.learner.programme_status, 'Onboarding')
        self.assertFalse(self.learner.learner_start_date)
        self.assertFalse(self.learner.group)
        events = Mock()
        events.filter.return_value.exclude.return_value.order_by.return_value.first.return_value = None
        with patch.object(calendar.CoachCalendarEvent, 'objects', events), \
             patch.object(calendar, 'external_first_session', return_value=(self.staff, URL)), \
             patch.object(calendar, '_first_session_owner', return_value=('', '', None, 'Internal disabled')), \
             patch.object(calendar, '_case_owner_contact', return_value=('', '')):
            result = inspect.unwrap(calendar.learner_first_session)(
                self.factory.get('/first-session/'), 'apprenticeship', self.learner.pk)
            with patch('programme_suitability.programme_dates.current',
                       return_value={'confirmed': True, 'startDate': '2027-02-09'}):
                changed_date = inspect.unwrap(calendar.learner_first_session)(
                    self.factory.get('/first-session/'), 'apprenticeship', self.learner.pk)
            with patch('programme_suitability.programme_dates.current',
                       return_value={'confirmed': True, 'startDate': '2027-02-10'}):
                approved_date = inspect.unwrap(calendar.learner_first_session)(
                    self.factory.get('/first-session/'), 'apprenticeship', self.learner.pk)
        visible = json.loads(result.content)
        self.assertTrue(visible['booked'])
        self.assertEqual(visible['bookingStatus'], 'confirmed')
        self.assertEqual(visible['provisionalStartDate'], '2027-02-10')
        self.assertEqual(visible['skillsCoach']['name'], 'Gamal Ahmed')
        self.assertEqual(visible['learnerIdentity'], {
            'id': self.learner.pk, 'name': 'Example Learner', 'email': 'learner@example.test'})
        self.assertEqual(visible['adminStartDateApproval'], 'pending')
        self.assertEqual(visible['externalAppointment']['displayStatus'], 'Booking confirmed')
        self.assertEqual(json.loads(changed_date.content)['adminStartDateApproval'], 'pending')
        self.assertEqual(json.loads(approved_date.content)['adminStartDateApproval'], 'approved')

    def test_unsubmitted_learner_cannot_create_pending_evidence(self):
        self.learner.onboarding_status = 'Not started'
        self.learner.save(update_fields=['onboarding_status'])
        response, _ = self.action('begin')
        self.assertEqual(response.status_code, 409)
        self.assertFalse(ExternalFirstSessionBooking.objects.filter(learner_id=self.learner.pk).exists())

    def test_missing_saved_learner_identity_cannot_be_verified_by_email_only(self):
        self.learner.username = ''
        self.learner.save(update_fields=['username'])
        response, _ = self.action('verify')
        self.assertEqual(response.status_code, 409)
        self.assertFalse(ExternalFirstSessionBooking.objects.filter(learner_id=self.learner.pk).exists())

    def test_missing_email_cannot_be_verified_by_name_only(self):
        self.learner.email = ''
        self.learner.save(update_fields=['email'])
        response, _ = self.action('verify')
        self.assertEqual(response.status_code, 409)
        self.assertFalse(ExternalFirstSessionBooking.objects.filter(learner_id=self.learner.pk).exists())

    def test_delayed_graph_result_and_repeated_refresh_do_not_duplicate_evidence(self):
        self.action('begin')
        start_at = datetime.now(timezone.utc) + timedelta(days=30)
        appointment = {'id': 'booking-1', 'serviceId': 'service-gamal',
            'staffMemberIds': ['staff-gamal'], 'customerEmailAddress': 'learner@example.test',
            'customerName': 'Example Learner', 'createdDateTime': datetime.now(timezone.utc).isoformat(),
            'start': {'dateTime': start_at.isoformat(), 'timeZone': 'UTC'},
            'end': {'dateTime': (start_at + timedelta(hours=1)).isoformat(), 'timeZone': 'UTC'}}
        with patch.object(booking, '_service_identity', return_value=(BUSINESS, 'service-gamal', 'staff-gamal')), \
             patch.object(booking, '_graph_pages', side_effect=[[], [appointment]]):
            self.assertEqual(self.action('verify')[1]['displayStatus'], 'Needs verification')
            self.assertEqual(self.action('verify')[1]['status'], 'confirmed')
        with patch.object(booking, '_service_identity', return_value=(BUSINESS, 'service-gamal', 'staff-gamal')), \
             patch.object(booking, 'microsoft_graph_request', return_value=appointment):
            self.assertEqual(self.action('verify')[1]['appointmentId'], 'booking-1')
        record = ExternalFirstSessionBooking.objects.get(learner_id=self.learner.pk)
        self.assertEqual(ExternalFirstSessionBooking.objects.filter(learner_id=self.learner.pk).count(), 1)
        self.assertEqual([entry['status'] for entry in record.history], ['pending', 'confirmed'])
        self.assertEqual(record.history[-1]['createdAt'], appointment['createdDateTime'])

    def test_reschedule_updates_provisional_date_and_disappearance_needs_review(self):
        self.action('begin')
        first = {'id': 'booking-1',
                 'startDateTime': {'dateTime': '2027-02-10T10:00:00Z', 'timeZone': 'UTC'},
                 'endDateTime': {'dateTime': '2027-02-10T11:00:00Z', 'timeZone': 'UTC'}}
        with patch.object(booking, '_service_identity', return_value=(BUSINESS, 'service-gamal', 'staff-gamal')), \
             patch.object(booking, '_matching_appointments', return_value=[first]):
            self.assertEqual(self.action('verify')[1]['status'], 'confirmed')
        later = {**first,
                 'startDateTime': {'dateTime': '2027-02-12T09:00:00Z', 'timeZone': 'UTC'},
                 'endDateTime': {'dateTime': '2027-02-12T10:00:00Z', 'timeZone': 'UTC'}}
        with patch.object(booking, '_service_identity', return_value=(BUSINESS, 'service-gamal', 'staff-gamal')), \
             patch.object(booking, '_matching_appointments', return_value=[later]):
            state = self.action('verify')[1]
        self.assertEqual((state['status'], state['provisionalStartDate'], state['displayStatus']),
                         ('confirmed', '2027-02-12', 'Rescheduled'))
        with patch.object(booking, '_service_identity', return_value=(BUSINESS, 'service-gamal', 'staff-gamal')), \
             patch.object(booking, '_matching_appointments', return_value=[]):
            state = self.action('verify')[1]
        self.assertEqual((state['status'], state['provisionalStartDate']), ('review_required', None))
        saved = ExternalFirstSessionBooking.objects.get(learner_id=self.learner.pk)
        self.assertEqual([item['status'] for item in saved.history],
                         ['pending', 'confirmed', 'confirmed', 'review_required'])
        self.learner.refresh_from_db()
        self.assertFalse(self.learner.learner_start_date)

    def test_confirmed_appointment_id_never_switches_to_another_email_match(self):
        self.action('begin')
        first = {'id': 'booking-1', 'start': {'dateTime': '2027-02-10T10:00:00Z', 'timeZone': 'UTC'},
                 'end': {'dateTime': '2027-02-10T10:30:00Z', 'timeZone': 'UTC'}}
        with patch.object(booking, '_service_identity', return_value=(BUSINESS, 'service-gamal', 'staff-gamal')), \
             patch.object(booking, '_matching_appointments', return_value=[first]):
            self.assertEqual(self.action('verify')[1]['appointmentId'], 'booking-1')
        another = {**first, 'id': 'booking-2'}
        with patch.object(booking, '_service_identity', return_value=(BUSINESS, 'service-gamal', 'staff-gamal')), \
             patch.object(booking, '_matching_appointments', return_value=[first, another]):
            self.assertEqual(self.action('verify')[1]['status'], 'confirmed')
        with patch.object(booking, '_service_identity', return_value=(BUSINESS, 'service-gamal', 'staff-gamal')), \
             patch.object(booking, '_matching_appointments', return_value=[another]):
            self.assertEqual(self.action('verify')[1]['status'], 'review_required')
        self.assertEqual(ExternalFirstSessionBooking.objects.get(learner_id=self.learner.pk).appointment_id,
                         'booking-1')

    def test_later_coach_override_keeps_confirmed_bookings_original_staff(self):
        replacement = StaffUser.objects.create(
            id=7770, username='Replacement Coach', email='replacement@example.test',
            access='coach', status='Active')
        with patch('learner_api.skills_coach_eligibility.active_staff_ids',
                   return_value={self.staff.pk, replacement.pk}):
            set_assignment(self.learner.pk, mode='individual', staff_uuid=str(self.staff.uuid),
                           using='default')
            ExternalFirstSessionBooking.objects.create(
                learner_id=self.learner.pk, staff=self.staff, directory_id=13,
                business_id=BUSINESS, service_id='service-gamal',
                booking_staff_id='staff-gamal', appointment_id='booking-1',
                status='confirmed', start_at=datetime(2027, 2, 10, 10, tzinfo=timezone.utc))
            set_assignment(self.learner.pk, mode='individual', staff_uuid=str(replacement.uuid),
                           using='default')
        state = LearnerCoachAssignment.objects.get(learner_id=self.learner.pk)
        booking_record = ExternalFirstSessionBooking.objects.get(learner_id=self.learner.pk)
        self.assertEqual((state.staff_id, state.booking_review_required), (replacement.uuid, True))
        self.assertEqual(booking_record.staff_id, self.staff.uuid)
