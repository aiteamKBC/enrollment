"""Post-submission first-session rules, with no database or Graph writes."""
import inspect
import json
from contextlib import ExitStack
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import RequestFactory, SimpleTestCase

from . import calendar
from coach_api.models import CoachCalendarEvent


class FirstSessionJourneyTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.source = SimpleNamespace(
            pk=77, id=77, email='learner@example.test', username='Learner',
            learner_type='apprenticeship', onboarding_status='Submitted',
            programme_status='Onboarding', aptem_id=None,
            learner_start_date=None, learner_end_date=None,
        )
        manager = Mock()
        manager.filter.return_value.first.return_value = self.source
        self.model = SimpleNamespace(all_learners=manager)

    def first_session(self, owner, record=None):
        events = Mock()
        events.filter.return_value.exclude.return_value.order_by.return_value.first.return_value = record
        assessments = Mock()
        assessments.using.return_value.filter.return_value.values_list.return_value.first.return_value = None
        with patch.dict(calendar.SOURCE_MODELS, {'apprenticeship': self.model}), \
             patch.object(calendar.CoachCalendarEvent, 'objects', events), \
             patch('programme_suitability.models.Assessment.objects', assessments), \
             patch.object(calendar, '_first_session_owner', return_value=owner), \
             patch.object(calendar, 'external_first_session', return_value=(None, '')), \
             patch.object(calendar, '_serialize_event', return_value={'eventKey': 'first:77'}):
            view = inspect.unwrap(calendar.learner_first_session)
            response = view(self.factory.get('/first-session/'), 'apprenticeship', 77)
        return json.loads(response.content)

    def test_submitted_learner_with_ready_coach_can_book_before_group_or_signatures(self):
        result = self.first_session(('coach@example.test', 'Skills Coach', 9, ''))
        self.assertEqual((result['access'], result['canBook']), ('book', True))
        self.assertEqual(result['skillsCoach']['email'], 'coach@example.test')
        self.assertIsNone(result['provisionalStartDate'])

    def test_missing_coach_keeps_booking_unavailable_without_guessing_group_default(self):
        result = self.first_session(('', '', None, 'Assign an eligible Skills Coach.'))
        self.assertFalse(result['canBook'])
        self.assertEqual(result['bookingIssue'], 'Assign an eligible Skills Coach.')

    def test_only_verified_graph_booking_proposes_a_start_date(self):
        event = SimpleNamespace(scheduled_date=date(2027, 2, 10),
                                scheduled_time=None, sync_state=CoachCalendarEvent.SYNC_SYNCED)
        confirmed = self.first_session(('coach@example.test', 'Coach', 9, ''), event)
        self.assertEqual(confirmed['provisionalStartDate'], '2027-02-10')
        event.sync_state = CoachCalendarEvent.SYNC_FAILED
        pending = self.first_session(('coach@example.test', 'Coach', 9, ''), event)
        self.assertEqual(pending['bookingStatus'], 'awaiting-confirmation')
        self.assertIsNone(pending['provisionalStartDate'])

    def test_unsubmitted_booking_is_rejected_before_any_reservation(self):
        self.source.onboarding_status = 'Not started'
        identity = SimpleNamespace(kind='curriculum')
        with patch.dict(calendar.SOURCE_MODELS, {'apprenticeship': self.model}), \
             patch.object(calendar, '_calendar_profile', return_value=None), \
             patch.object(calendar, 'source_for_learner', return_value=identity), \
             patch.object(calendar, '_first_session_owner') as owner:
            request = self.factory.post('/book/', data=json.dumps({'sessionType': 'first-session'}),
                                        content_type='application/json')
            response = inspect.unwrap(calendar.learner_calendar_book)(request, 'apprenticeship', 77)
        self.assertEqual(response.status_code, 409)
        owner.assert_not_called()

    def test_appointment_does_not_write_confirmed_apprentice_start_date(self):
        event = SimpleNamespace(event_type='first-session')
        with patch.dict(calendar.SOURCE_MODELS, {'apprenticeship': self.model}), \
             patch('learner_api.learner_dates.save_enrolment_fields') as save:
            calendar._follow_first_session_start_date('apprenticeship', 77, event, date(2027, 2, 10))
        save.assert_not_called()

    def test_booking_uses_assigned_mailbox_and_mocked_graph_without_group(self):
        event = SimpleNamespace(pk=11, event_key='first:77', sync_state=CoachCalendarEvent.SYNC_SYNCED,
                                event_type='first-session', scheduled_date=date(2027, 2, 10))
        events = Mock()
        events.filter.return_value.exclude.return_value.exists.return_value = False
        events.filter.return_value.first.return_value = None
        reservation = Mock(return_value=(event, True))
        graph_sync = Mock(return_value=(event, '', True))
        request = self.factory.post('/book/', data=json.dumps({
            'sessionType': 'first-session', 'scheduledDate': '2027-02-10',
            'scheduledTime': '09:00', 'durationMinutes': 60,
        }), content_type='application/json')
        with ExitStack() as stack:
            stack.enter_context(patch.dict(calendar.SOURCE_MODELS, {'apprenticeship': self.model}))
            stack.enter_context(patch.object(calendar, '_calendar_profile', return_value=None))
            stack.enter_context(patch.object(calendar, 'source_for_learner',
                                             return_value=SimpleNamespace(kind='curriculum')))
            stack.enter_context(patch.object(calendar, '_first_session_owner',
                                             return_value=('coach@example.test', 'Skills Coach', 9, '')))
            stack.enter_context(patch.object(calendar.CoachCalendarEvent, 'objects', events))
            stack.enter_context(patch('learner_api.coach_availability.free_slots', return_value=['09:00']))
            stack.enter_context(patch('learner_api.calendar_connections.booking_conflicts', return_value=False))
            stack.enter_context(patch('coach_api.views.reserve_coach_calendar_booking', reservation))
            stack.enter_context(patch('coach_api.views.synchronize_reserved_calendar_event', graph_sync))
            stack.enter_context(patch('coach_api.views.build_booked_calendar_event', return_value={}))
            stack.enter_context(patch.object(calendar, '_serialize_event', return_value={'eventKey': 'first:77'}))
            stack.enter_context(patch.object(calendar, '_record_enrolment_review'))
            start_date = stack.enter_context(patch.object(calendar, '_follow_first_session_start_date'))
            response = inspect.unwrap(calendar.learner_calendar_book)(request, 'apprenticeship', 77)
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(reservation.call_args.kwargs['owner_email'], 'coach@example.test')
        self.assertEqual(reservation.call_args.kwargs['learner_id'], 77)
        graph_sync.assert_called_once()
        start_date.assert_called_once()
