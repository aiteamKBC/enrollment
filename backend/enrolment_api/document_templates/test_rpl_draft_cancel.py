"""Cancel/reprepare RPL using synthetic data in isolated SQLite only."""
import copy
import json
import os
from types import SimpleNamespace
from unittest.mock import patch

from django.db import connection, DatabaseError
from django.test import TestCase

from enrolment_api.models import WizardPlrRecord
from learner_api import review_form
from learner_api.models import EnrolmentReview
from . import service, test_rpl_wizard_radar as radar_fixtures
from .models import IssuedTemplate
from .registry import REVIEW_KEYS


class RplDraftCancelTests(TestCase):
    databases = {'default', 'enrolment'}
    issue = radar_fixtures.RplWizardRadarTests.issue
    review = radar_fixtures.RplWizardRadarTests.review
    set_answers = radar_fixtures.RplWizardRadarTests.set_answers

    def setUp(self):
        radar_fixtures.RplWizardRadarTests.setUp(self)
        # Reproduce PostgreSQL's immutable binding rule, which normal SQLite
        # fixtures do not enforce. Never alter production triggers or schema.
        with connection.cursor() as cursor:
            cursor.execute('''CREATE TRIGGER enrolment.rpl_test_binding_immutable
                BEFORE UPDATE ON Document_Template_Issues
                WHEN NEW.template_snapshot <> OLD.template_snapshot OR NEW.field_values <> OLD.field_values
                BEGIN SELECT RAISE(ABORT, 'Issued template identity and content are immutable'); END''')

    def action(self, action='cancel-draft', person=None, event_key=None, review_type='workspace', role='admin', initial=False):
        person = person or self.people[0]
        request = self.factory.post('/', json.dumps({'type': review_type, 'action': action,
            'eventKey': event_key or f'review:apprenticeship:{person.pk}:workspace'}), content_type='application/json',
            **({'HTTP_X_DOCUMENT_ISSUE_MODE': 'initial'} if initial else {}))
        request._dont_enforce_csrf_checks = True
        request.login_account = SimpleNamespace(role=role, is_active=True, subject_id=person.pk)
        with patch.dict(os.environ, {'LEARNER_API_REQUIRE_AUTH': '1'}), \
                patch('login.permissions.authenticate_request', return_value=request.login_account):
            return review_form.issue_onboarding_review(request, kind='apprenticeship', pk=person.pk)

    def test_cancel_preserves_answers_snapshots_and_other_learners_then_prepares_fresh_wizard_data(self):
        for person in self.people:
            self.assertEqual(self.issue(person, initial=True).status_code, 201)
        draft = self.review()
        draft.form_answers = {'comments': {'comment': 'Retain old notes'}, 'plr': {'highest': '3'}}
        draft.section_status = {'comments': True}
        draft.save()
        before = EnrolmentReview.objects.filter(pk=draft.pk).values().get()
        binding = service.binding_for(REVIEW_KEYS['workspace'], draft)
        snapshot = copy.deepcopy(binding.template_snapshot)
        other = EnrolmentReview.objects.filter(pk=self.review(self.people[1]).pk).values().get()
        self.assertEqual(self.action(initial=True).status_code, 200)
        cancelled = EnrolmentReview.objects.filter(pk=draft.pk).values().get()
        self.assertEqual(cancelled['status'], EnrolmentReview.STATUS_CANCELLED)
        self.assertIsNotNone(cancelled['cancelled_at'])
        for key, value in before.items():
            if key not in ('status', 'cancelled_at', 'updated_at'):
                self.assertEqual(cancelled[key], value)
        self.assertEqual(EnrolmentReview.objects.filter(pk=other['id']).values().get(), other)
        binding.refresh_from_db(); self.assertEqual(binding.template_snapshot, snapshot)
        self.assertNotIn('workspace', review_form._current_reviews(self.people[0].pk))
        self.assertFalse(next(s for s in review_form.onboarding_review_slots(self.people[0].pk) if s['type'] == 'workspace')['draft'])

        WizardPlrRecord.objects.filter(learner_id=self.people[0].pk).update(subject='Fresh Alpha')
        self.set_answers(self.people[0], 'expert', 'Fresh wizard assessment')
        self.assertEqual(self.issue(initial=True).status_code, 201)
        fresh = review_form._current_reviews(self.people[0].pk)['workspace']
        self.assertNotEqual(fresh.pk, draft.pk)
        self.assertNotEqual(fresh.event_key, draft.event_key)
        form = review_form._serialize_form(fresh, self.people[0], None)
        self.assertEqual(form['answers'], {})
        self.assertFalse(form['completed'])
        self.assertEqual(form['plrRecords'][0]['subject'], 'Fresh Alpha')
        self.assertEqual(form['skillsRadar']['items'][0]['score'], 7)
        self.assertNotEqual(form['plrRecords'][0]['subject'], 'Synthetic Beta')
        self.assertEqual(IssuedTemplate.objects.count(), 3)
        # Duplicate prepare and old Cancel retries must leave the fresh row intact.
        self.assertEqual(self.issue(initial=True).status_code, 201)
        self.assertEqual(self.action().status_code, 200)
        self.assertEqual(review_form._current_reviews(self.people[0].pk)['workspace'].pk, fresh.pk)
        self.assertEqual(IssuedTemplate.objects.count(), 3)
        self.assertEqual(self.action(action='finalize', initial=True).status_code, 409)
        # Reviewed copy stays immutable when final Issue makes it visible to the learner.
        fresh.form_completed = True; fresh.save()
        response = self.action(action='finalize', event_key=fresh.event_key, initial=True)
        self.assertEqual(response.status_code, 200, response.content)
        fresh.refresh_from_db(); self.assertEqual(fresh.status, EnrolmentReview.STATUS_ISSUED)
        binding.refresh_from_db(); self.assertEqual(binding.template_snapshot, snapshot)

    def test_completed_but_unissued_draft_can_be_cancelled(self):
        self.assertEqual(self.issue().status_code, 201)
        draft = self.review(); draft.form_completed = True; draft.save()
        self.assertEqual(self.action().status_code, 200)
        draft.refresh_from_db(); self.assertTrue(draft.form_completed)
        self.assertEqual(draft.status, EnrolmentReview.STATUS_CANCELLED)

    def test_issued_completed_signed_or_frozen_documents_are_never_cancelled(self):
        self.assertEqual(self.issue().status_code, 201)
        draft = self.review()
        for changes in ({'status': EnrolmentReview.STATUS_ISSUED}, {'status': EnrolmentReview.STATUS_COMPLETED},
                        {'learner_signature': 'signed'}, {'admin_signature': 'signed'}, {'employer_signature': 'signed'}):
            with self.subTest(changes=changes):
                EnrolmentReview.objects.filter(pk=draft.pk).update(**changes)
                self.assertEqual(self.action().status_code, 409)
                EnrolmentReview.objects.filter(pk=draft.pk).update(status=EnrolmentReview.STATUS_BOOKED,
                    learner_signature='', admin_signature='', employer_signature='')
        binding = service.binding_for(REVIEW_KEYS['workspace'], draft)
        binding.review_snapshot = {'answers': {'comments': 'Historical'}}; binding.save()
        self.assertEqual(self.action().status_code, 409)
        binding.refresh_from_db(); self.assertEqual(binding.review_snapshot, {'answers': {'comments': 'Historical'}})

    def test_wrong_learner_review_type_and_removed_refresh_action_are_refused(self):
        self.assertEqual(self.issue().status_code, 201)
        self.assertEqual(self.action(person=self.people[1], event_key=self.review().event_key).status_code, 409)
        self.assertEqual(self.action(review_type='eligibility-review').status_code, 400)
        self.assertEqual(self.action(action='refresh-wizard').status_code, 400)
        self.assertEqual(self.review().status, EnrolmentReview.STATUS_BOOKED)

    def test_learner_cannot_cancel_even_their_own_draft(self):
        self.assertEqual(self.issue().status_code, 201)
        self.assertEqual(self.action(role='learner').status_code, 403)
        self.assertEqual(self.review().status, EnrolmentReview.STATUS_BOOKED)

    def test_cancelled_draft_links_cannot_be_reopened_or_saved(self):
        self.assertEqual(self.issue().status_code, 201)
        draft = self.review()
        self.assertEqual(self.action().status_code, 200)
        request = self.factory.patch('/', json.dumps({'answers': {'comments': {'comment': 'Stale tab'}}}), content_type='application/json')
        request.login_account = SimpleNamespace(role='admin')
        # Core view still performs lookup before merging any answers.
        import inspect
        response = inspect.unwrap(review_form.enrolment_review_form)(request, 'apprenticeship', self.people[0].pk, draft.event_key)
        self.assertEqual(response.status_code, 404)
        draft.refresh_from_db(); self.assertIsNone(draft.form_answers)
        self.assertEqual(draft.status, EnrolmentReview.STATUS_CANCELLED)

    def test_failed_cancel_rolls_back_without_disclosing_database_details(self):
        self.assertEqual(self.issue().status_code, 201)
        with patch.object(EnrolmentReview, 'save', side_effect=DatabaseError('private details')):
            response = self.action()
        self.assertEqual(response.status_code, 502)
        self.assertNotIn('private details', response.content.decode())
        self.assertEqual(self.review().status, EnrolmentReview.STATUS_BOOKED)

    def test_new_preparation_failure_does_not_revive_cancelled_data_or_create_partial_draft(self):
        self.assertEqual(self.issue().status_code, 201)
        self.assertEqual(self.action().status_code, 200)
        with patch.object(review_form, '_read_wizard_skills_radar', return_value={'skillsRadarLoadError': 'Unavailable'}):
            self.assertEqual(self.issue(initial=True).status_code, 409)
        self.assertEqual(EnrolmentReview.objects.count(), 1)
        self.assertEqual(IssuedTemplate.objects.count(), 1)
        self.assertNotIn('workspace', review_form._current_reviews(self.people[0].pk))
