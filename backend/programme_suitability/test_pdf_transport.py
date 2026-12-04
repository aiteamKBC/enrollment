import base64
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import patch
from django.http import HttpResponse
from django.test import SimpleTestCase, RequestFactory
from .rpl_report import _preview_pdf_transport, preview_suitability_rpl_report, ReportInputError


class PdfTransportTests(SimpleTestCase):
    def test_changed_report_or_issued_identity_cannot_enable_signature_consent(self):
        saved = SimpleNamespace(pk=6, report_version=1, revision=14, status='finalised')
        for binding in ({'id': '6', 'version': 1, 'revision': 13},
                        {'id': '5', 'version': 1, 'revision': 14},
                        {'id': '6', 'version': 2, 'revision': 14},
                        {'id': '6', 'version': 1, 'revision': 14, 'issueId': 'old-issue'}):
            with self.subTest(binding=binding):
                request = RequestFactory().post('/', json.dumps({'previewReport': binding}), content_type='application/json')
                request.login_account = SimpleNamespace(role='admin', is_active=True, pk=9)
                request._dont_enforce_csrf_checks = True
                with patch('programme_suitability.rpl_report._learner', return_value=SimpleNamespace(pk=1601)), \
                     patch('programme_suitability.rpl_report._programme_assessment'), \
                     patch('programme_suitability.rpl_report._context'), \
                     patch('programme_suitability.rpl_report._current_report', return_value=saved), \
                     patch('programme_suitability.rpl_report.IssuedTemplate') as issues, \
                     patch('programme_suitability.rpl_report.render_finalised_report') as render:
                    issues.objects.filter.return_value.first.return_value = SimpleNamespace(pk='new-issue')
                    response = preview_suitability_rpl_report(request, 'apprenticeship', 1601)
                self.assertEqual(response.status_code, 409, response.content)
                render.assert_not_called()

    def test_json_transport_preserves_exact_pdf_bytes_and_hash(self):
        pdf = b'%PDF-1.4\nimmutable preview bytes\n%%EOF'
        response = _preview_pdf_transport(RequestFactory().post('/', HTTP_ACCEPT='application/json'),
            HttpResponse(pdf, content_type='application/pdf'))
        data = json.loads(response.content)
        self.assertEqual(response['Content-Type'], 'application/json')
        self.assertEqual(base64.b64decode(data['pdf']), pdf)
        self.assertEqual(data['sha256'], hashlib.sha256(pdf).hexdigest())
        self.assertEqual(data['byteLength'], len(pdf))

    def test_binary_clients_and_historical_pdf_bytes_remain_unchanged(self):
        response = HttpResponse(b'%PDF-1.4\nhistorical\n%%EOF', content_type='application/pdf')
        self.assertIs(_preview_pdf_transport(RequestFactory().post('/'), response), response)

    def test_invalid_renderer_output_is_rejected(self):
        with self.assertRaises(ReportInputError):
            _preview_pdf_transport(RequestFactory().post('/', HTTP_ACCEPT='application/json'), HttpResponse(b'not a PDF'))
