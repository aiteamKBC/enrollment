"""Files uploaded on the wizard's CV/Job Description step.

The CV, the transcript of the learner's highest qualification in their
programme's field, and their English and Maths GCSE evidence. They go to Azure
through quarantine -> scan -> approved (see learner_uploads), and each stored
file is recorded on the learner's enrolment."Wizard_Cv_Job" row in "Documents":
a jsonb array with one object per file, carrying its `docKind` and `path` (the
approved blob's URL).

    GET    /enrolment_api/wizard/<kind>/<id>/cv-documents/
    POST   /enrolment_api/wizard/<kind>/<id>/cv-documents/            (multipart: file, doc_kind)
    GET    /enrolment_api/wizard/<kind>/<id>/cv-documents/<file_id>/download/
    DELETE /enrolment_api/wizard/<kind>/<id>/cv-documents/<file_id>/  (subject query for GCSE evidence)
"""
import json
import logging

from django.db import DatabaseError, transaction
from django.conf import settings
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt, csrf_protect

from learner_api.evidence_storage import azure_configured, download_blob_bytes, get_download_sas

from . import learner_uploads as uploads
from .auth import enrolment_login_required
from .extended_ilr import KINDS
from .gcse_evidence import (
    GRADES, SUBJECTS, UPLOADED_CERTIFICATES, both_accepted, evidence_results,
    functional_skills_answer, grade_result, review_result,
)
from .gcse_vision import VISION_REVISION, assess_gcse_file, vision_enabled
from .ilr_field_policy import actor_id, admin_actor
from .models import ExtendedIlr, WizardCvJob
from .plr_cv_import import public_cv_name_check
from .plr_uln import can_edit_uln

logger = logging.getLogger(__name__)

DOC_KINDS = {
    "cv": "CV",
    "transcript": "Qualification transcript",
    "gcse-english": "English GCSE evidence",
    "gcse-maths": "Maths GCSE evidence",
}

_error = uploads.error


def _items(row):
    return uploads.items(row.documents if row is not None else None)


def _statement_needs_reread(result):
    return result.get('status') == 'review' and result.get('reason') == 'provisional_result'


def _name_needs_reread(item, result):
    return (
        result.get('status') == 'review' and result.get('reason') == 'name_unconfirmed'
        and not item.get('gcseNameReview') and not item.get('gcseNameAiStartedAt')
    )


def _needs_gcse_ai_check(item, result):
    if _name_needs_reread(item, result):
        return True
    if result.get('status') == 'review' and result.get('reason') == 'ai_unavailable':
        # Retry once per request revision after a failed check, without reuploading.
        return item.get('gcseVisionRevision') != VISION_REVISION or item.get('gcseVisionAttempts', 0) < 2
    if _statement_needs_reread(result):
        # Give files previously stopped at document classification one new read.
        return not item.get('gcseStatementAiStartedAt')
    return (
        not item.get('gcseAiStartedAt')
        and result.get('status') == 'review' and result.get('method') not in {'ai', 'manual'}
    )


def _gcse_subjects(item):
    """Include the upload field and any links saved before subjects were separated."""
    return {item['docKind']} | (SUBJECTS.keys() & (item.get('gcseResults') or {}).keys())


def _store_gcse_results(item, results, *, pending_names=None):
    """Keep the extracted and expected names separate from learner-visible results."""
    allowed = _gcse_subjects(item)
    results = {subject: result for subject, result in results.items() if subject in allowed}
    name_review = next((result['nameReview'] for result in results.values() if result.get('nameReview')), pending_names)
    item['gcseResults'] = {
        subject: {key: value for key, value in result.items() if key != 'nameReview'}
        for subject, result in results.items()
    }
    if name_review:
        item['gcseNameReview'] = name_review
    else:
        item.pop('gcseNameReview', None)


def _public(item, *, include_name_review=False, cv_admin=False):
    data = {**uploads.public(item), "docKind": item.get("docKind") or ""}
    if data['docKind'] == 'cv':
        cv_check = public_cv_name_check(item, admin=cv_admin)
        if cv_check['cvNameUnconfirmed']:
            data.update(cv_check)
    if data["docKind"] in SUBJECTS:
        data["approved"] = bool(item.get("path"))
        data["gcseResults"] = item.get("gcseResults") or {data["docKind"]: review_result("legacy")}
        if include_name_review and item.get("gcseNameReview"):
            data["gcseNameReview"] = item["gcseNameReview"]
        result = data["gcseResults"].get(data["docKind"], {})
        data["gcseCheckPending"] = (
            bool(item.get("path") and item.get("blobName"))
            and item.get("container") == settings.AZURE_APPROVED_CONTAINER
            and item.get("scanResult", "clean") == "clean"
            and _needs_gcse_ai_check(item, result)
            and vision_enabled()
        )
    return data


def _saved_gcse_results(kind, learner_id):
    row = WizardCvJob.objects.filter(learner_kind=kind, learner_id=learner_id).first()
    return evidence_results(_items(row))


def missing_gcse_evidence(kind, learner_id, cv):
    """Subjects with Yes and no saved evidence that qualifies or awaits review."""
    results = _saved_gcse_results(kind, learner_id)
    return [subject for key, subject in SUBJECTS.items()
            if (cv or {}).get('gcse' + subject) is True
            and results.get(key, {}).get('status') not in {'accepted', 'reported', 'review'}]


def normalise_gcse_choice(kind, learner_id, cv):
    if not isinstance(cv, dict) or not (
        (cv.get('gcseEnglish') is True and cv.get('gcseMaths') is True)
        or cv.get('functionalSkillsEnrol') == UPLOADED_CERTIFICATES
    ):
        return cv
    answer = functional_skills_answer(cv, _saved_gcse_results(kind, learner_id))
    return {**cv, 'functionalSkillsEnrol': answer} if answer != (cv.get('functionalSkillsEnrol') or '') else cv


def validate_gcse_submission(kind, learner_id, cv):
    cv = cv if isinstance(cv, dict) else {}
    results = _saved_gcse_results(kind, learner_id)
    for key, subject in SUBJECTS.items():
        if cv.get('gcse' + subject) is not True:
            continue
        result = results.get(key, {})
        status = result.get('status')
        if status == 'below_grade':
            raise ValueError(f'Upload a qualifying {subject} GCSE result (grade 4–9 or A*–C), or choose No for {subject}.')
        if status == 'review' and (vision_enabled() or result.get('method') == 'ai'):
            raise ValueError(f'Upload a clear copy of your {subject} GCSE certificate before submitting.')
        if status not in {'accepted', 'reported', 'review'}:
            raise ValueError(f'Upload your correct {subject} GCSE evidence before submitting.')
    if cv.get('functionalSkillsEnrol') == UPLOADED_CERTIFICATES and not both_accepted(cv, results):
        raise ValueError('Choose a Functional Skills option while your English and Maths GCSEs are unconfirmed.')


def _learner_exists(kind, learner_id):
    return KINDS[kind].objects.filter(pk=learner_id).exists()


def _lock_learner(kind, learner_id):
    return KINDS[kind].objects.select_for_update().filter(pk=learner_id).only('username', 'onboarding_status').first()


def _learner_name(kind, learner_id):
    name = KINDS[kind].objects.filter(pk=learner_id).values_list('username', flat=True).first()
    return name if isinstance(name, str) else ''


def _save_documents(row, documents, *, learner=None, kind=None, learner_id=None):
    """Keep stored wizard answers in sync under the same learner lock as draft saves."""
    row.documents = documents
    fields = ['documents', 'updated_at']
    if learner and str(learner.onboarding_status or '').strip().lower() not in {'submitted', 'completed'}:
        projected = {
            'gcseEnglish': row.gcse_english, 'gcseMaths': row.gcse_maths,
            'functionalSkillsEnrol': row.functional_skills_enrol or '',
        }
        results = evidence_results(documents)
        answer = functional_skills_answer(projected, results)
        if answer != projected['functionalSkillsEnrol']:
            row.functional_skills_enrol = answer
            fields.append('functional_skills_enrol')
            stored = ExtendedIlr.objects.filter(learner_kind=kind, learner_id=learner_id).first()
            if stored:
                draft = stored.wizard_draft or {}
                cv = draft.get('cvJob')
                if isinstance(cv, dict):
                    choice = functional_skills_answer(cv, results)
                    if choice != (cv.get('functionalSkillsEnrol') or ''):
                        stored.wizard_draft = {**draft, 'cvJob': {**cv, 'functionalSkillsEnrol': choice}}
                        stored.save(update_fields=['wizard_draft', 'updated_at'])
    row.save(update_fields=fields)


@enrolment_login_required
@csrf_exempt
def cv_documents(request, kind, learner_id):
    """GET lists the stored files; POST uploads one."""
    if kind not in KINDS:
        return _error(f"Unknown learner kind '{kind}'.", 400)
    try:
        if not _learner_exists(kind, learner_id):
            return _error("Learner not found.", 404)
    except DatabaseError as exc:
        logger.warning("Could not look up learner for CV documents: %s", exc)
        return _error("Could not load the learner.", 502)

    if request.method == "GET":
        try:
            row = WizardCvJob.objects.filter(learner_kind=kind, learner_id=learner_id).first()
        except DatabaseError as exc:
            logger.warning("Could not list CV documents: %s", exc)
            return _error("Could not load documents.", 502)
        include_name_review = admin_actor(request)
        documents = _items(row)
        cv_admin = any(item.get('docKind') == 'cv' and public_cv_name_check(item)['cvNameUnconfirmed']
                       for item in documents) and can_edit_uln(request)
        return JsonResponse({"results": [_public(item, include_name_review=include_name_review, cv_admin=cv_admin)
                                         for item in documents]})

    if request.method != "POST":
        return _error("Method not allowed.", 405)
    if not azure_configured():
        return _error("Document storage is not configured.", 503)

    doc_kind = (request.POST.get("doc_kind") or "").strip()
    if doc_kind not in DOC_KINDS:
        return _error(f"doc_kind must be one of: {', '.join(DOC_KINDS)}.", 400)
    f = request.FILES.get("file")
    refused = uploads.invalid_upload(f)
    if refused:
        return refused

    item, failed = uploads.store(f, f"{kind}/{learner_id}/cv-job/{doc_kind}", request)
    if failed:
        return failed
    item["docKind"] = doc_kind
    name = None
    if doc_kind in SUBJECTS:
        try:
            name = _learner_name(kind, learner_id)
            f.seek(0)
            _store_gcse_results(item, assess_gcse_file(f.read(uploads.MAX_BYTES + 1), doc_kind, name))
            if item["gcseResults"].get(doc_kind, {}).get('method') == 'ai':
                item["gcseVisionRevision"] = VISION_REVISION
                item["gcseVisionAttempts"] = 1
        except Exception:
            # Save the file for review even if its format or the OCR engine fails.
            logger.info("GCSE extraction needs review for upload %s", item["id"])
            item["gcseResults"] = {doc_kind: review_result()}

    try:
        with transaction.atomic(using="enrolment"):
            learner = _lock_learner(kind, learner_id) if doc_kind in SUBJECTS else None
            if learner and isinstance(name, str) and learner.username != name:
                _store_gcse_results(item, {doc_kind: review_result('learner_name_changed')})
            # Locked so two uploads at once each append to what the other wrote.
            # Created if the learner uploads before the step has been saved; the
            # draft save upserts the same row and leaves this column alone.
            row, _ = WizardCvJob.objects.select_for_update().get_or_create(
                learner_kind=kind, learner_id=learner_id,
            )
            _save_documents(row, [*_items(row), item], learner=learner, kind=kind, learner_id=learner_id)
            # Each upload has a fresh document UUID. CV extraction happens on
            # demand for that identity/hash; retain earlier extraction history.
    except DatabaseError as exc:
        logger.warning("Could not record CV document: %s", exc)
        uploads.discard(item["container"], item["blobName"])
        return _error("Could not record the uploaded file.", 502)
    except Exception:
        # The transaction has rolled back. Remove only this unrecorded upload
        # and return JSON rather than an HTML error page to the API client.
        logger.exception("Unexpected error recording CV document")
        uploads.discard(item["container"], item["blobName"])
        return _error("Could not record the uploaded file.", 500)

    return JsonResponse(_public(item, include_name_review=admin_actor(request)), status=201)


def _approved_gcse_item(documents, file_id):
    return next((doc for doc in documents if doc['id'] == str(file_id) and doc.get('docKind') in SUBJECTS
                 and doc.get('container') == settings.AZURE_APPROVED_CONTAINER and doc.get('blobName')
                 and doc.get('path') and doc.get('scanResult', 'clean') == 'clean'), None)


@enrolment_login_required
@csrf_protect
def check_cv_gcse(request, kind, learner_id, file_id):
    """Run vision on one already saved certificate, without asking for a reupload."""
    if request.method != 'POST':
        return _error('Method not allowed.', 405)
    if kind not in KINDS:
        return _error('Unknown learner kind.', 400)
    if not vision_enabled():
        return _error('AI certificate checking is currently unavailable.', 503)
    scope = {'learner_kind': kind, 'learner_id': learner_id}
    try:
        with transaction.atomic(using='enrolment'):
            row = WizardCvJob.objects.select_for_update().filter(**scope).first()
            documents = _items(row)
            item = _approved_gcse_item(documents, file_id)
            if item is None:
                return _error('GCSE evidence not found.', 404)
            target = item['docKind']
            current = (item.get('gcseResults') or {}).get(target) or review_result()
            if not _needs_gcse_ai_check(item, current):
                return JsonResponse(_public(item, include_name_review=admin_actor(request)))
            now = timezone.now()
            started = parse_datetime(item.get('gcseAiStartedAt') or '')
            if started and (now - started).total_seconds() < 20:
                return _error('A check was just started. Wait a moment and refresh before trying again.', 409)
            attempt = now.isoformat()
            item['gcseAiStartedAt'] = attempt
            previous_attempts = item.get('gcseVisionAttempts', 0) if item.get('gcseVisionRevision') == VISION_REVISION else 0
            item['gcseVisionRevision'] = VISION_REVISION
            item['gcseVisionAttempts'] = previous_attempts + 1
            if _statement_needs_reread(current):
                item['gcseStatementAiStartedAt'] = attempt
            if _name_needs_reread(item, current):
                item['gcseNameAiStartedAt'] = attempt
            _save_documents(row, documents)

        name = _learner_name(kind, learner_id)
        try:
            data = download_blob_bytes(item['container'], item['blobName'], max_bytes=uploads.MAX_BYTES)
            results = assess_gcse_file(data, target, name)
        except Exception:
            logger.warning('Unable to check saved GCSE evidence %s', file_id)
            return _error('Could not read the saved certificate. Try again shortly.', 502)

        with transaction.atomic(using='enrolment'):
            learner = _lock_learner(kind, learner_id)
            row = WizardCvJob.objects.select_for_update().filter(**scope).first()
            documents = _items(row)
            item = _approved_gcse_item(documents, file_id)
            if item is None or learner is None:
                return _error('GCSE evidence not found.', 404)
            current = (item.get('gcseResults') or {}).get(target) or review_result()
            if (item['docKind'] == target and item.get('gcseAiStartedAt') == attempt
                    and current['status'] == 'review' and current.get('method') != 'manual'):
                if learner.username == name:
                    results = {**results, **{key: result for key, result in item.get('gcseResults', {}).items()
                                            if result.get('method') == 'manual'}}
                else:
                    results = {target: review_result('learner_name_changed')}
                _store_gcse_results(item, results)
                _save_documents(row, documents, learner=learner, kind=kind, learner_id=learner_id)
        return JsonResponse(_public(item, include_name_review=admin_actor(request)))
    except DatabaseError:
        return _error('Could not save the certificate check. Try again shortly.', 502)


@enrolment_login_required
@csrf_protect
def confirm_cv_gcse_name(request, kind, learner_id, file_id):
    """Confirm the learner identity and transcribed grades on the original evidence."""
    if request.method != 'POST':
        return _error('Method not allowed.', 405)
    if not admin_actor(request):
        return _error('Administrators only.', 403)
    if kind not in KINDS:
        return _error('Unknown learner kind.', 400)
    try:
        payload = json.loads(request.body)
    except (ValueError, UnicodeError):
        return _error('Provide a valid confirmation.', 400)
    grades = payload.get('grades') if isinstance(payload, dict) else None
    if not isinstance(grades, dict) or not grades or any(
        key not in SUBJECTS or grade not in GRADES for key, grade in grades.items()
    ):
        return _error('Choose the grade printed for each subject.', 400)

    scope = {'learner_kind': kind, 'learner_id': learner_id}
    try:
        with transaction.atomic(using='enrolment'):
            learner = _lock_learner(kind, learner_id)
            row = WizardCvJob.objects.select_for_update().filter(**scope).first()
            documents = _items(row)
            item = _approved_gcse_item(documents, file_id)
            if item is None or learner is None:
                return _error('GCSE evidence not found.', 404)
            previous = item.get('gcseResults') or {}
            name_review = item.get('gcseNameReview')
            candidates = {
                key for key, result in previous.items()
                if result.get('status') == 'review' and result.get('reason') == 'name_unconfirmed' and result.get('grade') in GRADES
            }
            if not name_review or not grades.keys() <= candidates:
                return _error('The saved check has changed. Refresh the documents before confirming.', 409)
            if str(learner.username or '').strip()[:180] != name_review.get('learnerName'):
                return _error('The learner name changed after the check. Upload the document again before confirming.', 409)
            reviewed_results = dict(previous)
            for key, grade in grades.items():
                result = previous[key]
                details = {k: v for k, v in result.items() if k not in {'status', 'grade', 'level', 'reason', 'method'}}
                confirmed = grade_result(grade, **details, method='manual')
                if result.get('documentType') == 'results_statement' and confirmed['status'] == 'accepted':
                    confirmed['status'] = 'reported'
                elif result.get('documentType') != 'results_statement' and not (result.get('awardingBody') and result.get('year')):
                    confirmed.update(status='review', reason='certificate_details_unclear')
                reviewed_results[key] = confirmed
            item['gcseReviewHistory'] = [*(item.get('gcseReviewHistory') or []), {
                'at': timezone.now().isoformat(), 'by': actor_id(request), 'before': previous,
                'action': 'name_confirmed', 'nameReview': name_review,
            }]
            _store_gcse_results(item, reviewed_results, pending_names=name_review if candidates - grades.keys() else None)
            _save_documents(row, documents, learner=learner, kind=kind, learner_id=learner_id)
        return JsonResponse(_public(item, include_name_review=True))
    except DatabaseError:
        return _error('Could not save the confirmation. Try again shortly.', 502)


@enrolment_login_required
@csrf_protect
def review_cv_gcse(request, kind, learner_id, file_id):
    """An enrolment administrator reviewed the original evidence."""
    if request.method != "POST":
        return _error("Method not allowed.", 405)
    if not admin_actor(request):
        return _error("Administrators only.", 403)
    if kind not in KINDS:
        return _error("Unknown learner kind.", 400)
    try:
        payload = json.loads(request.body)
    except (ValueError, UnicodeError):
        return _error("Provide a valid review.", 400)
    if not isinstance(payload, dict) or payload.get('confirmed') is not True:
        return _error("Confirm that you reviewed the original evidence.", 400)
    grades = payload.get('grades')
    if not isinstance(grades, dict) or not grades or any(
        key not in SUBJECTS or grade not in (*GRADES, 'wrong_document') for key, grade in grades.items()
    ):
        return _error("Choose a listed GCSE grade for each reviewed subject.", 400)
    issuer = payload.get('awardingBody')
    year = payload.get('year')
    if any(grade in GRADES for grade in grades.values()) and (
        not isinstance(issuer, str) or not issuer.strip() or len(issuer) > 100
        or type(year) is not int or not 1900 <= year <= timezone.now().year
    ):
        return _error("Enter the awarding organisation and award year.", 400)

    with transaction.atomic(using="enrolment"):
        learner = _lock_learner(kind, learner_id)
        if learner is None:
            return _error("Learner not found.", 404)
        row = WizardCvJob.objects.select_for_update().filter(learner_kind=kind, learner_id=learner_id).first()
        documents = _items(row)
        item = next((doc for doc in documents if doc['id'] == str(file_id) and doc.get('path')), None)
        if item is None or item.get('docKind') not in SUBJECTS:
            return _error("GCSE evidence not found.", 404)
        primary = item['docKind']
        if (primary not in grades or not grades.keys() <= _gcse_subjects(item)
                or (grades[primary] == 'wrong_document' and len(grades) != 1)):
            return _error("Review grades for the subjects linked to this upload.", 400)
        reviews = {}
        for key, grade in grades.items():
            reviews[key] = (
                {'status': 'wrong_document', 'reason': 'manual_review', 'method': 'manual'}
                if grade == 'wrong_document'
                else grade_result(grade, subject=SUBJECTS[key], awardingBody=issuer.strip(), year=year, method='manual')
            )
        previous = item.get('gcseResults') or {}
        _store_gcse_results(item, reviews)
        item['gcseReviewHistory'] = [*(item.get('gcseReviewHistory') or []), {
            'at': timezone.now().isoformat(), 'by': actor_id(request), 'before': previous,
        }]
        _save_documents(row, documents, learner=learner, kind=kind, learner_id=learner_id)
    return JsonResponse(_public(item))


@enrolment_login_required
def download_cv_document(request, kind, learner_id, file_id):
    """Short-lived SAS URL for one stored file."""
    if request.method != "GET":
        return _error("Method not allowed.", 405)
    if kind not in KINDS:
        return _error(f"Unknown learner kind '{kind}'.", 400)
    if not azure_configured():
        return _error("Document storage is not configured.", 503)
    try:
        row = WizardCvJob.objects.filter(learner_kind=kind, learner_id=learner_id).first()
    except DatabaseError as exc:
        logger.warning("Could not look up CV document for download: %s", exc)
        return _error("Could not load documents.", 502)

    item = next((i for i in _items(row) if i["id"] == str(file_id)), None)
    if item is None or not item.get("container") or not item.get("blobName"):
        return _error("Document not found.", 404)
    return JsonResponse({"url": get_download_sas(item["container"], item["blobName"])})


@enrolment_login_required
@csrf_exempt
def delete_cv_document(request, kind, learner_id, file_id):
    """Remove evidence from a field and delete the blob after its last use."""
    if request.method != "DELETE":
        return _error("Method not allowed.", 405)
    if kind not in KINDS:
        return _error(f"Unknown learner kind '{kind}'.", 400)

    subject = request.GET.get('subject')
    try:
        with transaction.atomic(using="enrolment"):
            learner = _lock_learner(kind, learner_id)
            row = (
                WizardCvJob.objects.select_for_update()
                .filter(learner_kind=kind, learner_id=learner_id)
                .first()
            )
            items = _items(row)
            item = next((i for i in items if i["id"] == str(file_id)), None)
            if item is None:
                return _error("Document not found.", 404)
            is_gcse = item.get('docKind') in SUBJECTS
            linked = _gcse_subjects(item) if is_gcse else set()
            if subject is not None and (subject not in SUBJECTS or not is_gcse):
                return _error('Choose a GCSE subject for this upload.', 400)
            if subject is not None and subject not in linked:
                return JsonResponse({'deleted': False, 'document': _public(item, include_name_review=admin_actor(request))})
            if len(linked) > 1:
                if subject is None:
                    return _error('Choose the GCSE subject to remove.', 400)
                [remaining_subject] = linked - {subject}
                result = (item.get('gcseResults') or {}).get(remaining_subject) or review_result('legacy')
                if item['docKind'] == subject:
                    item.pop('gcseAiStartedAt', None)
                item['docKind'] = remaining_subject
                names = item.get('gcseNameReview') if result.get('reason') == 'name_unconfirmed' else None
                _store_gcse_results(item, {remaining_subject: result}, pending_names=names)
                _save_documents(row, items, learner=learner, kind=kind, learner_id=learner_id)
                return JsonResponse({'deleted': False, 'document': _public(item, include_name_review=admin_actor(request))})
            storage_configured = azure_configured()
            is_cv = item.get('docKind') == 'cv'
            if storage_configured and not (is_gcse or is_cv):
                uploads.remove_blob(item)
            remaining = [i for i in items if i["id"] != str(file_id)]
            _save_documents(row, remaining, learner=learner if is_gcse else None,
                            kind=kind, learner_id=learner_id)
            if storage_configured and (is_gcse or is_cv):
                # Keep evidence available if its manifest removal rolls back.
                transaction.on_commit(lambda: uploads.remove_blob(item), using="enrolment")
    except DatabaseError as exc:
        logger.warning("Could not remove CV document: %s", exc)
        return _error("Could not remove the document record.", 502)

    return JsonResponse({"id": str(file_id), "deleted": True})
