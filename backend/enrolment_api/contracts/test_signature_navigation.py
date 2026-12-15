"""Signature artifact identity, read-only access and navigation regressions."""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch
import hashlib
import fitz
from django.core import signing
from django.test import SimpleTestCase
from . import invitation_workflow as flow, services
from .domain import ContractConflict, issuance_missing
from .pdf import render_issued, render_signed
from .test_phase8 import fictional_content, drawn_signature


class SignedReviewTests(SimpleTestCase):
    def test_derived_review_page_has_actual_marks_dates_and_preserves_unsigned_and_employer_artifacts(self):
        from .form_layout import redesign_layout
        content = fictional_content()
        content.update(schemaVersion=2, formLayout=redesign_layout(refined=True))
        snapshot = {'templateContent': content, 'termsVersion': content['termsVersion'],
            'contractAnswers': {'representative': {'name': 'Fictional Rep', 'position': 'Director'}}}
        original = render_issued(snapshot, issue_id='fictional', issued_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        digest = hashlib.sha256(original).hexdigest()
        def signature(party, name):
            return SimpleNamespace(signer_party=party, signer_name=name, verified_email='fictional@example.test',
                signed_at=datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc), consent_version=content['termsVersion'],
                authority_declared=True, signature_data=drawn_signature())
        employer = signature('employer_representative', 'Fictional Rep')
        provider = signature('provider', 'Fictional KBC')
        employer_pdf = render_signed(original, issue_id='fictional', unsigned_hash=digest, signatures=[employer], fully_executed=False)
        employer_hash = hashlib.sha256(employer_pdf).hexdigest()
        final = render_signed(original, issue_id='fictional', unsigned_hash=digest, signatures=[employer, provider])
        counts = []
        for raw in (original, employer_pdf, final):
            with fitz.open(stream=raw, filetype='pdf') as document:
                review = next(page for page in document if '07 Review & Sign' in page.get_text())
                counts.append(len(review.get_images()))
                text = review.get_text()
                self.assertIn('Fictional Rep', text)
                self.assertIn('Director', text)
                self.assertIn('Separate KBC countersignature', text)
                self.assertEqual(text.count('Signed 15 December 2026'), len(counts)-1)
                if raw == final: self.assertIn('Fictional KBC', text)
        self.assertEqual(counts, [counts[0], counts[0]+1, counts[0]+2])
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
