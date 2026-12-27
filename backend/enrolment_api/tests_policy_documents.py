"""KBC policy PDFs: opened through a signed-in redirect to private storage.

SimpleTestCase with storage mocked: no database or Azure call is made.
"""
import os
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from azure.core.exceptions import ResourceNotFoundError, ServiceRequestError

from django.conf import settings
from django.test import RequestFactory, SimpleTestCase

from enrolment_api import auth, policy_documents

FRONTEND_LIST = Path(settings.BASE_DIR).parent / "frontend" / "src" / "mocks" / "enrolment-console.ts"


class OpenPolicyDocumentTests(SimpleTestCase):
    def open(self, doc_id):
        request = RequestFactory().get(f"/enrolment_api/policy-documents/{doc_id}/")
        with patch.dict(os.environ, {"ENROLMENT_API_REQUIRE_AUTH": "0"}), \
                patch.object(policy_documents, "azure_configured", return_value=True), \
                patch.object(policy_documents, "download_blob_bytes", return_value=b'%PDF-1.7\npolicy') as download:
            return policy_documents.open_policy_document(request, doc_id=doc_id), download

    def test_authenticated_preview_returns_real_pdf_bytes_from_private_storage(self):
        response, download = self.open("kbc-policy-library")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'%PDF-1.7\npolicy')
        container, blob = download.call_args.args
        self.assertEqual(container, settings.AZURE_ENROLMENT_DOCS_CONTAINER)
        self.assertEqual(blob, "policies/kbc/A1_-_Library_Policy.pdf")
        self.assertEqual(download.call_args.kwargs['max_bytes'], policy_documents.MAX_POLICY_BYTES)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertEqual(response['Content-Disposition'], 'inline; filename="A1_-_Library_Policy.pdf"')
        self.assertEqual(int(response['Content-Length']), len(response.content))
        self.assertEqual(response['Cache-Control'], 'private, no-store')
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')

    def test_download_requires_explicit_query_parameter(self):
        request = RequestFactory().get('/enrolment_api/policy-documents/kbc-policy-library/?download=1')
        with patch.dict(os.environ, {"ENROLMENT_API_REQUIRE_AUTH": "0"}), \
                patch.object(policy_documents, "azure_configured", return_value=True), \
                patch.object(policy_documents, "get_read_sas", return_value="https://example.test/signed") as sas:
            response = policy_documents.open_policy_document(request, doc_id='kbc-policy-library')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(sas.call_args.kwargs['content_disposition'], 'attachment; filename="A1_-_Library_Policy.pdf"')

    def test_an_unknown_document_is_not_found(self):
        response, download = self.open("ibis-0")

        self.assertEqual(response.status_code, 404)
        download.assert_not_called()

    def test_storage_errors_and_non_pdf_responses_are_not_returned_as_previews(self):
        request = RequestFactory().get('/enrolment_api/policy-documents/kbc-policy-library/')
        with patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '0'}), \
             patch.object(policy_documents, 'azure_configured', return_value=True), \
             patch.object(policy_documents, 'download_blob_bytes') as download:
            for failure, status in ((ResourceNotFoundError('missing'), 404),
                                    (ServiceRequestError('unavailable'), 503),
                                    (ValueError('oversize'), 413)):
                download.side_effect = failure
                self.assertEqual(policy_documents.open_policy_document(request, 'kbc-policy-library').status_code, status)
            download.side_effect = None
            download.return_value = b'<html>Sign in</html>'
            self.assertEqual(policy_documents.open_policy_document(request, 'kbc-policy-library').status_code, 502)

    def test_needs_a_signed_in_caller(self):
        request = RequestFactory().get("/enrolment_api/policy-documents/kbc-policy-library/")
        with patch.dict(os.environ, {"ENROLMENT_API_REQUIRE_AUTH": "1"}), \
                patch.object(auth, "is_authenticated", return_value=False):
            response = policy_documents.open_policy_document(request, doc_id="kbc-policy-library")
        self.assertEqual(response.status_code, 401)

    def test_any_signed_in_learner_may_read_them(self):
        request = SimpleNamespace(login_account=SimpleNamespace(role="learner", subject_id=41))
        self.assertTrue(auth._may_access(request, "open_policy_document", {"doc_id": "kbc-policy-library"}))


class CatalogueTests(SimpleTestCase):
    def test_the_wizard_lists_exactly_these_documents(self):
        # Acknowledgements are stored by id, so the two lists must not drift.
        source = FRONTEND_LIST.read_text(encoding="utf-8")
        frontend = re.findall(r"\['(kbc-policy-[a-z0-9-]+)', '([^']+)'\]", source)
        self.assertEqual(dict(frontend), policy_documents.POLICY_DOCUMENTS)
