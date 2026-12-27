"""Read-only readiness for the current eight-item signing package."""
from hashlib import sha256
import json

from django.core.validators import validate_email
from django.core.exceptions import ValidationError

from learner_api.models import EnrolmentUser, OrganisationContact
from login.models import LoginAccount, SUBJECT_EMPLOYER, SUBJECT_LEARNER
from programme_suitability.models import SuitabilityRplReport
from programme_suitability.rpl_report import _context, _reports_for_context
from programme_suitability.models import Assessment

from .document_templates import revisions
from .document_templates.models import IssuedTemplate
from .document_templates.registry import REVIEW_KEYS, seed

DOCUMENT_KEYS = ('apprenticeship-agreement', 'ilr', 'training-plan', 'written-agreement')
KEYS = (*DOCUMENT_KEYS, *REVIEW_KEYS.values())
REVIEW_TYPES = {key: review_type for review_type, key in REVIEW_KEYS.items()}


def _valid_email(value):
    try:
        validate_email(value or '')
        return True
    except ValidationError:
        return False


def _report_ready(learner):
    try:
        assessment = Assessment.objects.filter(learner_id=learner.pk).first()
        context = _context(learner, 'apprenticeship', assessment)
        report = _reports_for_context('apprenticeship', learner.pk, context).filter(
            status=SuitabilityRplReport.STATUS_FINALISED,
            suitability_outcome=SuitabilityRplReport.SUITABILITY_SUITABLE,
            finalised_at__isnull=False,
        ).order_by('-report_version', '-updated_at').first()
        return report is not None
    except (ValueError, TypeError):
        return False


def _issued_item(learner, key):
    issue = IssuedTemplate.objects.filter(
        learner_id=learner.pk, learner_kind='apprenticeship', document_key=key,
    ).order_by('-issued_at', '-id').first()
    current = revisions.source_record(key, learner.pk)
    source = revisions.source_record(key, learner.pk, issue.source_id) if issue else current
    if source is None or current is None:
        return None
    # A finalized revision is another current version of the same issued item.
    revision = revisions.current_revision(key, source) if issue else None
    if revision and revision.signature_method == 'sign-again':
        signing = revisions.source_record(key, learner.pk, revision.signing_source_id) if revision.signing_source_id else None
        if signing is None or signing.pk != current.pk or (key in REVIEW_TYPES and signing.status not in ('issued', 'completed')) or (key not in REVIEW_TYPES and signing.status != 'active'):
            return None
    elif source.pk != current.pk or (key in REVIEW_TYPES and (source.status not in ('issued', 'completed') or not source.form_completed)) or (key not in REVIEW_TYPES and source.status != 'active'):
        return None
    return {'key': key, 'title': (revision.content.get('title') if revision else None)
            or (issue.template_snapshot.get('content', {}).get('title') if issue else None) or seed(key)['title'],
            'issueId': str(issue.pk) if issue else f'legacy:{source.pk}', 'revisionId': str(revision.pk) if revision else None,
            'version': revision.number if revision else 1}


def _manager(learner):
    if not learner.line_manager_contact_id or not learner.organisation_id:
        return None, 'Assign an authorised manager to this learner.'
    contact = OrganisationContact.objects.filter(
        pk=learner.line_manager_contact_id, organisation_id=learner.organisation_id,
        contact_type__in=(OrganisationContact.LINE_MANAGER, OrganisationContact.BOTH),
    ).first()
    if contact is None or not _valid_email(contact.contact_email) or not (contact.contact_name or '').strip():
        return None, 'The assigned manager contact needs a name and valid email.'
    account = LoginAccount.objects.filter(
        subject_type=SUBJECT_EMPLOYER, subject_id=contact.pk,
        role='employer', is_active=True,
    ).first()
    if account is None or account.email.strip().casefold() != contact.contact_email.strip().casefold():
        return None, 'The manager needs an active employer account for this contact and email.'
    return contact, ''


def _learner_access(learner):
    return LoginAccount.objects.filter(
        subject_type=SUBJECT_LEARNER, subject_id=learner.pk, role='learner',
        is_active=True, email__iexact=(learner.email or '').strip(),
    ).exists()


def readiness(learner_id):
    learner = EnrolmentUser.all_learners.filter(pk=learner_id, learner_type='apprenticeship').first()
    if learner is None:
        return None
    report_ready = _report_ready(learner)
    items = [_issued_item(learner, key) for key in KEYS]
    issued = [item for item in items if item]
    missing = [seed(key)['title'] for key, item in zip(KEYS, items) if not item]
    learner_valid = _valid_email(learner.email)
    learner_named = bool((learner.username or '').strip())
    learner_access = learner_valid and _learner_access(learner)
    manager, manager_reason = _manager(learner)
    if not learner_valid:
        learner_reason = 'The learner has no valid account email.'
    elif not learner_named:
        learner_reason = 'The learner needs a verified name before an invitation is sent.'
    elif not learner_access:
        learner_reason = 'The learner needs an active account for this email.'
    elif not report_ready:
        learner_reason = 'Finalise a suitable Suitability & RPL Report first.'
    elif missing:
        learner_reason = f'{len(issued)} of 8 required items issued — {len(missing)} remaining.'
    else:
        learner_reason = ''
    if not manager_reason and not learner_valid:
        manager_reason = 'A valid learner email is required for the manager CC.'
    if not manager_reason and not learner_named:
        manager_reason = 'The learner needs a verified name before an invitation is sent.'
    manager_reason = learner_reason if not report_ready or missing else manager_reason
    fingerprint = sha256(json.dumps([
        [item['key'], item['issueId'], item['revisionId'], item['version']] for item in issued
    ], separators=(',', ':')).encode()).hexdigest() if len(issued) == 8 else None
    return {'learner': learner, 'manager': manager, 'items': issued, 'missing': missing,
            'documentsIssued': sum(item is not None for item in items[:4]),
            'reviewsIssued': sum(item is not None for item in items[4:]),
            'reportReady': report_ready, 'fingerprint': fingerprint,
            'learnerReady': not learner_reason, 'learnerReason': learner_reason,
            'managerReady': not manager_reason, 'managerReason': manager_reason}
