"""Phase 8 document, legal gate and signing guard regressions without shared DB I/O."""
import base64
from copy import deepcopy
import hashlib
import json
from datetime import datetime, timezone
from io import BytesIO
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.test import RequestFactory, SimpleTestCase
from PIL import Image, ImageDraw

from enrolment_api.document_templates.registry import digest
from . import phase8_api, template_management
from .domain import ContractConflict, completion_valid, issuance_missing
from .pdf import render_issued, render_reference_preview, render_signed, validate_signature
from .template import approved_terms, require_provider_terms


def fictional_content(*, legacy=False):
    raw = template_management.blank_content()
    if legacy:
        from .form_layout import legacy_layout
        raw['formLayout'] = legacy_layout()
    raw.update(termsVersion='FICTIONAL-UNIT-TEST',
        termsParts=[{'number': number, 'heading': f'Fictional Part {number}',
                     'body': f'**{number}. Fictional numbered clause**\nTest-only text for part {number}.'}
                    for number in range(1, 6)], completeParts=[1, 2, 3, 4, 5],
        contractDeclarations=[{'key': key, 'text': f'Fictional {key} declaration', 'required': True}
                              for key in ('authority', 'employer', 'terms')])
    content = template_management.validate_content(raw, publishing=True)
    content.update(legalStatus='approved', legalApprovedBy='FICTIONAL TEST',
                   legalApprovedAt='2026-01-01T00:00:00Z')
    return content


def drawn_signature():
    image = Image.new('RGB', (400, 120), 'white')
    ImageDraw.Draw(image).line([(10, 60), (90, 30), (170, 70), (310, 35)], fill='black', width=4)
    buffer = BytesIO()
    image.save(buffer, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode('ascii')


class Phase8Tests(SimpleTestCase):
    def test_signing_guard_is_default_off_even_with_phase7_flag(self):
        with patch('enrolment_api.contracts.phase8_api.base.isolated_database', return_value=True), \
             patch('enrolment_api.contracts.phase8_api.base.runtime_database', return_value=True):
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop('CONTRACT_PHASE8_SIGNING_ENABLED', None)
                self.assertFalse(phase8_api.enabled())
            with patch.dict(os.environ, {'CONTRACT_PHASE8_SIGNING_ENABLED': '1'}):
                self.assertTrue(phase8_api.enabled())
        with patch.dict(os.environ, {'CONTRACT_PHASE8_SIGNING_ENABLED': '1'}), \
             patch('enrolment_api.contracts.phase8_api.base.isolated_database', return_value=False):
            self.assertFalse(phase8_api.enabled())

    def test_provider_requires_staff_identity_and_explicit_grant(self):
        request = RequestFactory().get('/enrolment_api/contracts/provider/test/pdf/')
        request.login_account = SimpleNamespace(is_active=True, subject_type='employer', role='admin')
        self.assertIsNone(phase8_api.provider_account(request))
        request.login_account = SimpleNamespace(is_active=True, subject_type='staff', role='staff')
        with patch.object(phase8_api, '_accesses_of', return_value=set()):
            self.assertIsNone(phase8_api.provider_account(request))
        with patch.object(phase8_api, '_accesses_of', return_value={'enrolment'}):
            self.assertIs(phase8_api.provider_account(request), request.login_account)

    def test_only_complete_approved_unchanged_template_can_issue(self):
        content = fictional_content()
        version = SimpleNamespace(pk='fictional', document_key='contract-of-services',
            content=content, content_hash=digest(content), approval_note='Fictional test approval only')
        self.assertEqual(approved_terms(version)['terms_version'], 'FICTIONAL-UNIT-TEST')
        content['missingClauses'] = ['Clause 18 missing']
        with self.assertRaises(ContractConflict):
            approved_terms(version)
        content['missingClauses'] = []
        content['termsParts'][4]['body'] += ' Tampered'
        with self.assertRaises(ContractConflict):
            approved_terms(version)

    def test_fictional_terms_cannot_issue_in_standard_runtime(self):
        content = fictional_content()
        version = SimpleNamespace(pk='fictional', document_key='contract-of-services',
            content=content, content_hash=digest(content), approval_note='Fictional test only')
        with patch('enrolment_api.contracts.http_api.standard_database', return_value=True), \
             patch('enrolment_api.contracts.http_api.isolated_database', return_value=False):
            with self.assertRaisesRegex(ContractConflict, 'Fictional test Terms'):
                approved_terms(version)

    def test_pdf_preserves_all_parts_and_final_is_separate(self):
        content = fictional_content(legacy=True)
        snapshot = {'templateContent': content, 'termsVersion': content['termsVersion'],
                    'contractAnswers': {'organisation': {'name': 'Fictional Employer Ltd'},
                        'learner': {'name': 'Avery Example'},
                        'line_manager': {'name': 'Jamie Manager'},
                        'programme': {'schedule': {'duration': '24 months'}},
                        'declarations': {'employer': True, 'terms_accepted': True}}}
        original = render_issued(snapshot, issue_id='fictional-issue',
                                 issued_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        import fitz
        with fitz.open(stream=original, filetype='pdf') as document:
            text = '\n'.join(page.get_text() for page in document)
            page_count = len(document)
            original_pages = [page.get_text() for page in document]
            self.assertTrue(all('FICTIONAL TEST DOCUMENT' in page for page in original_pages))
        self.assertIn('Fictional Part 5', text)
        self.assertIn('Jamie Manager', text)
        self.assertIn('24 months', text)
        signature = SimpleNamespace(signer_party='employer_representative', signer_name='Morgan Example',
            verified_email='morgan@example.test', signed_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
            consent_version=content['termsVersion'], authority_declared=True,
            signature_data=drawn_signature())
        final = render_signed(original, issue_id='fictional-issue',
                              unsigned_hash=hashlib.sha256(original).hexdigest(), signatures=[signature])
        self.assertNotEqual(original, final)
        with fitz.open(stream=final, filetype='pdf') as document:
            self.assertEqual(len(document), page_count + 2)
            self.assertIn('FULLY SIGNED AGREEMENT', document[0].get_text())
            self.assertIn('Final Signature Certificate', document[-1].get_text())
            self.assertTrue(all('FICTIONAL TEST DOCUMENT' in page.get_text() for page in document))
            self.assertEqual([page.get_text() for page in document][1:-1], original_pages)
        self.assertTrue(original.startswith(b'%PDF-'))

    def test_assigned_provider_is_used_in_the_pdf_and_kbc_terms_are_rejected_for_it(self):
        import fitz
        content = fictional_content(legacy=True)
        provider = {'id': 13, 'name': 'Example Training', 'ukprn': '12345678', 'address': '1 Example Street'}
        require_provider_terms(SimpleNamespace(content=content), provider)
        snapshot = {'templateContent': content, 'termsVersion': content['termsVersion'],
                    'learningProvider': provider, 'contractAnswers': {}}
        raw = render_issued(snapshot, issue_id='fictional-provider-test',
                            issued_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        with fitz.open(stream=raw, filetype='pdf') as document:
            text = '\n'.join(page.get_text() for page in document)
            self.assertIn('Example Training', text)
            self.assertIn('12345678', text)
            self.assertIn('1 Example Street', text)
            self.assertNotIn('Kent Business College', text)
        content['termsParts'][0]['body'] += '\nKent Business College Ltd is the Training Provider.'
        with self.assertRaisesRegex(ContractConflict, 'assigned Learning Provider'):
            require_provider_terms(SimpleNamespace(content=content), provider)

    def test_original_legal_reference_is_preview_only(self):
        root = Path(__file__).resolve().parents[3]
        content = json.loads((root / 'frontend/src/features/contracts/originalTerms.generated.json').read_text(encoding='utf-8'))
        with self.assertRaises(ContractConflict):
            render_issued({'templateContent': content, 'termsVersion': content['termsVersion'],
                           'contractAnswers': {}}, issue_id='forbidden',
                          issued_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        import fitz
        preview = render_reference_preview(content)
        with fitz.open(stream=preview, filetype='pdf') as document:
            self.assertGreaterEqual(len(document), 10)
            self.assertTrue(all('UNAPPROVED - NOT FOR SIGNING' in page.get_text()
                                for page in document))
            body = '\n'.join(page.get_text() for page in document)
            self.assertIn('Contract Terms - Part 5', body)
            self.assertIn('17.1 The Employer acknowledges', body)

    def test_pdf_uses_business_labels_without_exposing_draft_keys(self):
        import fitz
        content = fictional_content(legacy=True)
        original = render_issued({'templateContent': content, 'termsVersion': content['termsVersion'],
            'contractAnswers': {'organisation': {'name': 'Example Ltd', 'levy_status': 'no',
                'company_registration_number': '00000000'}, 'programme': {'programme_ref': 'ME_L4'}}},
            issue_id='fictional-issue', issued_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        with fitz.open(stream=original, filetype='pdf') as document:
            text = '\n'.join(page.get_text() for page in document)
        self.assertIn('Marketing Executive Level 4', text)
        self.assertIn('Non levy paying', text)
        self.assertIn('Company Registration Number', text)
        self.assertNotIn('levy_status', text)
        self.assertNotIn('company_registration_number', text)

    def test_refined_issued_pdf_uses_frozen_programme_funding_snapshot(self):
        import fitz
        content = fictional_content()
        source_answers = {'programme': {'programme_ref': 'ME_L4',
            'title': 'Marketing Executive Level 4', 'planned_start_date': '2027-02-01',
            'planned_end_date': '2028-06-01', 'duration_months': 16, 'total_cost': '6250.00'},
            'funding': {'option': 'levy_transfer'}}
        snapshot = {'templateContent': deepcopy(content), 'termsVersion': content['termsVersion'],
                    'contractAnswers': deepcopy(source_answers)}
        first = render_issued(snapshot, issue_id='frozen-programme',
                              issued_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        source_answers['programme']['total_cost'] = '9000.00'
        source_answers['programme']['planned_end_date'] = '2029-01-01'
        second = render_issued(snapshot, issue_id='frozen-programme',
                               issued_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        self.assertEqual(first, second)
        with fitz.open(stream=first, filetype='pdf') as document:
            text = '\n'.join(page.get_text() for page in document)
        for phrase in ('Marketing Executive Level 4', 'February 2027', 'June 2028',
                       '16 months', '£6,250.00', 'Levy Transfer'):
            self.assertIn(phrase, text)
        for phrase in ('Programme reference', 'Delivery model', 'Detailed Cost Breakdown', 'January 2029'):
            self.assertNotIn(phrase, text)

    def test_blank_and_forged_signature_images_are_rejected(self):
        self.assertTrue(validate_signature(drawn_signature()).startswith(b'\x89PNG'))
        with self.assertRaises(ContractConflict):
            validate_signature('data:image/png;base64,' + base64.b64encode(b'not a png').decode())
        empty = Image.new('RGB', (400, 120), 'white')
        buffer = BytesIO()
        empty.save(buffer, format='PNG')
        with self.assertRaises(ContractConflict):
            validate_signature('data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode())

    def test_learner_cannot_sign_for_employer_or_manage_self(self):
        answers = {'learner': {'email': 'avery@example.test'},
            'representative': {'name': 'Avery Example', 'email': 'avery@example.test', 'authority_declared': True},
            'line_manager': {'same_as_representative': True, 'confirmed': True},
            'functional_skills': {'opt_in': False},
            'declarations': {'employer': True, 'terms_accepted': True, 'terms_version': 'fictional'}}
        missing = issuance_missing(answers, False, verified_email=True)
        self.assertIn('learner_cannot_be_employer_signatory', missing)
        self.assertIn('learner_cannot_be_line_manager', missing)

    def test_completion_requires_provider_authority_when_required(self):
        employer = SimpleNamespace(pdf_sha256='hash', authority_declared=True,
                                   consent_version='v1', verified_email='rep@example.test')
        provider = SimpleNamespace(pdf_sha256='hash', authority_declared=False)
        self.assertFalse(completion_valid(issue_id='issue', artifact_hash='hash',
            employer_signature=employer, provider_signature=provider, provider_required=True,
            pending_sensitive=False, manager_assigned=True, representative_email='rep@example.test',
            terms_version='v1'))
