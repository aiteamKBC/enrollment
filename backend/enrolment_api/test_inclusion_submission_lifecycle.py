"""Isolated learner submission and later Inclusion status, with no external writes."""
import json
from datetime import datetime, timezone
from unittest.mock import patch

from django.test import Client, TestCase
from django.urls import resolve

from enrolment_api.models import ExtendedIlr
from enrolment_api.wizard_progress import PROGRESS_KEY
from learner_api.models import EnrolmentUser
from login.models import LoginAccount
from login.sessions import COOKIE_NAME, issue_session


REQUIRED_STEPS = (
    'introduction', 'before-you-begin', 'ilr-details', 'ilr',
    'programme-suitability', 'cv-job', 'plr', 'skills-radar',
    'your-modules', 'policies', 'contract-of-services',
    'initial-assessments', 'next-steps',
)


class InclusionSubmissionLifecycleTests(TestCase):
    databases = {'default', 'enrolment'}

    def setUp(self):
        self.learner = EnrolmentUser.objects.create(
            username='Isolated Inclusion learner', email='inclusion-lifecycle@example.test',
            learner_type='apprenticeship', programme_status='Onboarding',
            onboarding_status='Not started', status='FullUser',
        )
        self.ilr = ExtendedIlr.objects.create(
            learner_kind='apprenticeship', learner_id=self.learner.pk,
            answers={}, wizard_draft={}, completed=True, learner_signed=True,
        )
        account = LoginAccount.objects.create(
            subject_type='learner', subject_id=self.learner.pk,
            email=self.learner.email, display_name=self.learner.username,
            role='learner', password_hash='', is_active=True,
        )
        token, _session, _ = issue_session(account, user_agent='isolated-lifecycle-test')
        self.client = Client(SERVER_NAME='testserver')
        self.client.cookies[COOKIE_NAME] = token
        self.summary_url = f'/learner_api/learner-summary/apprenticeship/{self.learner.pk}/'
        self.board_url = f'/learner_api/enrolment-users/{self.learner.pk}/'
        self.inclusion_url = f'/enrolment_api/wizard/apprenticeship/{self.learner.pk}/inclusion/'

    def summary_status(self):
        response = self.client.get(self.summary_url)
        self.assertEqual(response.status_code, 200, response.content[:300])
        return response.json()['onboardingStatus']

    def board_status(self):
        response = self.client.get(self.board_url)
        self.assertEqual(response.status_code, 200, response.content[:300])
        return response.json()['programme']['onboardingStatus']

    def test_required_steps_submit_without_inclusion_then_complete_it_later(self):
        self.assertEqual(resolve(self.summary_url).url_name, 'learner-summary')
        with patch('learner_api.apprenticeship_agreement._group_dates', return_value=(None, None, None)), \
             patch('learner_api.learner_detail.access_gate', return_value={'blocked': False}), \
             patch('learner_api.learner_detail.learning_access', return_value={'blocked': False}), \
             patch('learner_api.learner_detail.student_activity_available', return_value=False), \
             patch('learner_api.learning_plan.promote_learner_if_ready', return_value=False), \
             patch('learner_api.views.advance_learner'), \
             patch('personal_calendar.reservations.progression_error', return_value=None), \
             patch('programme_suitability.completion.submission_error', return_value=None), \
             patch('programme_suitability.enrolment_catalogue.enabled', return_value=False), \
             patch('programme_suitability.wizard_finish.assign_home_modules', return_value=self.learner), \
             patch('enrolment_api.wizard_progress.effective_layout', return_value=(1, {'steps': [
                 {'slug': slug} for slug in (*REQUIRED_STEPS[:9], 'inclusion', *REQUIRED_STEPS[9:])
             ]})):
            self.assertEqual(self.summary_status(), 'Not started')
            self.assertEqual(self.board_status(), 'Not started')

            for slug in REQUIRED_STEPS:
                response = self.client.post(
                    f'/enrolment_api/wizard/apprenticeship/{self.learner.pk}/complete-step/',
                    data=json.dumps({'step': slug}), content_type='application/json',
                )
                self.assertEqual(response.status_code, 200, (slug, response.content[:300]))
            self.ilr.refresh_from_db()
            self.assertEqual(set(self.ilr.wizard_draft[PROGRESS_KEY]), set(REQUIRED_STEPS))
            self.assertNotIn('inclusion', self.ilr.wizard_draft[PROGRESS_KEY])

            with patch('enrolment_api.wizard_inclusion.response_summary', return_value=(False, None)):
                before = self.client.get(self.inclusion_url)
            self.assertEqual(before.status_code, 200, before.content[:300])
            self.assertFalse(before.json()['completed'])

            submission = self.client.patch(
                self.board_url,
                data=json.dumps({'onboardingStatus': 'Submitted', 'assignHomeCohortModules': True}),
                content_type='application/json',
            )
            self.assertEqual(submission.status_code, 200, submission.content[:300])
            self.learner.refresh_from_db()
            self.assertEqual(self.learner.onboarding_status, 'Submitted')
            self.assertEqual(self.summary_status(), 'Submitted')
            self.assertEqual(self.board_status(), 'Submitted')

            responded_at = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
            with patch('enrolment_api.wizard_inclusion.response_summary', return_value=(True, responded_at)):
                after = self.client.get(self.inclusion_url)
            self.assertEqual(after.status_code, 200, after.content[:300])
            self.assertEqual(after.json(), {
                'applicable': True, 'completed': True,
                'respondedAt': responded_at.isoformat(),
            })
            # Returning through the wizard can save a step receipt after the
            # external response arrives. That write must leave submission alone.
            inclusion_next = self.client.post(
                f'/enrolment_api/wizard/apprenticeship/{self.learner.pk}/complete-step/',
                data=json.dumps({'step': 'inclusion'}), content_type='application/json',
            )
            self.assertEqual(inclusion_next.status_code, 200, inclusion_next.content[:300])
            self.learner.refresh_from_db()
            self.ilr.refresh_from_db()
            self.assertEqual(self.learner.onboarding_status, 'Submitted')
            self.assertEqual(self.summary_status(), 'Submitted')
            self.assertEqual(self.board_status(), 'Submitted')
            self.assertEqual(set(self.ilr.wizard_draft[PROGRESS_KEY]) - {'inclusion'}, set(REQUIRED_STEPS))
