"""Current supported ILR: corrected custom answers and file write protection."""
from contextlib import ExitStack, nullcontext
from copy import deepcopy
import json
import os
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, SimpleTestCase

from . import extended_ilr as api, ilr_field_policy as policy, wizard_custom_uploads as uploads
from .tests_ilr_finalisation import FinalisationEndpointTests, SNAPSHOT


class CurrentCustomAnswerTests(SimpleTestCase):
    def setUp(self):
        fixture = FinalisationEndpointTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.request = fixture.request
        self.snapshot = deepcopy({**SNAPSHOT, 'ilrCustom': {'review-note': 'original'}})
        self.original = deepcopy(self.snapshot)
        self.history = [{'actorId': '7', 'at': '2026-12-15T12:00:00Z', 'changes': {
            'custom.review-note': {'before': 'original', 'after': 'corrected'}}}]
        self.row = SimpleNamespace(answers={}, save=MagicMock(), wizard_draft={
            'custom': {'review-note': 'corrected'}, policy.HISTORY_KEY: deepcopy(self.history),
            policy.KEY: {'version': 1, 'fields': {'custom.review-note': {
                'source': 'administrator', 'valueHash': policy.fingerprint('corrected'), 'actorId': '7'}}}})
        learner = SimpleNamespace(username='Test Learner', programme_status='Onboarding')
        model = MagicMock()
        model.objects.filter.return_value.first.return_value = learner
        model.objects.select_for_update.return_value.get.return_value = learner
        stack = self.enterContext(ExitStack())
        stack.enter_context(patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '0'}))
        stack.enter_context(patch.dict(api.KINDS, {'apprenticeship': model}))
        stack.enter_context(patch.object(api.transaction, 'atomic', lambda **_: nullcontext()))
        stack.enter_context(patch.object(api, 'signed_snapshot', return_value=self.snapshot))
        stack.enter_context(patch.object(api, 'published_ilr_custom_keys', return_value={'review-note', 'optional-note'}))
        records = stack.enter_context(patch.object(api.ExtendedIlr.objects, 'filter'))
        records.return_value.first.return_value = self.row
        stack.enter_context(patch.object(api, 'project_draft'))
        stack.enter_context(patch.object(api, 'project_custom_fields'))
        stack.enter_context(patch.object(api, '_payload', side_effect=lambda row: {'meta': {}, 'draft': deepcopy(row.wizard_draft)}))
        self.finalised = stack.enter_context(patch.object(api.WizardIlrLearnerDetails.objects, 'filter'))

    def send(self, custom):
        return api.extended_ilr(self.request({'custom': custom}), kind='apprenticeship', learner_id=41)

    def test_unchanged_admin_correction_saves_without_false_conflict_or_new_signature(self):
        response = self.send({'review-note': 'corrected', 'another-step': 'permitted'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)['draft']['custom']['review-note'], 'corrected')
        self.assertEqual(self.row.wizard_draft['custom']['another-step'], 'permitted')
        self.assertEqual(self.row.wizard_draft[policy.HISTORY_KEY], self.history)
        self.assertEqual(self.snapshot, self.original)
        self.finalised.return_value.update.assert_not_called()

    def test_learner_cannot_overwrite_or_clear_the_corrected_answer(self):
        for value in ('original', 'forged', '', None):
            with self.subTest(value=value):
                self.assertEqual(self.send({'review-note': value}).status_code, 403)
        self.row.save.assert_not_called()
        self.assertEqual(self.row.wizard_draft['custom']['review-note'], 'corrected')
        self.assertEqual(self.snapshot, self.original)

    def test_current_optional_field_is_also_locked_after_finalisation(self):
        self.assertEqual(self.send({'optional-note': 'new answer'}).status_code, 403)
        self.row.save.assert_not_called()

    def test_all_current_custom_answer_shapes_are_readable_but_not_editable_after_finalisation(self):
        values = {'single': 'Text', 'multi': 'Long\nanswer', 'number': '2', 'dropdown': 'One',
                  'radio': 'One', 'checkbox': ['One'], 'upload': [{'id': 'fictional', 'filename': 'fictional.pdf'}]}
        self.row.wizard_draft['custom'] = deepcopy(values)
        with patch.object(api, 'published_ilr_custom_keys', return_value=set(values)):
            self.assertEqual(self.send(values).status_code, 200)
            for key in values:
                with self.subTest(field=key):
                    self.assertEqual(self.send({key: ''}).status_code, 403)
        self.assertEqual(self.row.wizard_draft['custom'], values)
        self.assertEqual(self.snapshot, self.original)


class CurrentIlrUploadTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.stack = self.enterContext(ExitStack())
        self.stack.enter_context(patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '0'}))
        self.stack.enter_context(patch.object(uploads, '_check_learner', return_value=None))
        self.stack.enter_context(patch.object(uploads, '_field', return_value=(('Wizard_Ilr_Learner_Details', 'Custom_file'), None)))
        self.stack.enter_context(patch.object(uploads, 'effective_layout', return_value=(1, {'steps': [{
            'slug': 'ilr-details', 'items': [{'key': 'evidence', 'builtin': False, 'type': 'upload'}]}]})))
        self.stack.enter_context(patch.object(uploads, 'connections'))
        self.stack.enter_context(patch.object(uploads.transaction, 'atomic', lambda **_: nullcontext()))
        self.stack.enter_context(patch.object(uploads.KINDS['apprenticeship'].objects, 'select_for_update'))
        self.snapshot = self.stack.enter_context(patch('enrolment_api.ilr_finalisation.signed_snapshot', return_value=SNAPSHOT))
        self.azure = self.stack.enter_context(patch.object(uploads, 'azure_configured', return_value=True))
        self.store = self.stack.enter_context(patch.object(uploads.uploads, 'store'))
        self.discard = self.stack.enter_context(patch.object(uploads.uploads, 'discard'))
        self.remove = self.stack.enter_context(patch.object(uploads.uploads, 'remove_blob'))
        self.write = self.stack.enter_context(patch.object(uploads, '_write'))
        self.read = self.stack.enter_context(patch.object(uploads, '_read', return_value=[]))

    def request(self, method):
        file = SimpleUploadedFile('fictional.pdf', b'%PDF-1.4 synthetic', content_type='application/pdf')
        req = self.factory.post('/', {'file': file}) if method == 'post' else getattr(self.factory, method)('/')
        req.login_account = SimpleNamespace(role='learner', subject_id=41, id=7, is_active=True)
        return req

    def test_post_finalisation_upload_is_rejected_before_blob_storage(self):
        response = uploads.custom_uploads(self.request('post'), kind='apprenticeship', learner_id=41, field_key='evidence')
        self.assertEqual(response.status_code, 403)
        self.store.assert_not_called()
        self.write.assert_not_called()

    def test_post_finalisation_delete_is_rejected_before_blob_or_database_changes(self):
        response = uploads.delete_custom_upload(self.request('delete'), kind='apprenticeship', learner_id=41,
                                                field_key='evidence', file_id='fictional')
        self.assertEqual(response.status_code, 403)
        self.remove.assert_not_called()
        self.write.assert_not_called()

    def test_completed_learner_can_still_list_files_without_writing(self):
        response = uploads.custom_uploads(self.request('get'), kind='apprenticeship', learner_id=41, field_key='evidence')
        self.assertEqual(response.status_code, 200)
        self.store.assert_not_called()
        self.write.assert_not_called()

    def test_missing_first_time_upload_stays_writable_before_finalisation(self):
        self.snapshot.return_value = None
        records = self.stack.enter_context(patch('enrolment_api.models.ExtendedIlr.objects'))
        records.filter.return_value.values_list.return_value.first.return_value = {}
        self.stack.enter_context(patch.object(uploads.uploads, 'invalid_upload', return_value=None))
        item = {'id': 'new', 'container': 'fictional', 'blobName': 'new-only', 'filename': 'fictional.pdf'}
        self.store.return_value = (item, None)
        response = uploads.custom_uploads(self.request('post'), kind='apprenticeship', learner_id=41, field_key='evidence')
        self.assertEqual(response.status_code, 201)
        self.store.assert_called_once()
        self.write.assert_called_once()
        self.discard.assert_not_called()

    def test_admin_protected_upload_cannot_be_replaced_before_finalisation(self):
        self.snapshot.return_value = None
        records = self.stack.enter_context(patch('enrolment_api.models.ExtendedIlr.objects'))
        records.filter.return_value.values_list.return_value.first.return_value = {
            policy.KEY: {'fields': {'custom.evidence': {'source': 'administrator'}}}}
        response = uploads.custom_uploads(self.request('post'), kind='apprenticeship', learner_id=41, field_key='evidence')
        self.assertEqual(response.status_code, 403)
        self.store.assert_not_called()
        self.write.assert_not_called()

    def test_upload_racing_finalisation_is_rechecked_under_the_learner_lock(self):
        self.snapshot.side_effect = [None, SNAPSHOT]
        records = self.stack.enter_context(patch('enrolment_api.models.ExtendedIlr.objects'))
        records.filter.return_value.values_list.return_value.first.return_value = {}
        self.stack.enter_context(patch.object(uploads.uploads, 'invalid_upload', return_value=None))
        self.store.return_value = ({'id': 'new', 'container': 'fictional', 'blobName': 'new-only'}, None)
        response = uploads.custom_uploads(self.request('post'), kind='apprenticeship', learner_id=41, field_key='evidence')
        self.assertEqual(response.status_code, 403)
        self.discard.assert_called_once_with('fictional', 'new-only')
        self.write.assert_not_called()
