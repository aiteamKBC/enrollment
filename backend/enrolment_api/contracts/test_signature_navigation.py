"""Signature artifact identity, read-only access and navigation regressions."""
import base64
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock, patch
import hashlib
import fitz
from PIL import Image, ImageOps
from django.core import signing
from django.test import SimpleTestCase
from . import invitation_workflow as flow, services
from .domain import ContractConflict, issuance_missing
from .pdf import render_issued, render_signed
from .test_phase8 import fictional_content, drawn_signature


class SignedReviewTests(SimpleTestCase):
    def test_provider_review_and_signature_certificates_preserve_unsigned_and_employer_artifacts(self):
        from .form_layout import redesign_layout
        content = fictional_content()
        content.update(schemaVersion=2, formLayout=redesign_layout(refined=True))
        learning_provider = {'id': 13, 'name': 'Example Training', 'ukprn': '12345678', 'address': '1 Example Street'}
        snapshot = {'templateContent': content, 'termsVersion': content['termsVersion'],
            'learningProvider': learning_provider,
            'contractAnswers': {'representative': {'name': 'Fictional Rep', 'position': 'Director'}}}
        original = render_issued(snapshot, issue_id='fictional', issued_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        digest = hashlib.sha256(original).hexdigest()
        def signature(party, name, day, mark):
            return SimpleNamespace(signer_party=party, signer_name=name, verified_email='fictional@example.test',
                signed_at=datetime(2026, 12, day, 10, 0, tzinfo=timezone.utc), consent_version=content['termsVersion'],
                authority_declared=True, signature_data=mark)
        employer_mark = drawn_signature()
        employer_png = base64.b64decode(employer_mark.split(',', 1)[1])
        provider_png = BytesIO()
        with Image.open(BytesIO(employer_png)) as source:
            ImageOps.mirror(source).save(provider_png, format='PNG')
        provider_mark = 'data:image/png;base64,' + base64.b64encode(provider_png.getvalue()).decode('ascii')
        employer = signature('employer_representative', 'Fictional Rep', 15, employer_mark)
        provider = signature('provider', 'Fictional Provider Signer', 16, provider_mark)
        employer_digest = fitz.Pixmap(employer_png).digest
        provider_digest = fitz.Pixmap(provider_png.getvalue()).digest
        self.assertNotEqual(employer_digest, provider_digest)
        employer_pdf = render_signed(original, issue_id='fictional', unsigned_hash=digest,
                                     signatures=[employer], fully_executed=False, provider=learning_provider)
        employer_hash = hashlib.sha256(employer_pdf).hexdigest()
        final = render_signed(original, issue_id='fictional', unsigned_hash=digest,
                              signatures=[employer, provider], provider=learning_provider)
        for raw, employer_signed, provider_signed in (
            (original, False, False), (employer_pdf, True, False), (final, True, True),
        ):
            with fitz.open(stream=raw, filetype='pdf') as document:
                review = next(page for page in document if '07 Review & Sign' in page.get_text())
                text = review.get_text()
                self.assertIn('Fictional Rep', text)
                self.assertIn('Director', text)
                self.assertIn(f"{learning_provider['name']}\nSeparate provider countersignature", text)
                middle = review.rect.width / 2
                images = review.get_image_info(hashes=True)
                self.assertEqual([image['digest'] for image in images if image['bbox'][2] <= middle],
                                 [employer_digest] if employer_signed else [])
                self.assertEqual([image['digest'] for image in images if image['bbox'][0] >= middle],
                                 [provider_digest] if provider_signed else [])
                self.assertEqual(bool(review.search_for('Signed 15 December 2026, 10:00 UK')), employer_signed)
                self.assertEqual(bool(review.search_for('Signed 16 December 2026, 10:00 UK')), provider_signed)
                self.assertEqual('Fictional Provider Signer' in text, provider_signed)
                self.assertEqual('Awaiting authorised provider signature.' in text, not provider_signed)
        for raw, certificate_heading, is_final in (
            (employer_pdf, 'Employer Signature Certificate', False),
            (final, 'Final Signature Certificate', True),
        ):
            with fitz.open(stream=raw, filetype='pdf') as document:
                certificate = document[-1]
                text = certificate.get_text()
                self.assertIn(certificate_heading, text)
                self.assertIn(learning_provider['name'], text)
                self.assertIn('Name: Fictional Rep', text)
                self.assertIn('Signed: 15 December 2026', text)
                self.assertIn(digest, text)
                self.assertEqual(len(certificate.get_image_info()), 2 if is_final else 1)
                if is_final:
                    self.assertIn('Provider countersignatory', text)
                    self.assertIn('Name: Fictional Provider Signer', text)
                    self.assertIn('Signed: 16 December 2026', text)
                else:
                    self.assertNotIn('Name: Fictional Provider Signer', text)
        self.assertEqual(hashlib.sha256(original).hexdigest(), digest)
        self.assertEqual(hashlib.sha256(employer_pdf).hexdigest(), employer_hash)

    def test_bound_redesign_expiry_is_used_at_signing_and_onboarding_without_relaxing_required_fields(self):
        from .form_layout import redesign_layout
        layout = redesign_layout(refined=True)
        answers = {'organisation': {'agreement_type':'fixed', 'agreement_expiry_rule':'full_programme'}}
        self.assertNotIn('agreement_expires_at_missing', issuance_missing(answers, False, verified_email=True, form_layout=layout))
        self.assertIn('size_missing', issuance_missing(answers, False, verified_email=True, form_layout=layout))

    def test_consumed_invitation_can_only_read_signed_document_in_same_verified_scope(self):
        now=datetime.now(timezone.utc)
        contract=SimpleNamespace(pk='contract',organisation_id=20,current_issue_id='issue',status='awaiting_provider_signature',draft_answers={'representative':{'email':'rep@example.test'}})
        invitation=SimpleNamespace(pk='invitation',scope_id='scope',used_at=now,revoked_at=None,expires_at=now+timedelta(days=1),email_verified_at=now,token_hash='generation',recipient_email='rep@example.test')
        token=signing.dumps({'contract':'contract','invitation':'invitation','generation':'generation','verified_at':now.isoformat()},salt=flow.SESSION_SALT)
        with patch.object(flow.Contract,'objects') as contracts, patch.object(flow.ContractInvitation,'objects') as invites, patch.object(flow.ContractScope,'objects') as scopes, patch.object(flow.EnrolmentUser,'all_learners') as learners, patch('enrolment_api.contracts.models.ContractSignature.objects') as signatures:
            contracts.using.return_value.get.return_value=contract;invites.using.return_value.get.return_value=invitation
            scopes.using.return_value.get.return_value=SimpleNamespace(learner_id=41)
            learners.using.return_value.only.return_value=learners.using.return_value
            learners.using.return_value.get.return_value=SimpleNamespace(organisation_id=20)
            signatures.using.return_value.filter.return_value.exists.return_value=True
            self.assertIs(flow._verified_context(token,read_signed=True)[0],contract)
            with self.assertRaises(ContractConflict): flow._verified_context(token)
            invitation.revoked_at=now
            with self.assertRaises(ContractConflict): flow._verified_context(token,read_signed=True)
            invitation.revoked_at=None;invitation.token_hash='rotated'
            with self.assertRaises(ContractConflict): flow._verified_context(token,read_signed=True)
            invitation.token_hash='generation';learners.using.return_value.get.return_value.organisation_id=99
            with self.assertRaises(ContractConflict): flow._verified_context(token,read_signed=True)

    def test_signed_read_never_makes_missing_signature_or_unconsumed_invitation_valid(self):
        contract=SimpleNamespace(status='awaiting_provider_signature',current_issue_id='issue')
        invitation=SimpleNamespace(used_at=None)
        self.assertFalse(flow._signed_read_allowed(contract,invitation))
        invitation.used_at=datetime.now(timezone.utc);invitation.recipient_email='rep@example.test'
        with patch('enrolment_api.contracts.models.ContractSignature.objects') as signatures:
            signatures.using.return_value.filter.return_value.exists.return_value=False
            self.assertFalse(flow._signed_read_allowed(contract,invitation))
