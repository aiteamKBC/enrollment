"""Isolated consent/manifest checks; no Microsoft or shared database writes."""
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.http import JsonResponse
from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone

from enrolment_api.ilr_finalisation import PAPERWORK_DECLARATION
from enrolment_api.models import WizardIlrLearnerDetails
from learner_api.models import EnrolmentReview, EnrolmentUser
from . import revisions, service, test_revisions as fixtures, test_templates as helpers
from .bulk_sign import DECLARATION, bulk_sign
from .models import LearnerDocumentRevision, RenderHistory
from .registry import seed


class BulkSignTests(TestCase):
    databases = {'default', 'enrolment'}

    def setUp(self):
        self.learner = EnrolmentUser.all_learners.using('default').create(
            id=82001, learner_type='apprenticeship', username='Synthetic Learner',
            email='synthetic-bulk@example.test')
        self.account = SimpleNamespace(pk=12, is_active=True, role='learner', subject_id=82001)
        self.factory = RequestFactory()
        self.items = [{'key': 'training-plan', 'title': 'Training Plan', 'issueId': 'issue-1',
                       'revisionId': None, 'version': 1, 'checksum': 'a', 'sourceId': '1',
                       'party': 'apprentice', 'sourceUpdatedAt': '2026-12-16T12:00:00Z'}]

    def request(self, method='get', data=None, account=None):
        method_fn = getattr(self.factory, method)
        request = method_fn('/bulk-sign/', data=json.dumps(data or {}) if method == 'post' else None,
                            content_type='application/json') if method == 'post' else method_fn('/bulk-sign/')
        request._dont_enforce_csrf_checks = True
        request.login_account = account or self.account
        return request

    def test_manifest_is_bound_to_exact_versions_and_fresh_consent(self):
        with patch('enrolment_api.document_templates.bulk_sign._current', return_value=self.items), \
             patch('enrolment_api.document_templates.bulk_sign._signature', return_value='valid-mark'):
            response = bulk_sign(self.request(), self.learner.pk)
        data = json.loads(response.content)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data['declaration'], DECLARATION)
        self.assertEqual(data['documents'][0]['version'], 1)
        self.assertTrue(data['manifest'])

    def test_missing_ilr_signature_does_not_offer_batch_token(self):
        with patch('enrolment_api.document_templates.bulk_sign._current', return_value=self.items), \
             patch('enrolment_api.document_templates.bulk_sign._signature', return_value=''):
            data = json.loads(bulk_sign(self.request(), self.learner.pk).content)
        self.assertFalse(data['signatureReady'])
        self.assertIsNone(data['manifest'])

    def test_other_learner_cannot_read_or_sign(self):
        foreign = SimpleNamespace(pk=13, is_active=True, role='learner', subject_id=82002)
        self.assertEqual(bulk_sign(self.request(account=foreign), self.learner.pk).status_code, 403)
        self.assertEqual(bulk_sign(self.request('post', {'consent': True}, foreign), self.learner.pk).status_code, 403)

    def test_changed_versions_reject_old_manifest_before_any_signature(self):
        with patch('enrolment_api.document_templates.bulk_sign._current', return_value=self.items), \
             patch('enrolment_api.document_templates.bulk_sign._signature', return_value='valid-mark'):
            manifest = json.loads(bulk_sign(self.request(), self.learner.pk).content)['manifest']
        with patch('enrolment_api.document_templates.bulk_sign._current', return_value=[{**self.items[0], 'checksum': 'b'}]), \
             patch('enrolment_api.document_templates.bulk_sign._signature', return_value='valid-mark'), \
             patch('enrolment_api.document_templates.bulk_sign.revisions.source_api') as signer:
            result = bulk_sign(self.request('post', {'manifest': manifest, 'consent': True}), self.learner.pk)
        self.assertEqual(result.status_code, 409)
        signer.assert_not_called()

    def test_valid_manifest_uses_existing_signer_and_records_version_consent(self):
        with patch('enrolment_api.document_templates.bulk_sign._current', return_value=self.items), \
             patch('enrolment_api.document_templates.bulk_sign._signature', return_value='data:image/png;base64,synthetic'):
            manifest = json.loads(bulk_sign(self.request(), self.learner.pk).content)['manifest']
            def sign(request, **_kwargs):
                self.assertEqual(json.loads(request.body)['party'], 'apprentice')
                return JsonResponse({'document': {'signed': True}})
            with patch('enrolment_api.document_templates.bulk_sign.revisions.source_api', return_value=(None, None, sign)), \
                 patch('enrolment_api.document_templates.bulk_sign.revisions.source_record', return_value=SimpleNamespace()), \
                 patch('enrolment_api.document_templates.bulk_sign.RenderHistory.objects.create') as audit:
                result = bulk_sign(self.request('post', {'manifest': manifest, 'consent': True}), self.learner.pk)
        self.assertEqual((result.status_code, json.loads(result.content)['count']), (200, 1))
        self.assertEqual(audit.call_args.kwargs['payload']['version'], 1)
        self.assertEqual(audit.call_args.kwargs['payload']['declaration'], DECLARATION)

    def test_signer_failure_returns_conflict_without_consent_audit(self):
        with patch('enrolment_api.document_templates.bulk_sign._current', return_value=self.items), \
             patch('enrolment_api.document_templates.bulk_sign._signature', return_value='data:image/png;base64,synthetic'):
            manifest = json.loads(bulk_sign(self.request(), self.learner.pk).content)['manifest']
            with patch('enrolment_api.document_templates.bulk_sign.revisions.source_api',
                       return_value=(None, None, lambda request, **kw: JsonResponse({'error': 'locked'}, status=409))), \
                 patch('enrolment_api.document_templates.bulk_sign.revisions.source_record', return_value=SimpleNamespace()), \
                 patch('enrolment_api.document_templates.bulk_sign.RenderHistory.objects.create') as audit:
                result = bulk_sign(self.request('post', {'manifest': manifest, 'consent': True}), self.learner.pk)
        self.assertEqual(result.status_code, 409)
        audit.assert_not_called()

    def test_second_signer_failure_rolls_back_first_signer_write(self):
        items = [self.items[0], {**self.items[0], 'key': 'written-agreement',
                 'issueId': 'issue-2', 'party': 'learner'}]
        with patch('enrolment_api.document_templates.bulk_sign._current', return_value=items), \
             patch('enrolment_api.document_templates.bulk_sign._signature', return_value='synthetic-mark'):
            manifest = json.loads(bulk_sign(self.request(), self.learner.pk).content)['manifest']
            calls = []
            def sign(_request, **_kwargs):
                calls.append(True)
                if len(calls) == 1:
                    EnrolmentUser.all_learners.filter(pk=self.learner.pk).update(username='Signed first')
                    return JsonResponse({'document': {'signed': True}})
                return JsonResponse({'error': 'Second document unavailable'}, status=409)
            with patch('enrolment_api.document_templates.bulk_sign.revisions.source_api',
                       return_value=(None, None, sign)), \
                 patch('enrolment_api.document_templates.bulk_sign.revisions.source_record',
                       return_value=SimpleNamespace()), \
                 patch('enrolment_api.document_templates.bulk_sign.RenderHistory.objects.create'):
                result = bulk_sign(self.request('post', {'manifest': manifest, 'consent': True}), self.learner.pk)
        self.learner.refresh_from_db()
        self.assertEqual(result.status_code, 409)
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.learner.username, 'Synthetic Learner')


@override_settings(DOCUMENT_TEMPLATES_ENABLED=True, DOCUMENT_REVISIONS_ENABLED=True,
                   DOCUMENT_BRANDED_PDF_ENABLED=False)
class BulkSignPersistenceTests(TestCase):
    """The real issue and signer paths share one isolated transaction."""
    databases = {'default', 'enrolment'}
    setUp = helpers.TemplateWorkflowTests.setUp
    request = helpers.TemplateWorkflowTests.request
    payload = helpers.TemplateWorkflowTests.payload
    result = helpers.TemplateWorkflowTests.payload
    save = helpers.TemplateWorkflowTests.save
    publish = helpers.TemplateWorkflowTests.publish
    draft = fixtures.RevisionTests.draft

    def batch_request(self, method='GET', data=None):
        request = self.factory.generic(method, '/bulk-sign/', data=json.dumps(data or {}),
                                       content_type='application/json')
        request.user = SimpleNamespace(is_authenticated=False)
        request.login_account = SimpleNamespace(pk=12, role='learner', is_active=True,
                                                subject_type='learner', subject_id=self.learner.pk)
        request._dont_enforce_csrf_checks = True
        return request

    @patch('coach_api.models.CoachCalendarEvent.objects')
    def test_three_real_issued_documents_sign_without_reusable_signature_column(self, events):
        events.filter.return_value.order_by.return_value.values_list.return_value.first.return_value = None
        keys = ('apprenticeship-agreement', 'training-plan', 'written-agreement')
        source_rows = {}
        for key in keys:
            self.publish(seed(key))
            model, _, _ = revisions.source_api(key)
            source = model.objects.create(learner_kind='apprenticeship', learner_id=self.learner.pk)
            service.bind_issue(key, source, self.learner, revisions.serialize_source(key, source, self.learner))
            draft = self.draft(source, key)
            revision = LearnerDocumentRevision.objects.get(pk=draft['revision']['id'])
            revisions.discard(revision, 'Synthetic Admin', revision.edit_version)
            source_rows[key] = source
        WizardIlrLearnerDetails.objects.create(
            learner_kind='apprenticeship', learner_id=self.learner.pk,
            ilr_finalised_at=timezone.now(), ilr_finalised_by=12,
            ilr_signed_snapshot={'personalDetails': {
                'signature': fixtures.MARK, 'signatureDeclaration': {
                    'text': PAPERWORK_DECLARATION, 'confirmedAt': timezone.now().isoformat()}},
                'ilrDetails': {}, 'finalisedAt': timezone.now().isoformat()})
        offered = self.result(bulk_sign(self.batch_request(), self.learner.pk))
        self.assertEqual([row['key'] for row in offered['documents']], list(keys))
        with patch('learner_api.apprenticeship_agreement.advance_learner', return_value=None), \
             patch('learner_api.training_plan_document.advance_learner', return_value=None), \
             patch('learner_api.written_agreement.advance_learner', return_value=None):
            signed = self.result(bulk_sign(self.batch_request('POST', {
                'manifest': offered['manifest'], 'consent': True}), self.learner.pk))
        self.assertEqual(signed['count'], 3)
        self.assertEqual(RenderHistory.objects.filter(payload__kind='bulk-consent-v1').count(), 3)
        for key, row in source_rows.items():
            row.refresh_from_db()
            party = 'learner' if key == 'written-agreement' else 'apprentice'
            self.assertEqual(getattr(row, f'{party}_signature'), fixtures.MARK)
            self.assertFalse(row.employer_signature)
            if hasattr(row, 'provider_signature'):
                self.assertFalse(row.provider_signature)
        self.assertEqual(self.result(bulk_sign(self.batch_request(), self.learner.pk))['documents'], [])
        self.assertEqual(bulk_sign(self.batch_request('POST', {
            'manifest': offered['manifest'], 'consent': True}), self.learner.pk).status_code, 409)

    @patch('learner_api.learning_plan.promote_to_delivery_if_ready', return_value=None)
    def test_completed_review_joins_exact_version_batch_without_signing_other_parties(self, _promote):
        key = 'review-eligibility'
        self.publish(seed(key))
        review = EnrolmentReview.objects.create(
            event_key='synthetic-bulk-review-eligibility', review_type='eligibility-review',
            review_label='Eligibility Review & FS Discussion', learner_kind='apprenticeship',
            learner_id=self.learner.pk, learner_name=self.learner.username,
            learner_email=self.learner.email, status=EnrolmentReview.STATUS_COMPLETED,
            form_completed=True)
        service.bind_issue(key, review, self.learner, revisions.serialize_source(key, review, self.learner))
        WizardIlrLearnerDetails.objects.create(
            learner_kind='apprenticeship', learner_id=self.learner.pk,
            ilr_finalised_at=timezone.now(), ilr_finalised_by=12,
            ilr_signed_snapshot={'personalDetails': {
                'signature': fixtures.MARK, 'signatureDeclaration': {
                    'text': PAPERWORK_DECLARATION, 'confirmedAt': timezone.now().isoformat()}},
                'ilrDetails': {}, 'finalisedAt': timezone.now().isoformat()})
        offered = self.result(bulk_sign(self.batch_request(), self.learner.pk))
        self.assertEqual([(item['key'], item['eventKey']) for item in offered['documents']],
                         [(key, review.event_key)])
        signed = self.result(bulk_sign(self.batch_request('POST', {
            'manifest': offered['manifest'], 'consent': True}), self.learner.pk))
        self.assertEqual(signed['count'], 1)
        review.refresh_from_db()
        self.assertEqual(review.learner_signature, fixtures.MARK)
        self.assertFalse(review.admin_signature)
        self.assertFalse(review.employer_signature)
        self.assertEqual(RenderHistory.objects.filter(payload__kind='bulk-consent-v1').count(), 1)
        self.assertEqual(self.result(bulk_sign(self.batch_request(), self.learner.pk))['documents'], [])
