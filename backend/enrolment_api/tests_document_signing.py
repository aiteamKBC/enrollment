"""Authorization/compatibility tests. Real transaction checks live in the PG runner."""
from contextlib import nullcontext
import json
import os
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import uuid

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, SimpleTestCase
from django.utils import timezone

from . import documents


class DocumentSigningTests(SimpleTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '1'}))
        self.schema = self.enterContext(patch.object(documents, 'ensure_enrolment_documents_table'))
        self.connection = self.enterContext(patch.object(documents, '_conn'))
        self.cursor = self.connection.return_value.cursor.return_value.__enter__.return_value
        self.atomic = MagicMock(side_effect=lambda **kwargs: nullcontext())
        self.enterContext(patch.object(documents, 'transaction', SimpleNamespace(atomic=self.atomic)))
        self.enterContext(patch.object(documents, '_record_document'))
        self.enterContext(patch('enrolment_api.auth._accesses_of', return_value={'enrolment'}))
        learners = self.enterContext(patch('learner_api.models.EnrolmentUser.all_learners'))
        learners.filter.return_value.values.return_value.first.return_value = {
            'learner_type': 'apprenticeship', 'programme_status': 'Onboarding'}
        self.id = uuid.uuid4()
        now = timezone.now()
        self.row = (self.id, 'apprenticeship-agreement', 'Historical.pdf', '/synthetic', 12, True,
                    now, 'Learner', now, True, 'Employer', now, True, 'apprenticeship', 41, 'Synthetic')
        self.cursor.fetchone.return_value = self.row

    def request(self, role='learner', party='learner', signature='data:image/png;base64,TEST', subject=41):
        payload = {'name': 'Synthetic', 'signature': signature}
        if party is not None:
            payload['party'] = party
        request = RequestFactory().post('/', json.dumps(payload), content_type='application/json')
        if role is not None:
            request.login_account = SimpleNamespace(role=role, subject_id=subject, subject_type=role, is_active=True)
        return request

    def sign(self, request):
        return documents.sign_document(request, kind='apprenticeship', learner_id=41, doc_id=self.id)

    def test_learner_cannot_set_clear_or_default_to_employer_signature(self):
        for party, signature in [('employer', 'data:image/png;base64,TEST'), ('employer', ''), (None, '')]:
            with self.subTest(party=party, signature=bool(signature)):
                self.assertEqual(self.sign(self.request(party=party, signature=signature)).status_code, 403)
        self.schema.assert_not_called()
        self.connection.assert_not_called()

    def test_learner_can_sign_and_withdraw_own_signature(self):
        for signature in ['data:image/png;base64,TEST', '']:
            response = self.sign(self.request(signature=signature))
            self.assertEqual(response.status_code, 200)
            self.assertIn('no-store', response['Cache-Control'])
        self.atomic.assert_called_with(using='enrolment')
        self.assertEqual(self.cursor.execute.call_count, 4)
        self.assertIn('"Learner_signature"', self.cursor.execute.call_args_list[0].args[0])

    def test_other_learner_is_not_disclosed(self):
        self.assertEqual(self.sign(self.request(subject=42)).status_code, 404)
        self.connection.assert_not_called()

    def test_employer_portal_is_not_accidentally_granted_legacy_route(self):
        self.assertEqual(self.sign(self.request(role='employer', party='employer')).status_code, 404)
        self.connection.assert_not_called()

    def test_staff_retains_both_existing_on_behalf_workflows(self):
        for role in ['admin', 'staff']:
            for party in ['learner', 'employer']:
                self.assertEqual(self.sign(self.request(role=role, party=party)).status_code, 200)

    def test_staff_without_live_access_is_denied(self):
        with patch('enrolment_api.auth._accesses_of', return_value=set()):
            self.assertEqual(self.sign(self.request(role='staff')).status_code, 404)
        self.connection.assert_not_called()

    def test_django_identity_must_have_staff_privileges(self):
        request = self.request(role=None)
        request.user = SimpleNamespace(is_authenticated=True, is_staff=False, is_superuser=False)
        self.assertEqual(self.sign(request).status_code, 403)
        self.connection.assert_not_called()

    def test_anonymous_is_denied(self):
        self.assertEqual(self.sign(self.request(role=None)).status_code, 401)

    def test_missing_document_and_invalid_party_preserve_errors(self):
        self.assertEqual(self.sign(self.request(party='provider')).status_code, 400)
        self.cursor.fetchone.return_value = None
        self.assertEqual(self.sign(self.request()).status_code, 404)

    def test_same_second_replacements_preserve_signatures_and_use_distinct_blobs(self):
        self.cursor.fetchone.side_effect = [('apprenticeship-agreement', 'synthetic'), self.row] * 2
        with patch.object(documents, 'azure_configured', return_value=True), \
                patch.object(documents, 'upload_blob') as upload, \
                patch.object(documents, 'blob_url', return_value='/synthetic'), \
                patch.object(documents.timezone, 'now', return_value=self.row[6]):
            for _ in range(2):
                request = RequestFactory().post('/', {'file': SimpleUploadedFile('Synthetic.pdf', b'%PDF-test', content_type='application/pdf')})
                request.login_account = SimpleNamespace(role='staff', subject_type='staff', subject_id=7, is_active=True)
                response = documents.replace_document_file(request, kind='apprenticeship', learner_id=41, doc_id=self.id)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(json.loads(response.content)['signed'])
            self.assertNotEqual(upload.call_args_list[0].args[2], upload.call_args_list[1].args[2])
            self.assertFalse(upload.call_args.kwargs['overwrite'])
        for call in self.cursor.execute.call_args_list:
            if 'update ' in call.args[0]:
                self.assertNotIn('_signature" =', call.args[0])

    def test_unused_replacement_blob_is_removed_after_confirmed_missing_row(self):
        self.cursor.fetchone.side_effect = [('apprenticeship-agreement', 'synthetic'), None]
        request = RequestFactory().post('/', {
            'file': SimpleUploadedFile('Synthetic.pdf', b'%PDF-test', content_type='application/pdf'),
        })
        request.login_account = SimpleNamespace(role='staff', subject_type='staff', subject_id=7, is_active=True)
        with (
            patch.object(documents, 'azure_configured', return_value=True),
            patch.object(documents, 'upload_blob') as upload,
            patch.object(documents, 'blob_url', return_value='/synthetic'),
            patch.object(documents, 'delete_blob') as delete,
        ):
            response = documents.replace_document_file(request, kind='apprenticeship', learner_id=41, doc_id=self.id)
        self.assertEqual(response.status_code, 404)
        delete.assert_called_once_with('synthetic', upload.call_args.args[2])
