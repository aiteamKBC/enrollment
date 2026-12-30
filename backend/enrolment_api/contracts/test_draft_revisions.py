"""Synthetic Contract Builder revision lifecycle; no configured database writes."""
import copy
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import RequestFactory, TestCase
from django.conf import settings
from django.middleware.csrf import _get_new_csrf_string

from enrolment_api.document_templates.models import TemplateDraft, TemplateDraftRevision, TemplateVersion
from enrolment_api.document_templates.registry import digest
from enrolment_api.document_templates import views as generic_views
from . import http_api, template_management as templates
from .domain import ContractConflict
from .test_phase8 import fictional_content


class ContractDraftRevisionTests(TestCase):
    databases = {'default', 'enrolment'}

    def setUp(self):
        self.original = templates.blank_content()
        self.draft = TemplateDraft.objects.using('enrolment').create(
            template_id=templates.KEY, document_key=templates.KEY,
            base_version='new', revision=1, content=self.original,
            updated_by='Synthetic original author')

    def test_baseline_fork_save_compare_restore_and_noop(self):
        before = digest(self.original)
        baseline = templates.capture_baseline(expected_hash=before)
        self.assertEqual(baseline['contentHash'], before)
        self.assertEqual(templates.capture_baseline(expected_hash=before)['id'], baseline['id'])
        fork = templates.fork_working_revision(revision=1, content_hash=before, actor='Synthetic editor')
        self.assertEqual(fork['revision'], 2)
        self.assertEqual(fork['contentHash'], before)
        self.assertEqual(fork['draftSeriesId'], baseline['draftSeriesId'])
        changed = copy.deepcopy(self.original)
        changed['termsVersion'] = 'SYNTHETIC-TEST'
        saved = templates.save_draft(changed, revision=2, base_version='new',
                                     content_hash=before, actor='Synthetic editor')
        self.assertEqual(saved['revision'], 3)
        self.assertEqual(templates.save_draft(changed, revision=3, base_version='new',
            content_hash=saved['contentHash'], actor='Synthetic editor')['revision'], 3)
        comparison = templates.compare_revisions(baseline['id'], saved['snapshotId'])
        self.assertIn('termsVersion', comparison['changedKeys'])
        restored = templates.restore_revision(baseline['id'], revision=3,
            content_hash=saved['contentHash'], actor='Synthetic restorer')
        self.assertEqual(restored['revision'], 4)
        self.assertEqual(restored['contentHash'], before)
        self.assertEqual(templates.revision_detail(baseline['id'])['content'], self.original)
        self.assertEqual(templates.revision_detail(fork['snapshotId'])['content'], self.original)
        self.assertEqual(TemplateDraftRevision.objects.using('enrolment').count(), 4)

    def test_wrong_baseline_and_stale_writes_do_not_advance(self):
        with self.assertRaises(ContractConflict):
            templates.capture_baseline(expected_hash='0' * 64)
        self.assertEqual(TemplateDraftRevision.objects.using('enrolment').count(), 0)
        before = digest(self.original)
        templates.capture_baseline(expected_hash=before)
        templates.fork_working_revision(revision=1, content_hash=before, actor='Synthetic editor')
        with self.assertRaises(ContractConflict):
            templates.save_draft(self.original, revision=1, base_version='new',
                                 content_hash=before, actor='Stale editor')
        with self.assertRaises(ContractConflict):
            templates.publish_draft(revision=2, content_hash='0' * 64,
                                    approval_note='Synthetic review', actor='Stale editor')
        self.assertEqual(TemplateDraftRevision.objects.using('enrolment').count(), 2)
        self.assertEqual(TemplateVersion.objects.using('enrolment').count(), 0)

    def test_snapshot_hash_mismatch_blocks_reads_and_writes(self):
        baseline = templates.capture_baseline(expected_hash=digest(self.original))
        # The isolated SQLite runner has no PostgreSQL immutability trigger;
        # simulate storage corruption to exercise the application's hash check.
        TemplateDraftRevision.objects.using('enrolment').filter(pk=baseline['id']).update(
            content_hash='0' * 64)
        with self.assertRaises(ContractConflict):
            templates.revision_detail(baseline['id'])
        with self.assertRaises(ContractConflict):
            templates.fork_working_revision(revision=1, content_hash=digest(self.original),
                                            actor='Synthetic editor')
        self.assertEqual(TemplateDraftRevision.objects.using('enrolment').count(), 1)

    def test_unapproved_content_cannot_publish_or_delete_active_draft(self):
        before = digest(self.original)
        templates.capture_baseline(expected_hash=before)
        with self.assertRaises(ContractConflict):
            templates.publish_draft(revision=1, content_hash=before,
                                    approval_note='Synthetic review', actor='Synthetic editor')
        self.assertEqual(TemplateDraft.objects.using('enrolment').count(), 1)

    def test_publication_references_exact_saved_snapshot(self):
        before = digest(self.original)
        templates.capture_baseline(expected_hash=before)
        content = fictional_content()
        saved = templates.save_draft(content, revision=1, base_version='new',
                                     content_hash=before, actor='Synthetic editor')
        published = templates.publish_draft(revision=2, content_hash=saved['contentHash'],
            approval_note='Synthetic legal review for isolated test only', actor='Synthetic reviewer')
        version = TemplateVersion.objects.using('enrolment').get(pk=published['id'])
        self.assertEqual(str(version.source_draft_snapshot_id), saved['snapshotId'])
        self.assertFalse(TemplateDraft.objects.using('enrolment').filter(pk=templates.KEY).exists())
        self.assertEqual(TemplateDraftRevision.objects.using('enrolment').count(), 2)

    def test_discard_preserves_publication_and_rejects_retry_against_a_replacement_draft(self):
        baseline = templates.capture_baseline(expected_hash=digest(self.original))
        saved = templates.save_draft(fictional_content(), revision=1, base_version='new',
                                     content_hash=baseline['contentHash'], actor='Synthetic editor')
        published = templates.publish_draft(revision=saved['revision'], content_hash=saved['contentHash'],
            approval_note='Synthetic approval', actor='Synthetic reviewer')
        draft = templates.create_draft_from_version(published['id'], actor='Synthetic editor')
        expected = {'revision': draft['revision'], 'snapshot_id': draft['snapshotId'],
                    'content_hash': draft['contentHash']}
        templates.discard_draft(**expected)
        templates.discard_draft(**expected)
        self.assertIsNone(templates.overview()['draft'])
        self.assertEqual(templates.overview()['current']['id'], published['id'])
        self.assertEqual(templates.revision_detail(draft['snapshotId'])['content'], draft['content'])

        replacement = templates.create_draft_from_version(published['id'], actor='Synthetic editor')
        self.assertEqual(replacement['revision'], draft['revision'])
        self.assertEqual(replacement['contentHash'], draft['contentHash'])
        with self.assertRaises(ContractConflict):
            templates.discard_draft(**expected)
        self.assertEqual(templates.overview()['draft']['snapshotId'], replacement['snapshotId'])

    def test_discard_api_requires_csrf_and_admin_access(self):
        baseline = templates.capture_baseline(expected_hash=digest(self.original))
        data = json.dumps({'revision': 1, 'snapshotId': baseline['id'], 'contentHash': baseline['contentHash']})
        factory = RequestFactory()
        path = '/enrolment_api/contracts/admin/templates/'
        token = _get_new_csrf_string()
        allowed = factory.delete(path, data=data, content_type='application/json', HTTP_X_CSRFTOKEN=token)
        allowed.COOKIES[settings.CSRF_COOKIE_NAME] = token
        with patch.dict(http_api.os.environ, {'CONTRACT_BUILDER_HISTORY_WRITES_ENABLED': '1'}), \
             patch.object(http_api, 'runtime_database', return_value=True), \
             patch.object(http_api, 'admin_account', return_value=None) as account:
            self.assertEqual(http_api.admin_templates(allowed).status_code, 404)
            account.return_value = SimpleNamespace(email='synthetic-admin@example.test')
            denied = factory.delete(path, data=data, content_type='application/json')
            self.assertEqual(http_api.admin_templates(denied).status_code, 403)
            self.assertIsNotNone(templates.overview()['draft'])
            response = http_api.admin_templates(allowed)
            self.assertEqual(response.status_code, 200, response.content)
            self.assertTrue(json.loads(response.content)['discarded'])
            self.assertIsNone(templates.overview()['draft'])

    def test_failed_active_advance_rolls_back_new_snapshot(self):
        before = digest(self.original)
        templates.capture_baseline(expected_hash=before)
        changed = {**self.original, 'termsVersion': 'SYNTHETIC'}
        with patch.object(templates, '_advance', side_effect=RuntimeError('Synthetic failure')):
            with self.assertRaises(RuntimeError):
                templates.save_draft(changed, revision=1, base_version='new',
                                     content_hash=before, actor='Synthetic editor')
        self.assertEqual(TemplateDraftRevision.objects.using('enrolment').count(), 1)
        self.assertEqual(TemplateDraft.objects.using('enrolment').get(pk=templates.KEY).revision, 1)

    def test_generic_delete_cannot_reach_contract(self):
        token = _get_new_csrf_string()
        request = RequestFactory().delete('/enrolment_api/document-templates/contract-of-services/',
            data=json.dumps({'revision': 1, 'baseVersion': 'new'}), content_type='application/json',
            HTTP_X_CSRFTOKEN=token)
        request.COOKIES[settings.CSRF_COOKIE_NAME] = token
        request.user = SimpleNamespace(is_authenticated=True, is_staff=True)
        with patch.object(generic_views.service, 'ready', return_value=True):
            result = generic_views.template(request, identifier=templates.KEY)
        self.assertEqual(result.status_code, 404)
        self.assertTrue(TemplateDraft.objects.using('enrolment').filter(pk=templates.KEY).exists())

    def test_contract_revision_api_rejects_unprivileged_reader(self):
        request = RequestFactory().get('/enrolment_api/contracts/admin/templates/revisions/')
        request.login_account = SimpleNamespace(role='learner', subject_type='learner', is_active=True)
        with patch.object(http_api, 'runtime_database', return_value=True):
            response = http_api.admin_template_revisions(request)
        self.assertEqual(response.status_code, 404)

    def test_admin_revision_api_and_csrf(self):
        before = digest(self.original)
        templates.capture_baseline(expected_hash=before)
        actor = SimpleNamespace(email='synthetic-admin@example.test')
        token = _get_new_csrf_string()
        factory = RequestFactory()
        request = factory.post('/enrolment_api/contracts/admin/templates/revisions/fork/',
            data=json.dumps({'revision': 1, 'contentHash': before}), content_type='application/json',
            HTTP_X_CSRFTOKEN=token)
        request.COOKIES[settings.CSRF_COOKIE_NAME] = token
        with patch.dict(http_api.os.environ, {'CONTRACT_BUILDER_HISTORY_WRITES_ENABLED': '1'}), \
             patch.object(http_api, 'runtime_database', return_value=True), \
             patch.object(http_api, 'admin_account', return_value=actor):
            response = http_api.admin_template_fork(request)
            self.assertEqual(response.status_code, 201, response.content)
            history = http_api.admin_template_revisions(factory.get(
                '/enrolment_api/contracts/admin/templates/revisions/'))
        self.assertEqual(len(json.loads(history.content)['results']), 2)
        denied = factory.post('/enrolment_api/contracts/admin/templates/revisions/fork/',
            data=json.dumps({'revision': 2, 'contentHash': before}), content_type='application/json')
        with patch.dict(http_api.os.environ, {'CONTRACT_BUILDER_HISTORY_WRITES_ENABLED': '1'}), \
             patch.object(http_api, 'runtime_database', return_value=True), \
             patch.object(http_api, 'admin_account', return_value=actor):
            self.assertEqual(http_api.admin_template_fork(denied).status_code, 403)

    def test_builder_write_gate_defaults_off(self):
        request = RequestFactory().post('/enrolment_api/contracts/admin/templates/revisions/fork/',
            data='{}', content_type='application/json')
        actor = SimpleNamespace(email='synthetic-admin@example.test')
        token = _get_new_csrf_string()
        request.META['HTTP_X_CSRFTOKEN'] = token
        request.COOKIES[settings.CSRF_COOKIE_NAME] = token
        with patch.dict(http_api.os.environ, {'CONTRACT_BUILDER_HISTORY_WRITES_ENABLED': '0'}), \
             patch.object(http_api, 'runtime_database', return_value=True), \
             patch.object(http_api, 'admin_account', return_value=actor):
            self.assertEqual(http_api.admin_template_fork(request).status_code, 503)
        self.assertEqual(TemplateDraftRevision.objects.using('enrolment').count(), 0)
