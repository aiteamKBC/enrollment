"""CV import using synthetic records and a stubbed model and blob extraction."""
import json
import os
from types import SimpleNamespace
from unittest.mock import patch

from django.test import RequestFactory, TestCase, override_settings

from . import tests_plr_pdf_preview as preview_tests
from .models import ExtendedIlr, WizardCvJob, WizardPlrRecord
from .cv_job_documents import cv_documents, delete_cv_document
from .plr_cv_import import IMPORT_REVISION, IMPORT_STATE, confirm_plr_cv_name, plr_cv_import
from .plr_record_changes import DELETED_KEY, IMPORT_KEY
from .wizard_steps import read_plr


@override_settings(OPENAI_API_KEY='synthetic', AZURE_APPROVED_CONTAINER='approved')
class CvPlrImportTests(TestCase):
    databases = {'default', 'enrolment'}
    setUp = preview_tests.PdfPreviewTests.setUp

    def upload(self, doc_id='cv-1'):
        doc = {'id': doc_id, 'docKind': 'cv', 'container': 'approved', 'blobName': f'{doc_id}.pdf',
               'path': f'approved/{doc_id}.pdf', 'filename': 'Synthetic CV.pdf', 'scanResult': 'clean'}
        row, _ = WizardCvJob.objects.get_or_create(**self.scope)
        row.documents = [*row.documents, doc]
        row.save(update_fields=['documents'])

    def request(self, owner=None, csrf=True, doc_id='cv-1', role='learner', review_id=None, list_documents=False, remove=False):
        query = f'?document={doc_id}' if doc_id else ''
        request = (RequestFactory().get('/cv-documents/') if list_documents else RequestFactory().post(
            f'/plr-cv-import/{query}', {'reviewId': review_id} if review_id is not None else {'records': 'forged'},
            content_type='application/json',
        ))
        if remove:
            request = RequestFactory().delete('/cv-documents/')
        request._dont_enforce_csrf_checks = csrf
        request.login_account = SimpleNamespace(id=9, role=role, is_active=True, subject_type='learner' if role == 'learner' else 'staff',
                                               subject_id=self.learner.pk if owner is None else owner)
        with (patch.dict(os.environ, {'ENROLMENT_API_REQUIRE_AUTH': '1', 'CV_PLR_AI_ENABLED': '1'}),
              patch('enrolment_api.auth._accesses_of', return_value={'enrolment'}),
              patch('enrolment_api.plr_uln._accesses_of', return_value={'enrolment'}),
              patch('enrolment_api.cv_job_documents.azure_configured', return_value=False)):
            scope = {'kind': 'apprenticeship', 'learner_id': self.learner.pk}
            if list_documents:
                return cv_documents(request, **scope)
            if review_id is not None:
                return confirm_plr_cv_name(request, file_id=doc_id, **scope)
            if remove:
                return delete_cv_document(request, file_id=doc_id, **scope)
            return plr_cv_import(request, **scope)

    @patch('enrolment_api.plr_cv_import.OpenAI')
    @patch('enrolment_api.plr_cv_import.extract_approved_cv')
    def test_import_reads_saved_cv_and_keeps_source_without_duplicate_or_forged_rows(self, extract, openai):
        self.upload()
        extract.return_value = SimpleNamespace(status='ready', extracted_text=f'{self.learner.username}\nBA History, Synthetic College (2018–2020)')
        qualification = {'subject': 'History', 'qualificationType': 'BA', 'placeOfStudy': 'Synthetic College',
                         'excerpt': 'BA History, Synthetic College', 'startDate': '2018', 'endDate': '2020',
                         'awardDate': '2020-01-01'}
        response = openai.return_value.__enter__.return_value.responses.create
        response.return_value = SimpleNamespace(status='completed', output_text=json.dumps({'candidateName': self.learner.username, 'qualifications': [
            qualification, {**qualification, 'subject': 'Law', 'excerpt': 'BA Law'},
        ]}))

        result = self.request()
        self.assertEqual(result.status_code, 200, result.content)
        [record] = json.loads(result.content)['records']
        self.assertEqual((record['subject'], record['source'], record['sourceFilename']), ('History', 'CV', 'Synthetic CV.pdf'))
        self.assertEqual((record['awardDate'], record['credits'], record['grade']), ('', None, ''))
        self.assertEqual((record['startDate'], record['endDate']), ('', ''))
        self.assertFalse(response.call_args.kwargs['store'])
        self.assertEqual(read_plr('apprenticeship', self.learner.pk)['uln'], '1234509876')
        self.assertEqual(WizardPlrRecord.objects.filter(**self.scope).count(), 2)
        stored = ExtendedIlr.objects.get(**self.scope).wizard_draft
        self.assertEqual(stored['personalDetails']['signature'], 'existing')
        self.assertEqual(stored[IMPORT_KEY][record['id']]['documentId'], 'cv-1')
        self.assertNotIn('excerpt', stored[IMPORT_KEY][record['id']])

        self.assertEqual(json.loads(self.request().content)['records'], [record])
        response.assert_called_once()
        self.upload('cv-2')
        [replacement] = json.loads(self.request(doc_id='cv-2').content)['records']
        self.assertNotEqual(replacement['id'], record['id'])
        self.assertEqual(replacement['subject'], record['subject'])
        self.assertEqual(WizardPlrRecord.objects.filter(**self.scope).count(), 3)

        row = ExtendedIlr.objects.get(**self.scope)
        row.wizard_draft[DELETED_KEY] = {replacement['id']: {'evidence': []}}
        row.save(update_fields=['wizard_draft'])
        WizardPlrRecord.objects.filter(record_ref=replacement['id']).delete()
        self.upload('cv-3')
        self.assertEqual(json.loads(self.request(doc_id='cv-3').content)['records'], [])
        self.assertEqual(WizardPlrRecord.objects.filter(**self.scope).count(), 2)

    @patch('enrolment_api.plr_cv_import.extract_approved_cv')
    @patch('enrolment_api.plr_cv_import._read_qualifications')
    def test_submitted_cv_can_be_imported_by_an_enrolment_admin_only(self, read, extract):
        self.upload()
        cv_row = WizardCvJob.objects.get(**self.scope)
        cv_row.documents[0][IMPORT_STATE] = {'status': 'empty', 'revision': 2}
        cv_row.save(update_fields=['documents'])
        self.learner.onboarding_status = 'Submitted'
        self.learner.save(update_fields=['onboarding_status'])
        extract.return_value = SimpleNamespace(status='ready', extracted_text='BA History, Synthetic College')
        read.return_value = self.learner.username, [{
            'subject': 'History', 'qualificationType': 'BA', 'placeOfStudy': 'Synthetic College',
            'level': '', 'awardDate': '', 'credits': None, 'grade': '', 'startDate': '', 'endDate': '',
        }]

        self.assertEqual(json.loads(self.request().content)['status'], 'locked')
        extract.assert_not_called()
        result = self.request(role='admin')
        self.assertEqual(result.status_code, 200, result.content)
        [qualification] = json.loads(result.content)['records']
        self.assertEqual((qualification['subject'], qualification['source']), ('History', 'CV'))
        self.assertEqual(json.loads(self.request().content)['records'], [qualification])
        extract.assert_called_once()

    @patch('enrolment_api.plr_cv_import.extract_approved_cv')
    def test_rejects_other_learners_and_checks_the_file_is_still_approved(self, extract):
        self.upload()
        self.assertEqual(self.request(owner=self.learner.pk + 1).status_code, 404)
        self.assertEqual(self.request(csrf=False).status_code, 403)
        self.assertEqual(json.loads(self.request(doc_id='unknown').content)['status'], 'skipped')
        extract.assert_not_called()

        def removed_during_check(*args):
            WizardCvJob.objects.filter(**self.scope).update(documents=[])
            return SimpleNamespace(status='ready', extracted_text='BA History')

        extract.side_effect = removed_during_check
        with patch('enrolment_api.plr_cv_import._read_qualifications', return_value=(self.learner.username, [{'subject': 'History'}])):
            self.assertEqual(json.loads(self.request().content)['status'], 'skipped')
        self.assertEqual(WizardPlrRecord.objects.filter(**self.scope).count(), 1)

    @patch('enrolment_api.plr_cv_import.OpenAI')
    @patch('enrolment_api.plr_cv_import.extract_approved_cv')
    def test_name_mismatch_requires_scoped_admin_confirmation_before_import(self, extract, openai):
        self.upload('cv-other')
        self.upload()
        extract.return_value = SimpleNamespace(status='ready', extracted_text='Jamie Example\nBA History, Synthetic College')
        response = openai.return_value.__enter__.return_value.responses.create
        response.return_value = SimpleNamespace(status='completed', output_text=json.dumps({
            'candidateName': 'Jamie Example', 'qualifications': [{
                'subject': 'History', 'qualificationType': 'BA', 'placeOfStudy': 'Synthetic College', 'excerpt': 'BA History',
            }],
        }))

        learner_result = json.loads(self.request().content)
        self.assertEqual(learner_result, {'status': 'name_unconfirmed', 'records': [], 'nameCheck': {
            'documentId': 'cv-1', 'cvNameUnconfirmed': True,
        }, 'recordsCurrent': True, 'current': True})
        [_, learner_doc] = json.loads(self.request(list_documents=True).content)['results']
        self.assertTrue(learner_doc['cvNameUnconfirmed'])
        self.assertNotIn('cvNameReview', learner_doc)
        [_, admin_doc] = json.loads(self.request(list_documents=True, role='admin').content)['results']
        review = admin_doc['cvNameReview']
        self.assertEqual((review['detectedName'], review['learnerName']), ('Jamie Example', self.learner.username))
        review_id = review['reviewId']
        self.assertEqual(json.loads(self.request(role='admin').content)['nameCheck']['cvNameReview'], review)
        self.assertEqual(self.request(review_id=review_id).status_code, 403)
        self.assertEqual(self.request(role='admin', review_id=review_id, csrf=False).status_code, 403)
        self.assertEqual(self.request(role='admin', review_id=review_id, doc_id='cv-other').status_code, 409)
        self.assertEqual(self.request(role='admin', review_id='stale').status_code, 409)
        self.assertEqual(WizardPlrRecord.objects.filter(**self.scope).count(), 1)

        confirmed = self.request(role='admin', review_id=review_id)
        self.assertEqual(confirmed.status_code, 200, confirmed.content)
        [qualification] = json.loads(confirmed.content)['records']
        self.assertEqual((qualification['subject'], qualification['source']), ('History', 'CV'))
        self.assertFalse(json.loads(confirmed.content)['nameCheck']['cvNameUnconfirmed'])
        self.assertEqual(json.loads(self.request(role='admin', review_id=review_id).content)['records'], [qualification])
        self.assertEqual(WizardPlrRecord.objects.filter(**self.scope).count(), 2)
        state = WizardCvJob.objects.get(**self.scope).documents[-1][IMPORT_STATE]
        self.assertEqual(state['nameConfirmation']['confirmedBy'], '9')
        self.assertNotIn('qualifications', state)
        response.assert_called_once()

    @patch('enrolment_api.plr_cv_import.extract_approved_cv')
    @patch('enrolment_api.plr_cv_import._read_qualifications')
    def test_replacement_empty_scan_and_cv_deletion_keep_the_plr_in_sync(self, read, extract):
        self.upload()
        extract.return_value = SimpleNamespace(status='ready', extracted_text='Education')
        history = {'subject': 'History', 'qualificationType': 'BA', 'placeOfStudy': 'College',
                   'level': '', 'awardDate': '', 'credits': None, 'grade': '', 'startDate': '', 'endDate': ''}
        read.return_value = self.learner.username, [history]
        [first] = json.loads(self.request().content)['records']

        row = WizardCvJob.objects.get(**self.scope)
        row.documents[0][IMPORT_STATE] = {'status': 'empty', 'revision': IMPORT_REVISION}
        row.save(update_fields=['documents'])
        cached = json.loads(self.request().content)
        self.assertEqual((cached['status'], cached['records']), ('ready', [first]))

        self.upload('cv-2')
        read.return_value = self.learner.username, [{**history, 'subject': 'Accounting'}]
        [second] = json.loads(self.request(doc_id='cv-2').content)['records']
        self.assertEqual(second['subject'], 'Accounting')
        self.assertEqual([record['subject'] for record in read_plr('apprenticeship', self.learner.pk)['records']],
                         ['Keep this qualification', 'Accounting'])

        self.upload('cv-empty')
        read.return_value = self.learner.username, []
        empty = json.loads(self.request(doc_id=None).content)
        self.assertEqual((empty['status'], empty['records'], empty['recordsCurrent']), ('empty', [], True))
        self.assertEqual(self.request(doc_id='cv-empty', remove=True).status_code, 200)
        self.assertEqual(json.loads(self.request(doc_id=None).content)['records'], [second])
        self.assertEqual(self.request(doc_id='cv-2', remove=True).status_code, 200)
        self.assertEqual(json.loads(self.request(doc_id=None).content)['records'], [first])
        self.assertEqual(self.request(remove=True).status_code, 200)
        last = json.loads(self.request(doc_id=None).content)
        self.assertEqual((last['records'], last['recordsCurrent']), ([], True))
        self.assertEqual([record['subject'] for record in read_plr('apprenticeship', self.learner.pk)['records']],
                         ['Keep this qualification'])
        self.assertEqual(extract.call_count, 3)
