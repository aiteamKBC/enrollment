"""CV/Job Description step: documents stored in Azure with their path on the
Wizard_Cv_Job row, and the redesigned questions saved to their own columns.

SimpleTestCase with the ORM and the Azure SDK mocked: no query ever reaches a
database and no blob is written.
"""
import json
import os
import uuid
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, SimpleTestCase, override_settings

from enrolment_api import cv_job_documents as view
from enrolment_api import wizard_steps

BASE = "/enrolment_api/wizard/apprenticeship/41/cv-documents/"
AZURE = dict(
    AZURE_STORAGE_ACCOUNT="acct", AZURE_STORAGE_KEY="key",
    AZURE_QUARANTINE_CONTAINER="evidence-quarantine",
    AZURE_APPROVED_CONTAINER="evidence-approved",
    AZURE_REJECTED_CONTAINER="evidence-rejected",
    OPENAI_API_KEY="",
)


def _row(items=None):
    return SimpleNamespace(documents=items if items is not None else [], save=MagicMock(),
                           gcse_english=None, gcse_maths=None, functional_skills_enrol=None)


@override_settings(**AZURE)
class CvDocumentTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        learner_model = MagicMock()
        learner_model.objects.filter.return_value.exists.return_value = True
        self.learner = learner_model
        self.model = MagicMock()
        patches = [
            patch.dict(os.environ, {"ENROLMENT_API_REQUIRE_AUTH": "0"}),
            patch.dict(view.KINDS, {"apprenticeship": learner_model}),
            patch.object(view, "WizardCvJob", self.model),
            patch.object(view.transaction, "atomic", lambda **_: nullcontext()),
            patch.object(view.uploads, "upload_to_quarantine"),
            patch.object(view.uploads, "move_blob"),
            patch.object(view.uploads, "delete_blob"),
            patch.object(view.transaction, "on_commit", lambda callback, **_: callback()),
        ]
        mocks = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)
        self.upload, self.move, self.delete = mocks[4:7]

    def _post(self, doc_kind="cv", name="cv.pdf", content_type="application/pdf"):
        request = self.factory.post(BASE, data={
            "doc_kind": doc_kind, "file": SimpleUploadedFile(name, b"%PDF", content_type=content_type),
        })
        return view.cv_documents(request, kind="apprenticeship", learner_id=41)

    def test_upload_is_stored_in_azure_with_its_path_and_kind_on_the_cv_row(self):
        row = _row()
        self.model.objects.select_for_update.return_value.get_or_create.return_value = (row, False)

        response = self._post("gcse-maths", "maths.png", "image/png")

        self.assertEqual(response.status_code, 201, response.content)
        blob_name = self.upload.call_args.args[1]
        self.assertTrue(blob_name.startswith("apprenticeship/41/cv-job/gcse-maths/"))
        self.move.assert_called_once_with("evidence-quarantine", "evidence-approved", blob_name)
        [item] = row.documents
        self.assertEqual(item["docKind"], "gcse-maths")
        self.assertEqual(item["path"], f"https://acct.blob.core.windows.net/evidence-approved/{blob_name}")
        row.save.assert_called_once_with(update_fields=["documents", "updated_at"])
        self.assertIn(b'"docKind": "gcse-maths"', response.content)
        self.assertNotIn(b"blob.core.windows.net", response.content)

    def test_an_unknown_document_kind_is_refused_before_upload(self):
        self.assertEqual(self._post("passport").status_code, 400)
        self.upload.assert_not_called()

    def test_same_gcse_file_can_be_uploaded_independently_for_each_subject(self):
        from .tests_gcse_evidence import NAME, certificate

        data = certificate(('English Language', 'C'), ('Mathematics', '4'))
        self.learner.objects.filter.return_value.values_list.return_value.first.return_value = NAME
        self.learner.objects.select_for_update.return_value.filter.return_value.only.return_value.first.return_value = (
            SimpleNamespace(username=NAME, onboarding_status='Draft')
        )
        row = _row()
        self.model.objects.select_for_update.return_value.get_or_create.return_value = (row, False)
        for subject, grade in (('gcse-english', 'C'), ('gcse-maths', '4')):
            request = self.factory.post(BASE, data={
                'doc_kind': subject,
                'file': SimpleUploadedFile('certificate.pdf', data, content_type='application/pdf'),
            })
            response = view.cv_documents(request, kind='apprenticeship', learner_id=41)
            self.assertEqual(response.status_code, 201, response.content)
            results = json.loads(response.content)['gcseResults']
            self.assertEqual({key: value['grade'] for key, value in results.items()}, {subject: grade})
        self.assertEqual(self.upload.call_count, 2)
        english, maths = row.documents
        self.assertNotEqual(english['blobName'], maths['blobName'])
        self.model.objects.select_for_update.return_value.filter.return_value.first.return_value = row
        response = view.delete_cv_document(self.factory.delete(BASE + '?subject=gcse-english'),
                                          kind='apprenticeship', learner_id=41, file_id=english['id'])
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(row.documents, [maths])
        self.delete.assert_called_once_with('evidence-approved', english['blobName'])

    def test_cv_upload_preserves_existing_documents_and_versioned_extractions(self):
        previous = {"id": str(uuid.uuid4()), "docKind": "cv", "filename": "previous.pdf",
                    "container": "evidence-approved", "blobName": "synthetic/previous.pdf"}
        row = _row([previous])
        self.model.objects.select_for_update.return_value.get_or_create.return_value = (row, False)
        with patch('programme_suitability.models.SuitabilityCvExtraction.objects.filter') as extractions:
            response = self._post()

        self.assertEqual(response.status_code, 201, response.content)
        saved = json.loads(response.content)
        self.assertEqual(saved["docKind"], "cv")
        self.assertNotEqual(saved["id"], previous["id"])
        self.assertEqual(row.documents[0], previous)
        self.assertEqual(row.documents[1]["id"], saved["id"])
        self.assertEqual(row.documents[1]["blobName"], self.upload.call_args.args[1])
        self.assertEqual(set(saved), {"id", "docKind", "filename", "contentType", "sizeBytes", "uploadedAt"})
        self.model.objects.select_for_update.return_value.get_or_create.assert_called_once_with(
            learner_kind="apprenticeship", learner_id=41,
        )
        extractions.assert_not_called()
        self.delete.assert_not_called()

    def test_each_document_kind_keeps_its_own_new_upload_identity(self):
        row = _row()
        self.model.objects.select_for_update.return_value.get_or_create.return_value = (row, False)
        for doc_kind in view.DOC_KINDS:
            with self.subTest(doc_kind=doc_kind):
                response = self._post(doc_kind, "synthetic.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
                self.assertEqual(response.status_code, 201, response.content)
                self.assertEqual(json.loads(response.content)["docKind"], doc_kind)
        self.assertEqual(len({item["id"] for item in row.documents}), len(view.DOC_KINDS))
        self.delete.assert_not_called()

    def test_unexpected_record_failure_returns_json_and_discards_only_the_new_blob(self):
        row = _row([{"id": "previous", "docKind": "cv", "container": "evidence-approved",
                     "blobName": "synthetic/previous.pdf"}])
        row.save.side_effect = RuntimeError("synthetic manifest failure")
        self.model.objects.select_for_update.return_value.get_or_create.return_value = (row, False)

        with self.assertLogs(view.logger, level="ERROR"):
            response = self._post()

        self.assertEqual(response.status_code, 500)
        self.assertEqual(json.loads(response.content), {"error": "Could not record the uploaded file."})
        self.delete.assert_called_once_with("evidence-approved", self.upload.call_args.args[1])

    def test_rejected_scan_does_not_register_or_promote_the_file(self):
        with patch.object(view.uploads, "_scan", return_value="infected"):
            response = self._post()
        self.assertEqual(response.status_code, 422)
        self.model.objects.select_for_update.assert_not_called()
        self.move.assert_called_once_with("evidence-quarantine", "evidence-rejected", self.upload.call_args.args[1])

    def test_upload_by_a_different_learner_is_refused_before_storage(self):
        request = self.factory.post(BASE, data={"doc_kind": "cv", "file": SimpleUploadedFile("cv.pdf", b"%PDF")})
        request.login_account = SimpleNamespace(role="learner", subject_id=99, is_active=True)
        with patch.dict(os.environ, {"ENROLMENT_API_REQUIRE_AUTH": "1"}):
            response = view.cv_documents(request, kind="apprenticeship", learner_id=41)
        self.assertEqual(response.status_code, 404)
        self.upload.assert_not_called()
        self.model.objects.select_for_update.assert_not_called()

    def test_a_failed_record_write_removes_the_orphaned_blob(self):
        from django.db import DatabaseError
        self.model.objects.select_for_update.return_value.get_or_create.side_effect = DatabaseError("down")

        response = self._post()

        self.assertEqual(response.status_code, 502)
        self.delete.assert_called_once()

    def test_delete_removes_the_blob_and_its_record(self):
        keep, drop = ({"id": str(uuid.uuid4()), "docKind": k, "container": "evidence-approved", "blobName": f"b/{k}"}
                      for k in ("cv", "transcript"))
        row = _row([keep, drop])
        self.model.objects.select_for_update.return_value.filter.return_value.first.return_value = row

        response = view.delete_cv_document(
            self.factory.delete(BASE), kind="apprenticeship", learner_id=41, file_id=uuid.UUID(drop["id"]),
        )

        self.assertEqual(response.status_code, 200)
        self.delete.assert_called_once_with("evidence-approved", "b/transcript")
        self.assertEqual(row.documents, [keep])

    def test_another_learner_gets_not_found(self):
        request = self.factory.get(BASE)
        request.login_account = SimpleNamespace(role="learner", subject_id=99, is_active=True)
        with patch.dict(os.environ, {"ENROLMENT_API_REQUIRE_AUTH": "1"}):
            response = view.cv_documents(request, kind="apprenticeship", learner_id=41)

        self.assertEqual(response.status_code, 404)
        self.model.objects.filter.assert_not_called()

    def test_admin_review_and_deletion_keep_the_functional_skills_choice_in_sync(self):
        file_id = str(uuid.uuid4())
        row = _row([{'id': file_id, 'docKind': 'gcse-english', 'path': 'approved/gcse.png',
                     'container': 'evidence-approved', 'blobName': 'synthetic/gcse.png',
                     'gcseResults': {key: {'status': 'review'} for key in view.SUBJECTS}}])
        row.gcse_english = row.gcse_maths = True
        row.functional_skills_enrol = 'No, I would prefer to opt out'
        wizard = SimpleNamespace(save=MagicMock(), wizard_draft={'cvJob': {
            'gcseEnglish': True, 'gcseMaths': True, 'functionalSkillsEnrol': row.functional_skills_enrol,
        }})
        self.model.objects.select_for_update.return_value.filter.return_value.first.return_value = row
        request = self.factory.post(BASE, data={
            'confirmed': True, 'grades': {'gcse-english': 'B', 'gcse-maths': '4'},
            'awardingBody': 'AQA', 'year': 2025,
        }, content_type='application/json')
        request._dont_enforce_csrf_checks = True
        request.login_account = SimpleNamespace(role='admin', subject_type='staff', is_active=True, id=9)

        with patch.object(view.ExtendedIlr.objects, 'filter') as stored:
            stored.return_value.first.return_value = wizard
            response = view.review_cv_gcse(request, kind='apprenticeship', learner_id=41, file_id=file_id)
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(set(json.loads(response.content)['gcseResults']), {'gcse-english', 'gcse-maths'})
            self.assertEqual(row.functional_skills_enrol, view.UPLOADED_CERTIFICATES)
            self.assertEqual(wizard.wizard_draft['cvJob']['functionalSkillsEnrol'], view.UPLOADED_CERTIFICATES)
            self.assertEqual(row.documents[0]['gcseReviewHistory'][0]['by'], '9')

            response = view.delete_cv_document(self.factory.delete(BASE), kind='apprenticeship', learner_id=41, file_id=file_id)
            self.assertEqual(response.status_code, 400)

            remove_english = self.factory.delete(BASE + '?subject=gcse-english')
            response = view.delete_cv_document(remove_english, kind='apprenticeship', learner_id=41, file_id=file_id)
            self.assertEqual(response.status_code, 200)
            kept = json.loads(response.content)['document']
            self.assertEqual(kept['docKind'], 'gcse-maths')
            self.assertEqual(set(kept['gcseResults']), {'gcse-maths'})
            self.assertEqual(row.functional_skills_enrol, '')
            self.assertEqual(wizard.wizard_draft['cvJob']['functionalSkillsEnrol'], '')
            retry = view.delete_cv_document(remove_english, kind='apprenticeship', learner_id=41, file_id=file_id)
            self.assertEqual(json.loads(retry.content)['document'], kept)
            self.delete.assert_not_called()

            remove_maths = self.factory.delete(BASE + '?subject=gcse-maths')
            response = view.delete_cv_document(remove_maths, kind='apprenticeship', learner_id=41, file_id=file_id)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(row.documents, [])
            self.delete.assert_called_once_with('evidence-approved', 'synthetic/gcse.png')

    def test_learner_cannot_override_the_gcse_extraction(self):
        request = self.factory.post(BASE, data={}, content_type='application/json')
        request._dont_enforce_csrf_checks = True
        request.login_account = SimpleNamespace(role='learner', is_active=True, subject_id=41)
        response = view.review_cv_gcse(request, kind='apprenticeship', learner_id=41, file_id=uuid.uuid4())
        self.assertEqual(response.status_code, 403)
        self.model.objects.select_for_update.assert_not_called()

    def test_ai_rechecks_the_existing_approved_blob_without_another_upload(self):
        file_id = str(uuid.uuid4())
        row = _row([{'id': file_id, 'docKind': 'gcse-english', 'path': 'approved/proof.jpg',
                    'container': 'evidence-approved', 'blobName': 'synthetic/proof.jpg', 'scanResult': 'clean'}])
        self.model.objects.select_for_update.return_value.filter.return_value.first.return_value = row
        self.learner.objects.filter.return_value.values_list.return_value.first.return_value = 'Alex Synthetic'
        self.learner.objects.select_for_update.return_value.filter.return_value.only.return_value.first.return_value = (
            SimpleNamespace(username='Alex Synthetic', onboarding_status='Draft')
        )
        result = {'gcse-english': {'status': 'accepted', 'grade': '5', 'level': 2, 'method': 'ai'}}
        request = self.factory.post(BASE)
        request._dont_enforce_csrf_checks = True
        with (patch.object(view, 'vision_enabled', return_value=True),
              patch.object(view, 'download_blob_bytes', return_value=b'synthetic-image') as download,
              patch.object(view, 'assess_gcse_file', return_value={
                  **result, 'gcse-maths': {'status': 'accepted', 'grade': '6', 'level': 2, 'method': 'ai'},
              }) as assess):
            self.assertTrue(view._public(row.documents[0])['gcseCheckPending'])
            response = view.check_cv_gcse(request, kind='apprenticeship', learner_id=41, file_id=file_id)
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(json.loads(response.content)['gcseResults'], result)
            self.assertFalse(json.loads(response.content)['gcseCheckPending'])
            self.assertEqual(row.documents[0]['gcseResults'], result)
            download.assert_called_once_with('evidence-approved', 'synthetic/proof.jpg', max_bytes=view.uploads.MAX_BYTES)
            assess.assert_called_once_with(b'synthetic-image', 'gcse-english', 'Alex Synthetic')
            view.check_cv_gcse(request, kind='apprenticeship', learner_id=41, file_id=file_id)
            download.assert_called_once()
        self.upload.assert_not_called()

    def test_a_saved_statement_rejected_by_the_old_classifier_gets_one_new_read(self):
        file_id = str(uuid.uuid4())
        row = _row([{
            'id': file_id, 'docKind': 'gcse-english', 'path': 'approved/statement.jpg',
            'container': 'evidence-approved', 'blobName': 'synthetic/statement.jpg', 'scanResult': 'clean',
            'gcseAiStartedAt': '2026-01-01T00:00:00+00:00',
            'gcseResults': {'gcse-english': {'status': 'review', 'reason': 'provisional_result', 'method': 'ai'}},
        }])
        self.model.objects.select_for_update.return_value.filter.return_value.first.return_value = row
        self.learner.objects.filter.return_value.values_list.return_value.first.return_value = 'Alex Synthetic'
        self.learner.objects.select_for_update.return_value.filter.return_value.only.return_value.first.return_value = (
            SimpleNamespace(username='Alex Synthetic', onboarding_status='Draft')
        )
        request = self.factory.post(BASE)
        request._dont_enforce_csrf_checks = True
        result = {'gcse-english': {'status': 'reported', 'grade': '7', 'level': 2, 'method': 'ai'}}
        with (patch.object(view, 'vision_enabled', return_value=True),
              patch.object(view, 'download_blob_bytes', return_value=b'synthetic-image') as download,
              patch.object(view, 'assess_gcse_file', return_value=result)):
            self.assertTrue(view._public(row.documents[0])['gcseCheckPending'])
            response = view.check_cv_gcse(request, kind='apprenticeship', learner_id=41, file_id=file_id)
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(json.loads(response.content)['gcseResults'], result)
            self.assertFalse(view._public(row.documents[0])['gcseCheckPending'])
            view.check_cv_gcse(request, kind='apprenticeship', learner_id=41, file_id=file_id)
            download.assert_called_once()

    def test_a_failed_ai_check_can_retry_after_an_update_with_a_bounded_attempt_count(self):
        file_id = str(uuid.uuid4())
        result = {'status': 'review', 'reason': 'ai_unavailable', 'method': 'ai'}
        item = {
            'id': file_id, 'docKind': 'gcse-english', 'path': 'approved/statement.jpg',
            'container': 'evidence-approved', 'blobName': 'synthetic/statement.jpg',
            'gcseAiStartedAt': '2026-01-01T00:00:00+00:00',
            'gcseStatementAiStartedAt': '2026-01-01T00:00:00+00:00',
            'gcseResults': {'gcse-english': result},
        }
        with patch.object(view, 'vision_enabled', return_value=True):
            self.assertTrue(view._public(item)['gcseCheckPending'])
            item.update(gcseVisionRevision=view.VISION_REVISION, gcseVisionAttempts=1)
            self.assertTrue(view._public(item)['gcseCheckPending'])
            item['gcseVisionAttempts'] = 2
            self.assertFalse(view._public(item)['gcseCheckPending'])

    def test_confirmation_names_are_admin_only_and_an_admin_can_confirm_each_subject(self):
        file_id = str(uuid.uuid4())
        name_review = {'detectedName': 'Alex Synthetic', 'learnerName': 'Alex Example'}
        row = _row([{
            'id': file_id, 'docKind': 'gcse-english', 'path': 'approved/statement.jpg',
            'container': 'evidence-approved', 'blobName': 'synthetic/statement.jpg',
            'gcseResults': {key: {'status': 'review'} for key in view.SUBJECTS},
        }])
        item = row.documents[0]
        view._store_gcse_results(item, {
            'gcse-english': {'status': 'review', 'reason': 'name_unconfirmed', 'method': 'ai',
                             'subject': 'English Language', 'grade': '4', 'level': 2,
                             'documentType': 'results_statement', 'nameReview': name_review},
            'gcse-maths': {'status': 'review', 'reason': 'name_unconfirmed', 'method': 'ai',
                           'subject': 'Mathematics', 'grade': '6', 'level': 2,
                           'documentType': 'results_statement', 'nameReview': name_review},
        })
        self.model.objects.filter.return_value.first.return_value = row
        self.model.objects.select_for_update.return_value.filter.return_value.first.return_value = row
        self.learner.objects.select_for_update.return_value.filter.return_value.only.return_value.first.return_value = (
            SimpleNamespace(username='Alex Example', onboarding_status='Draft')
        )
        learner = SimpleNamespace(role='learner', is_active=True, subject_id=41)
        admin = SimpleNamespace(role='admin', is_active=True, subject_type='staff', id=9)

        for actor, expected in ((learner, None), (admin, name_review)):
            request = self.factory.get(BASE)
            request.login_account = actor
            response = view.cv_documents(request, kind='apprenticeship', learner_id=41)
            public = json.loads(response.content)['results'][0]
            self.assertEqual(public.get('gcseNameReview'), expected)
            self.assertNotIn('nameReview', public['gcseResults']['gcse-english'])

        request = self.factory.post(BASE, data={'grades': {'gcse-english': '7'}}, content_type='application/json')
        request._dont_enforce_csrf_checks = True
        request.login_account = learner
        forbidden = view.confirm_cv_gcse_name(request, kind='apprenticeship', learner_id=41, file_id=file_id)
        self.assertEqual(forbidden.status_code, 403)
        request.login_account = admin
        response = view.confirm_cv_gcse_name(request, kind='apprenticeship', learner_id=41, file_id=file_id)
        self.assertEqual(response.status_code, 200, response.content)
        results = json.loads(response.content)['gcseResults']
        self.assertEqual((results['gcse-english']['grade'], results['gcse-english']['status']), ('7', 'reported'))
        self.assertEqual(results['gcse-maths']['status'], 'review')
        self.assertEqual(item['gcseNameReview'], name_review)

        request = self.factory.post(BASE, data={'grades': {'gcse-maths': '6'}}, content_type='application/json')
        request._dont_enforce_csrf_checks = True
        request.login_account = admin
        response = view.confirm_cv_gcse_name(request, kind='apprenticeship', learner_id=41, file_id=file_id)
        self.assertEqual(response.status_code, 200, response.content)
        results = json.loads(response.content)['gcseResults']
        self.assertEqual((results['gcse-maths']['grade'], results['gcse-maths']['status']), ('6', 'reported'))
        self.assertNotIn('gcseNameReview', item)
        self.assertEqual(item['gcseReviewHistory'][0]['by'], '9')
        self.assertEqual(item['gcseReviewHistory'][0]['nameReview'], name_review)


class CvJobProjectionTests(SimpleTestCase):
    def test_the_new_answers_are_saved_to_their_columns(self):
        with patch.object(wizard_steps, "_project_row") as upsert:
            wizard_steps.project_draft("apprenticeship", 41, {"cvJob": {
                "experienceText": "N/A", "highestQualification": "BA (Hons)", "highestQualificationField": "Business",
                "hasFieldQualification": True, "highestFieldQualification": "CIM Level 4",
                "gcseEnglish": True, "gcseMaths": False,
                "functionalSkillsEnrol": "I would like to enrol in Maths functional skills course only",
            }})

        self.assertEqual(upsert.call_args.args, (wizard_steps.WizardCvJob,))
        self.assertEqual(upsert.call_args.kwargs["learner_id"], 41)
        defaults = upsert.call_args.kwargs["defaults"]
        self.assertEqual(defaults["highest_qualification"], "BA (Hons)")
        self.assertEqual(defaults["highest_qualification_field"], "Business")
        self.assertIs(defaults["has_field_qualification"], True)
        self.assertEqual(defaults["highest_field_qualification"], "CIM Level 4")
        self.assertIs(defaults["gcse_english"], True)
        self.assertIs(defaults["gcse_maths"], False)
        # Files are written only by the documents endpoint, never by a draft save.
        self.assertNotIn("documents", defaults)
