import copy
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase, RequestFactory
from learner_api.models import EnrolmentUser
from .models import ExtendedIlr
from .wizard_progress import complete_wizard_step, preserve_progress, PROGRESS_KEY


class WizardProgressTests(TestCase):
    databases = {'default', 'enrolment'}

    def setUp(self):
        self.learner = EnrolmentUser(id=9701, username='Isolated progress verification', email='progress@example.test', programme_status='Onboarding')
        self.learner.save()
        self.row = ExtendedIlr.objects.create(learner_kind='apprenticeship', learner_id=self.learner.pk,
            answers={'signedEvidence': 'untouched'}, completed=True, learner_signed=True,
            wizard_draft={'skillsRadar': {'assessments': {'K1': {'level': 'mastery'}}}, 'programmeChangeRevision': 2})
        self.layout = patch('enrolment_api.wizard_progress.effective_layout', return_value=(21, {'steps': [
            {'slug': 'plr'}, {'slug': 'skills-radar'}, {'slug': 'hidden-step', 'hidden': True}, {'slug': 'custom-step'},
        ]}))
        self.layout.start(); self.addCleanup(self.layout.stop)

    def post(self, step='plr', role='learner', owner=None, **data):
        request = RequestFactory().post('/', json.dumps({'step': step, **data}), content_type='application/json')
        request.login_account = SimpleNamespace(is_active=True, role=role, subject_type='learner', subject_id=owner or self.learner.pk)
        return complete_wizard_step(request, kind='apprenticeship', learner_id=self.learner.pk)

    def test_confirmation_persists_only_metadata_without_changing_answers_or_signatures(self):
        before = copy.deepcopy(self.row.__dict__)
        response = self.post()
        self.assertEqual(response.status_code, 200, response.content)
        self.row.refresh_from_db()
        receipt = self.row.wizard_draft[PROGRESS_KEY]['plr']
        self.assertTrue(receipt['completedAt'])
        self.assertEqual(receipt['programmeChangeRevision'], 2)
        for key, value in before.items():
            if key not in {'_state', 'wizard_draft'}:
                self.assertEqual(getattr(self.row, key), value, key)
        self.assertEqual(preserve_progress(before['wizard_draft'], self.row.wizard_draft), self.row.wizard_draft)

    def test_repeated_next_is_idempotent_and_preserves_other_steps(self):
        first = json.loads(self.post().content)['progress']['plr']
        self.assertEqual(json.loads(self.post().content)['progress']['plr'], first)
        self.post('skills-radar')
        self.row.refresh_from_db()
        self.assertEqual(set(self.row.wizard_draft[PROGRESS_KEY]), {'plr', 'skills-radar'})
        self.assertEqual(self.row.wizard_draft[PROGRESS_KEY]['plr'], first)

    def test_forged_or_stale_ordinary_draft_cannot_create_or_remove_receipts(self):
        self.assertEqual(preserve_progress({PROGRESS_KEY: {'plr': True}, 'plr': {'uln': 'keep'}}, {}), {'plr': {'uln': 'keep'}})
        old = {PROGRESS_KEY: {'plr': {'completedAt': 'original'}}}
        self.assertEqual(preserve_progress({PROGRESS_KEY: {}, 'custom': {'answer': 'keep'}}, old), {**old, 'custom': {'answer': 'keep'}})

    def test_hidden_unknown_and_other_learner_cannot_be_confirmed(self):
        for step in ('hidden-step', 'unknown'):
            self.assertEqual(self.post(step).status_code, 400)
        self.assertEqual(self.post(owner=9999).status_code, 404)
        self.assertEqual(self.post(role='employer').status_code, 404)
        self.row.refresh_from_db()
        self.assertNotIn(PROGRESS_KEY, self.row.wizard_draft)

    def test_new_programme_generation_uses_new_receipt_without_changing_old_answers(self):
        self.post('skills-radar')
        self.row.refresh_from_db()
        self.row.wizard_draft['programmeChangeRevision'] = 3
        self.row.save()
        self.assertEqual(json.loads(self.post('skills-radar').content)['progress']['skills-radar']['programmeChangeRevision'], 3)

    def test_custom_steps_supported_and_staff_cannot_mark_learner_next(self):
        self.assertEqual(self.post('custom-step').status_code, 200)
        with patch('enrolment_api.auth._may_access', return_value=True):
            self.assertEqual(self.post(role='staff').status_code, 403)

    def test_existing_required_ilr_step_can_confirm_even_when_historical_layout_hid_it(self):
        with patch('enrolment_api.wizard_progress.effective_layout', return_value=(21, {'steps': [
            {'slug': 'ilr-details', 'hidden': True},
        ]})):
            self.assertEqual(self.post('ilr-details').status_code, 200)
        self.row.refresh_from_db()
        self.assertTrue(self.row.learner_signed)
        self.assertTrue(self.row.completed)
