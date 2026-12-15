"""Isolated, fictional approval/publication; no configured shared database I/O."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch
import json

import fitz
from django.conf import settings
from django.middleware.csrf import _get_new_csrf_string
from django.test import RequestFactory, TestCase

from enrolment_api.document_templates.models import TemplateDraft, TemplateDraftRevision, TemplateVersion
from enrolment_api.document_templates.registry import digest
from . import http_api, legal_review, phase9_api, template_management as templates
from .domain import ContractConflict
from .pdf import render_issued
from .template import approved_terms
from .test_phase8 import fictional_content


class LegalReviewWorkflowTests(TestCase):
    databases = {'default', 'enrolment'}

    def setUp(self):
        self.source = templates.validate_content(fictional_content())
        self.source['completeParts'] = [1, 2, 3, 4]
        self.source['missingClauses'] = ['Fictional complete source: review remains pending']
        self.profile = {'id': 'fictional-verified-source',
            'contractualHash': legal_review.contractual_hash(self.source),
            'reviewNotices': self.source['missingClauses'][:],
            'findings': [{'id': 'fictional-reference', 'title': 'Fictional reference finding',
                          'detail': 'Retained fictional review observation.'}]}
        self.enterContext(patch.object(legal_review, 'catalogue', return_value=[self.profile]))
        self.enterContext(patch.object(http_api, 'runtime_database', return_value=True))
        self.enterContext(patch.dict(http_api.os.environ, {'CONTRACT_BUILDER_HISTORY_WRITES_ENABLED': '1'}))
        self.enterContext(patch.object(http_api, '_accesses_of', return_value={'enrolment'}))
        TemplateDraft.objects.using('enrolment').create(template_id=templates.KEY,
            document_key=templates.KEY, base_version='new', revision=1,
            content=self.source, updated_by='fictional-author@example.test')
        self.head = templates.capture_baseline(expected_hash=digest(self.source))
        self.actor = SimpleNamespace(pk=701, email='actual-reviewer@example.test', is_active=True,
                                     role='admin', subject_type='staff')
        self.note = 'Fictional findings accepted unchanged and retained for review.'

    def post(self, *, actor=None, csrf=True, confirmation_only=False, **patch_data):
        payload = {'revision': 1, 'contentHash': digest(self.source)}
        payload.update({'publicationConfirmed': True} if confirmation_only else {
            'approvalNote': self.note, 'legalReviewConfirmed': True,
            'acceptReviewFindings': True, 'reviewedParts': [1, 2, 3, 4, 5]})
        payload.update(patch_data)
        token = _get_new_csrf_string()
        request = RequestFactory().post('/enrolment_api/contracts/admin/templates/publish/',
            json.dumps(payload), content_type='application/json', **({'HTTP_X_CSRFTOKEN': token} if csrf else {}))
        if csrf:
            request.COOKIES[settings.CSRF_COOKIE_NAME] = token
        request.login_account = actor or self.actor
        return http_api.admin_template_publish(request)

    def test_single_confirmation_records_server_derived_acceptance_and_publication(self):
        response = self.post(confirmation_only=True, approvalNote='Forged approval note',
            acceptReviewFindings=False, reviewedParts=[], reviewerEmail='forged@example.test',
            reviewerAccountId=999, reviewedAt='1900-01-01')
        self.assertEqual(response.status_code, 201, response.content)
        version = TemplateVersion.objects.using('enrolment').get()
        decision = version.content['legalReviewDecision']
        self.assertEqual(decision['confirmationAction'], 'confirm_and_publish')
        self.assertEqual(decision['reviewerAccountId'], str(self.actor.pk))
        self.assertEqual(decision['reviewerEmail'], self.actor.email)
        self.assertEqual(decision['reviewedAt'], version.content['legalApprovedAt'])
        self.assertEqual(decision['sourceRevisionHash'], digest(self.source))
        self.assertEqual(decision['sourceSnapshotId'], self.head['id'])
        self.assertEqual(decision['approvalNote'], version.approval_note)
        self.assertIn('administrator account 701', version.approval_note)
        self.assertIn('accepted unchanged', version.approval_note)
        self.assertNotIn('Forged', version.approval_note)
        self.assertEqual(legal_review.contractual_hash(version.content), legal_review.contractual_hash(self.source))
        self.assertEqual(version.content['missingClauses'], self.source['missingClauses'])
        self.assertEqual(TemplateDraftRevision.objects.using('enrolment').get().content, self.source)
        self.assertEqual(approved_terms(version)['template_hash'], digest(version.content))
        self.assertIsNotNone(phase9_api._version())
        raw = render_issued({'templateContent': version.content, 'termsVersion': version.content['termsVersion'],
                             'contractAnswers': {}}, issue_id='fictional-single-confirmation', issued_at=None)
        with fitz.open(stream=raw, filetype='pdf') as pdf:
            self.assertIn('FICTIONAL', ''.join(page.get_text() for page in pdf))
        self.assertEqual(self.post(confirmation_only=True).status_code, 409)
        self.assertEqual(TemplateVersion.objects.using('enrolment').count(), 1)

    def test_single_confirmation_rejects_missing_or_inexact_consent_and_stale_identity(self):
        for value in (False, None, 'true', 1, {}, []):
            with self.subTest(value=value):
                self.assertEqual(self.post(confirmation_only=True, publicationConfirmed=value).status_code, 400)
        for changes in ({'contentHash': '0' * 64}, {'revision': 2}):
            self.assertEqual(self.post(confirmation_only=True, **changes).status_code, 409)
        self.assertFalse(TemplateVersion.objects.using('enrolment').exists())
        self.assertEqual(TemplateDraft.objects.using('enrolment').get().content, self.source)

    def test_single_confirmation_also_publishes_complete_contracts_without_findings(self):
        changed = deepcopy(self.source)
        changed['missingClauses'] = []
        changed['completeParts'] = [1, 2, 3, 4, 5]
        saved = templates.save_draft(changed, revision=1, base_version='new',
                                     content_hash=digest(self.source), actor=self.actor.email)
        with patch.object(legal_review, 'catalogue', return_value=[]):
            self.assertEqual(self.post(confirmation_only=True, revision=2,
                                      contentHash=saved['contentHash']).status_code, 201)
            version = TemplateVersion.objects.using('enrolment').get()
            self.assertNotIn('legalReviewDecision', version.content)
            self.assertEqual(version.published_by, self.actor.email)
            self.assertIn('administrator account 701', version.approval_note)
            self.assertNotIn('accepted unchanged', version.approval_note)
            self.assertEqual(approved_terms(version)['template_hash'], digest(version.content))

    def test_acceptance_publishes_unchanged_source_with_actual_actor_and_durable_evidence(self):
        response = self.post(reviewerEmail='forged@example.test', reviewerAccountId=999,
                             reviewedAt='1900-01-01', legalReviewDecision={'decision': 'corrected'})
        self.assertEqual(response.status_code, 201, response.content)
        version = TemplateVersion.objects.using('enrolment').get()
        record = version.content['legalReviewDecision']
        self.assertEqual(record['reviewerEmail'], self.actor.email)
        self.assertEqual(record['reviewerAccountId'], '701')
        self.assertEqual(record['reviewedAt'], version.content['legalApprovedAt'])
        self.assertNotEqual(record['reviewedAt'], '1900-01-01')
        self.assertEqual(record['approvalNote'], self.note)
        self.assertEqual(record['sourceRevisionHash'], digest(self.source))
        self.assertEqual(record['sourceSnapshotId'], self.head['id'])
        self.assertEqual(record['decision'], 'accepted_unchanged')
        self.assertEqual(record['findings'][0]['state'], 'accepted_unchanged')
        self.assertEqual(version.content['missingClauses'], self.source['missingClauses'])
        for key in set(self.source) - {'legalStatus', 'completeParts'}:
            self.assertEqual(version.content[key], self.source[key], key)
        historical = TemplateDraftRevision.objects.using('enrolment').get()
        self.assertEqual(historical.content, self.source)
        self.assertEqual(historical.content_hash, digest(self.source))
        self.assertEqual(version.source_draft_snapshot_id, historical.pk)
        self.assertEqual(version.content_hash, digest(version.content))
        self.assertEqual(approved_terms(version)['template_hash'], version.content_hash)
        self.assertIsNotNone(phase9_api._version())
        raw = render_issued({'templateContent': version.content, 'termsVersion': version.content['termsVersion'],
                             'contractAnswers': {}}, issue_id='fictional-reviewed', issued_at=None)
        with fitz.open(stream=raw, filetype='pdf') as pdf:
            self.assertIn('FICTIONAL', ''.join(page.get_text() for page in pdf))
        self.assertFalse(TemplateDraft.objects.using('enrolment').exists())

    def test_all_explicit_review_and_concurrency_requirements_are_preserved(self):
        for changes, expected in [({'legalReviewConfirmed': False}, 400),
                ({'acceptReviewFindings': False}, 409), ({'reviewedParts': [1, 2, 3, 4]}, 409),
                ({'reviewedParts': [True, 2, 3, 4, 5]}, 409),
                ({'approvalNote': ''}, 409), ({'contentHash': '0' * 64}, 409), ({'revision': 2}, 409)]:
            with self.subTest(changes=changes):
                self.assertEqual(self.post(**changes).status_code, expected)
        self.assertFalse(TemplateVersion.objects.using('enrolment').exists())
        self.assertEqual(TemplateDraft.objects.using('enrolment').get().content, self.source)

    def test_permissions_csrf_and_editing_pause_cannot_be_bypassed(self):
        for confirmation_only in (False, True):
            for changes in ({'role': 'learner'}, {'subject_type': 'learner'}, {'is_active': False}):
                actor = SimpleNamespace(**{**vars(self.actor), **changes})
                self.assertEqual(self.post(actor=actor, confirmation_only=confirmation_only).status_code, 404)
            with patch.object(http_api, '_accesses_of', return_value={'tutor'}):
                self.assertEqual(self.post(confirmation_only=confirmation_only).status_code, 404)
            self.assertEqual(self.post(csrf=False, confirmation_only=confirmation_only).status_code, 403)
            with patch.dict(http_api.os.environ, {'CONTRACT_BUILDER_HISTORY_WRITES_ENABLED': '0'}):
                self.assertEqual(self.post(confirmation_only=confirmation_only).status_code, 503)
        self.assertFalse(TemplateVersion.objects.using('enrolment').exists())

    def test_unknown_or_genuinely_missing_text_is_not_eligible(self):
        changed = deepcopy(self.source)
        changed['missingClauses'].append('Clause 18 is missing')
        saved = templates.save_draft(changed, revision=1, base_version='new',
            content_hash=digest(self.source), actor=self.actor.email)
        response = self.post(revision=2, contentHash=saved['contentHash'])
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.post(confirmation_only=True, revision=2,
                                  contentHash=saved['contentHash']).status_code, 409)
        self.assertFalse(legal_review.assessment(changed)['canAcceptUnchanged'])
        changed = deepcopy(self.source); changed['termsParts'][4]['body'] = ''
        self.assertFalse(legal_review.assessment(changed)['canAcceptUnchanged'])
        changed = deepcopy(self.source); changed['termsParts'][0]['body'] += ' Wording changed'
        self.assertFalse(legal_review.assessment(changed)['canAcceptUnchanged'])

    def test_forged_draft_approval_evidence_is_rejected(self):
        changed = {**deepcopy(self.source), 'legalReviewDecision': {'decision': 'accepted_unchanged'}}
        with self.assertRaises(ContractConflict):
            templates.save_draft(changed, revision=1, base_version='new',
                                 content_hash=digest(self.source), actor=self.actor.email)

    def test_erasing_the_notice_does_not_avoid_the_findings_review(self):
        changed = deepcopy(self.source)
        changed['missingClauses'] = []
        changed['completeParts'] = [1, 2, 3, 4, 5]
        saved = templates.save_draft(changed, revision=1, base_version='new',
                                     content_hash=digest(self.source), actor=self.actor.email)
        self.assertEqual(self.post(revision=2, contentHash=saved['contentHash'],
                                  acceptReviewFindings=False).status_code, 409)
        self.assertFalse(TemplateVersion.objects.using('enrolment').exists())

    def test_published_review_is_bound_to_identity_time_and_exact_source(self):
        self.assertEqual(self.post().status_code, 201)
        for field, value in [('sourceRevisionHash', '0' * 64),
                              ('reviewedAt', '1900-01-01T00:00:00Z'),
                              ('reviewerEmail', 'other@example.test')]:
            version = TemplateVersion.objects.using('enrolment').get()
            version.content['legalReviewDecision'][field] = value
            version.content_hash = digest(version.content)
            with self.subTest(field=field), self.assertRaises(ContractConflict):
                approved_terms(version)
        version = TemplateVersion.objects.using('enrolment').get()
        version.source_draft_snapshot_id = None
        with self.assertRaises(ContractConflict):
            approved_terms(version)

    def test_acceptance_cannot_be_reused_or_relabelled_corrected(self):
        self.assertEqual(self.post().status_code, 201)
        self.assertEqual(self.post().status_code, 409)  # No duplicate publication.
        self.assertEqual(TemplateVersion.objects.using('enrolment').count(), 1)
        version = TemplateVersion.objects.using('enrolment').get()
        version.content['legalReviewDecision']['findings'][0]['state'] = 'corrected'
        version.content_hash = digest(version.content)
        with self.assertRaises(ContractConflict):
            approved_terms(version)
        new = templates.create_draft(actor=self.actor.email)
        self.assertNotIn('legalReviewDecision', new['content'])
        with self.assertRaises(ContractConflict):
            templates.publish_draft(revision=new['revision'], content_hash=new['contentHash'],
                                    approval_note=self.note, actor=self.actor.email)

    def test_acceptance_never_waives_other_mandatory_content(self):
        changed = deepcopy(self.source)
        changed['contractDeclarations'] = []
        self.profile['contractualHash'] = legal_review.contractual_hash(changed)
        saved = templates.save_draft(changed, revision=1, base_version='new',
                                     content_hash=digest(self.source), actor=self.actor.email)
        self.assertEqual(self.post(revision=2, contentHash=saved['contentHash']).status_code, 409)
        self.assertEqual(self.post(confirmation_only=True, revision=2,
                                  contentHash=saved['contentHash']).status_code, 409)
        self.assertFalse(TemplateVersion.objects.using('enrolment').exists())
