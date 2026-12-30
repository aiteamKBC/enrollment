"""Contract wording editor on the existing immutable document-template tables.

No legal text is seeded here. Publication requires a complete reviewed draft and
an explicit authorised actor, and never edits a published version in place.
"""
from copy import deepcopy
import re
import uuid
from django.db import connections, transaction
from django.utils import timezone

from enrolment_api.document_templates.models import TemplateDraft, TemplateDraftRevision, TemplateVersion
from enrolment_api.document_templates.registry import digest
from .domain import ContractConflict
from .form_layout import default_layout, redesign_layout, validate_layout
from . import legal_review

DB = 'enrolment'
KEY = 'contract-of-services'
DECLARATIONS = {'authority', 'employer', 'terms', 'logo', 'marketing'}
MANDATORY = {'authority', 'employer', 'terms'}
PART_NUMBERS = [1, 2, 3, 4, 5]
BUILDER_SECTIONS = ['parties', 'programme', 'terms', 'funding', 'employment', 'declarations', 'signatures', 'appendices']
PLACEHOLDERS = {'learner.name', 'learner.email', 'organisation.name', 'organisation.company_registration_number',
                'organisation.address_1', 'representative.name', 'representative.email',
                'programme.title', 'programme.programme_ref', 'programme.start_date',
                'programme.planned_end_date', 'line_manager.name', 'contract.reference',
                'contract.date', 'provider.name'}
CUSTOM_SECTION_KEY = re.compile(r'^custom-[0-9a-f]{8,64}$')


def terms_text(parts):
    return '\n\n'.join(f"## {part['heading']}\n\n{part['body']}" for part in parts)


def blank_content():
    return {'schemaVersion': 1, 'documentKey': KEY, 'title': 'Contract of Services',
            'termsVersion': '', 'termsText': '', 'termsParts': [], 'completeParts': [],
            'legalStatus': 'draft', 'contractDeclarations': [], 'sourceHash': '',
            'sourceStatements': {}, 'missingClauses': [],
            'formLayout': default_layout(),
            'builderSections': [], 'disabledBuilderSections': [],
            'signatureRequirements': {'employerRepresentative': True, 'provider': True}}


def redesigned_content(original):
    """Prepare an unapproved successor; never replace a historical snapshot."""
    source = validate_content(original)
    if source['schemaVersion'] != 1:
        raise ContractConflict('The redesign requires the original contract draft.')
    result = deepcopy(source)
    result['schemaVersion'] = 2
    result['formLayout'] = redesign_layout()
    marketing = result['sourceStatements'].get('marketing')
    if marketing and not any(row['key'] == 'marketing' for row in result['contractDeclarations']):
        result['contractDeclarations'].append({'key': 'marketing', 'text': marketing, 'required': False})
    return validate_content(result)


def validate_content(raw, *, publishing=False, review_decision=None):
    if not isinstance(raw, dict) or raw.get('documentKey') != KEY or raw.get('schemaVersion') not in {1, 2}:
        raise ContractConflict('Invalid Contract of Services template format.')
    if raw.get('title') != 'Contract of Services':
        raise ContractConflict('Contract template identity cannot be changed.')
    version, parts_raw = raw.get('termsVersion'), raw.get('termsParts')
    if not isinstance(version, str) or len(version) > 100 or not isinstance(parts_raw, list) or len(parts_raw) > 5:
        raise ContractConflict('Terms version or text is invalid.')
    parts_clean = []
    for part in parts_raw:
        if (not isinstance(part, dict) or set(part) != {'number', 'heading', 'body'}
                or type(part['number']) is not int or part['number'] not in PART_NUMBERS
                or not isinstance(part['heading'], str) or len(part['heading']) > 200
                or not isinstance(part['body'], str) or len(part['body']) > 40000):
            raise ContractConflict('Each Terms part needs a number, heading and text.')
        parts_clean.append({'number': part['number'], 'heading': part['heading'].strip(),
                            'body': part['body'].strip()})
    if [part['number'] for part in parts_clean] != PART_NUMBERS[:len(parts_clean)]:
        raise ContractConflict('Terms parts must be ordered from Part 1 to Part 5.')
    terms = terms_text(parts_clean)
    if len(terms) > 200000:
        raise ContractConflict('Terms text is too long.')
    parts = raw.get('completeParts')
    if not isinstance(parts, list) or any(type(part) is not int or part not in range(1, 6) for part in parts) or len(parts) != len(set(parts)):
        raise ContractConflict('Legal parts must be distinct numbers from 1 to 5.')
    declarations = raw.get('contractDeclarations')
    if not isinstance(declarations, list) or len(declarations) > len(DECLARATIONS):
        raise ContractConflict('Contract declarations are invalid.')
    seen = set()
    for row in declarations:
        if (not isinstance(row, dict) or row.get('key') not in DECLARATIONS or row['key'] in seen
                or not isinstance(row.get('text'), str) or len(row['text']) > 4000
                or type(row.get('required')) is not bool):
            raise ContractConflict('Contract declaration settings are invalid.')
        if row['key'] in MANDATORY and not row['required']:
            raise ContractConflict('Mandatory declarations cannot be optional.')
        if row['key'] not in MANDATORY and row['required']:
            raise ContractConflict('Optional consent cannot become mandatory.')
        seen.add(row['key'])
    source_hash = raw.get('sourceHash', '')
    source_statements = raw.get('sourceStatements', {})
    missing_clauses = raw.get('missingClauses', [])
    if (not isinstance(source_hash, str) or len(source_hash) > 64
            or not isinstance(source_statements, dict)
            or set(source_statements) - {'authority', 'employer', 'acceptance', 'dataProcessing', 'marketing', 'logo'}
            or any(not isinstance(value, str) or len(value) > 4000 for value in source_statements.values())
            or not isinstance(missing_clauses, list) or len(missing_clauses) > 20
            or any(not isinstance(item, str) or not item.strip() or len(item) > 200 for item in missing_clauses)):
        raise ContractConflict('Source provenance or missing-clause status is invalid.')
    signatures = raw.get('signatureRequirements')
    if (not isinstance(signatures, dict) or set(signatures) != {'employerRepresentative', 'provider'}
            or signatures['employerRepresentative'] is not True or type(signatures['provider']) is not bool):
        raise ContractConflict('Contract signature requirements are invalid.')
    form_layout = validate_layout(raw.get('formLayout'))
    if (raw['schemaVersion'] == 2) != bool(form_layout and form_layout[0]['key'] == 'agreement'):
        raise ContractConflict('Contract content and form structure versions differ.')
    builder_raw = raw.get('builderSections', [])
    disabled = raw.get('disabledBuilderSections', [])
    if (not isinstance(builder_raw, list) or len(builder_raw) > 24
            or not isinstance(disabled, list) or any(not isinstance(key, str) for key in disabled)
            or len(disabled) != len(set(disabled))
            or any(key not in BUILDER_SECTIONS or key in {'declarations', 'terms', 'signatures'} for key in disabled)):
        raise ContractConflict('Contract Builder sections are invalid.')
    builder_clean = []
    for row in builder_raw:
        if (not isinstance(row, dict) or set(row) not in ({'key', 'heading', 'body'}, {'key', 'heading', 'body', 'clauses'})
                or not isinstance(row.get('key'), str)
                or (row['key'] not in BUILDER_SECTIONS and not CUSTOM_SECTION_KEY.fullmatch(row['key']))
                or row['key'] in disabled
                or any(existing['key'] == row['key'] for existing in builder_clean)
                or not isinstance(row['heading'], str) or len(row['heading']) > 200
                or not isinstance(row['body'], str) or len(row['body']) > 12000):
            raise ContractConflict('A Builder section needs a unique key, heading and text.')
        clauses = row.get('clauses', [])
        if (not isinstance(clauses, list) or len(clauses) > 30
                or any(not isinstance(clause, dict) or set(clause) != {'id', 'body'}
                       or not isinstance(clause['id'], str) or len(clause['id']) > 80
                       or not isinstance(clause['body'], str) or len(clause['body']) > 12000
                       for clause in clauses)
                or len({clause['id'] for clause in clauses}) != len(clauses)
                or sum(len(clause['body']) for clause in clauses) + len(row['body']) > 12000):
            raise ContractConflict('Builder clauses are invalid or too long.')
        text = '\n'.join([row['body'], *(clause['body'] for clause in clauses)])
        token_pattern = r'{{\s*([^{}]+?)\s*}}'
        if (set(re.findall(token_pattern, text)) - PLACEHOLDERS
                or '{{' in re.sub(token_pattern, '', text)
                or '}}' in re.sub(token_pattern, '', text)
                or '{{' in row['heading'] or '}}' in row['heading']):
            raise ContractConflict('The Builder section contains an unknown dynamic field.')
        clean_row = {'key': row['key'], 'heading': row['heading'].strip(), 'body': row['body']}
        if 'clauses' in row:
            clean_row['clauses'] = deepcopy(clauses)
        builder_clean.append(clean_row)
    if publishing and any('{{' in part['body'] or '}}' in part['body'] for part in parts_clean):
        raise ContractConflict('Terms text contains an unresolved dynamic field.')
    if publishing and any(not row['heading'] for row in builder_clean):
        raise ContractConflict('Every included contract section needs a heading.')
    accepted_review = review_decision is not None and legal_review.valid_decision(raw, review_decision)
    if review_decision is not None and not accepted_review:
        raise ContractConflict('The legal review decision is invalid for this revision.')
    if publishing and legal_review.assessment(raw)['findings'] and not accepted_review:
        raise ContractConflict('Explicit authorised acceptance of the retained review findings is required.')
    if publishing and ((missing_clauses and not accepted_review) or not version.strip() or len(parts_clean) != 5
                       or any(not part['heading'] or not part['body'] for part in parts_clean)
                       or parts != PART_NUMBERS
                       or not MANDATORY.issubset(seen)
                       or any(not row['text'].strip() for row in declarations if row['key'] in MANDATORY)
                       or any(row['key'] in {'logo', 'marketing'} and not row['text'].strip() for row in declarations)):
        raise ContractConflict('Complete approved Terms and mandatory declarations are required before publication.')
    clean = blank_content()
    clean.update(schemaVersion=raw['schemaVersion'], termsVersion=version.strip(), termsText=terms, termsParts=parts_clean, completeParts=parts,
                 contractDeclarations=deepcopy(declarations), signatureRequirements=deepcopy(signatures),
                 sourceHash=source_hash, sourceStatements=deepcopy(source_statements),
                 formLayout=form_layout,
                 missingClauses=deepcopy(missing_clauses), builderSections=builder_clean,
                 disabledBuilderSections=deepcopy(disabled))
    return clean


def current_version():
    return TemplateVersion.objects.using(DB).filter(template_id=KEY, document_key=KEY).order_by('-number').first()


def _template_lock():
    """Serialise first creation as well as updates and publication."""
    if connections[DB].vendor == 'postgresql':
        with connections[DB].cursor() as cursor:
            cursor.execute("SET LOCAL lock_timeout = '5s'")
            cursor.execute('SELECT pg_advisory_xact_lock(780664001, hashtext(%s))', [KEY])


def _head(draft):
    if not draft or not draft.head_revision_id:
        raise ContractConflict('Contract draft history needs setup before editing.')
    head = TemplateDraftRevision.objects.using(DB).get(pk=draft.head_revision_id)
    if (head.template_id != KEY or head.document_key != KEY or head.revision != draft.revision
            or head.base_version != draft.base_version or head.content != draft.content
            or head.content_hash != digest(draft.content)):
        raise ContractConflict('Contract draft history does not match the active draft.')
    return head


def _draft_payload(draft):
    head = _head(draft) if draft.head_revision_id else None
    return {'revision': draft.revision, 'baseVersion': draft.base_version,
            'content': deepcopy(draft.content), 'updatedAt': draft.updated_at.isoformat(),
            'updatedBy': draft.updated_by,
            'draftSeriesId': str(head.draft_series_id) if head else None,
            'snapshotId': str(head.pk) if head else None,
            'contentHash': head.content_hash if head else digest(draft.content),
            'historyReady': bool(head), 'legalReview': legal_review.assessment(draft.content)}


def _snapshot_payload(row, *, active=False):
    return {'id': str(row.pk), 'draftSeriesId': str(row.draft_series_id),
            'revision': row.revision, 'parentId': str(row.parent_id) if row.parent_id else None,
            'restoredFromId': str(row.restored_from_id) if row.restored_from_id else None,
            'baseVersion': row.base_version,
            'copiedFromVersionId': str(row.copied_from_version_id) if row.copied_from_version_id else None,
            'contentHash': row.content_hash, 'createdAt': row.created_at.isoformat(),
            'createdBy': row.created_by, 'action': row.action, 'active': active}


def _append(content, *, series_id, revision, parent, base, actor, action,
            copied_from_version=None, restored_from=None, created_at=None):
    return TemplateDraftRevision.objects.using(DB).create(
        template_id=KEY, document_key=KEY, draft_series_id=series_id,
        revision=revision, parent=parent, restored_from=restored_from, base_version=base,
        copied_from_version=copied_from_version, content=deepcopy(content),
        content_hash=digest(content), created_by=actor, action=action,
        **({'created_at': created_at} if created_at else {}))


def _advance(draft, snapshot, *, actor):
    draft.revision = snapshot.revision
    draft.content = deepcopy(snapshot.content)
    draft.head_revision = snapshot
    draft.updated_by = actor
    draft.save(using=DB, update_fields=['revision', 'content', 'head_revision', 'updated_by', 'updated_at'])
    return _draft_payload(draft)


def _check_expected(draft, *, revision, content_hash, base_version=None):
    head = _head(draft)
    if (type(revision) is not int or revision != draft.revision
            or content_hash != head.content_hash
            or (base_version is not None and base_version != draft.base_version)):
        raise ContractConflict('Template draft changed; reload or compare before saving.')
    current = current_version()
    if draft.base_version != (str(current.pk) if current else 'new'):
        raise ContractConflict('A newer template was published; reload the draft.')
    return head


def capture_baseline(*, expected_hash):
    """Explicit migration backfill; refuses any unexpected live draft."""
    with transaction.atomic(using=DB):
        _template_lock()
        draft = TemplateDraft.objects.using(DB).select_for_update().get(pk=KEY, document_key=KEY)
        if draft.revision != 1 or draft.base_version != 'new' or digest(draft.content) != expected_hash:
            raise ContractConflict('The contract draft differs from the approved revision 1 baseline.')
        if draft.head_revision_id:
            head = _head(draft)
            if head.action != 'baseline':
                raise ContractConflict('The contract baseline history is inconsistent.')
            return _snapshot_payload(head, active=True)
        row = _append(draft.content, series_id=uuid.uuid4(), revision=1, parent=None,
                      base=draft.base_version, actor=draft.updated_by, action='baseline',
                      created_at=draft.updated_at)
        draft.head_revision = row
        draft.save(using=DB, update_fields=['head_revision'])
        return _snapshot_payload(row, active=True)


def overview():
    current = current_version()
    draft = TemplateDraft.objects.using(DB).filter(pk=KEY, document_key=KEY).first()
    versions = list(TemplateVersion.objects.using(DB).filter(template_id=KEY, document_key=KEY).order_by('-number'))
    return {'draft': _draft_payload(draft) if draft else None,
            'current': _version(current) if current else None,
            'versions': [_version(row) for row in versions]}


def _version(row):
    return {'id': str(row.pk), 'number': row.number, 'contentHash': row.content_hash,
            'publishedAt': row.published_at.isoformat(), 'publishedBy': row.published_by,
            'approvalNote': row.approval_note, 'termsVersion': row.content.get('termsVersion'),
            'sourceDraftSnapshotId': str(row.source_draft_snapshot_id) if row.source_draft_snapshot_id else None,
            'superseded': row.pk != current_version().pk,
            'legalReviewDecision': deepcopy(row.content.get('legalReviewDecision'))}


def revision_history(*, limit=50, offset=0):
    if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or offset < 0:
        raise ValueError('Invalid revision history page.')
    draft = TemplateDraft.objects.using(DB).filter(pk=KEY).first()
    rows = TemplateDraftRevision.objects.using(DB).filter(template_id=KEY).order_by('-created_at', '-revision', '-id')
    return {'count': rows.count(), 'results': [_snapshot_payload(row, active=bool(
        draft and draft.head_revision_id == row.pk)) for row in rows[offset:offset + limit]]}


def revision_detail(snapshot_id):
    row = TemplateDraftRevision.objects.using(DB).get(pk=snapshot_id, template_id=KEY)
    if digest(row.content) != row.content_hash:
        raise ContractConflict('The contract revision failed its integrity check.')
    draft = TemplateDraft.objects.using(DB).filter(pk=KEY).first()
    return {'revision': _snapshot_payload(row, active=bool(draft and draft.head_revision_id == row.pk)),
            'content': deepcopy(row.content)}


def compare_revisions(left_id, right_id):
    left, right = revision_detail(left_id), revision_detail(right_id)
    before, after = left['content'], right['content']
    return {'left': left['revision'], 'right': right['revision'],
            'changedKeys': sorted(key for key in before.keys() | after.keys()
                                  if before.get(key) != after.get(key))}


def save_draft(content, *, revision, base_version, content_hash, actor):
    if 'legalReviewDecision' in content:
        raise ContractConflict('Legal approval evidence can only be recorded by the authorised publication workflow.')
    clean = validate_content(content)
    with transaction.atomic(using=DB):
        _template_lock()
        draft = TemplateDraft.objects.using(DB).select_for_update().get(pk=KEY, document_key=KEY)
        head = _check_expected(draft, revision=revision, content_hash=content_hash,
                               base_version=base_version)
        if digest(clean) == head.content_hash:
            return _draft_payload(draft)
        row = _append(clean, series_id=head.draft_series_id, revision=revision + 1,
                      parent=head, base=draft.base_version, actor=actor, action='save')
        return _advance(draft, row, actor=actor)


def create_draft(*, actor):
    with transaction.atomic(using=DB):
        _template_lock()
        existing = TemplateDraft.objects.using(DB).select_for_update().filter(pk=KEY).first()
        if existing:
            return _draft_payload(existing)
        current = current_version()
        content = deepcopy(current.content) if current else blank_content()
        content.pop('legalApprovedBy', None)
        content.pop('legalApprovedAt', None)
        content.pop('legalReviewDecision', None)
        content['legalStatus'] = 'draft'
        base = str(current.pk) if current else 'new'
        snapshot = _append(content, series_id=uuid.uuid4(), revision=1, parent=None,
                           base=base, actor=actor, action='fork', copied_from_version=current)
        row = TemplateDraft.objects.using(DB).create(template_id=KEY, document_key=KEY,
            base_version=base, revision=1, content=content, updated_by=actor,
            head_revision=snapshot)
        return _draft_payload(row)


def create_draft_from_version(version_id, *, actor):
    """Fork archived wording into the single editable draft without changing publication."""
    with transaction.atomic(using=DB):
        _template_lock()
        if TemplateDraft.objects.using(DB).select_for_update().filter(pk=KEY).exists():
            raise ContractConflict('Publish or discard the working draft before starting another version.')
        source = TemplateVersion.objects.using(DB).get(pk=version_id, template_id=KEY, document_key=KEY)
        current = current_version()
        content = deepcopy(source.content)
        content.pop('legalApprovedBy', None)
        content.pop('legalApprovedAt', None)
        content.pop('legalReviewDecision', None)
        content['legalStatus'] = 'draft'
        base = str(current.pk) if current else 'new'
        snapshot = _append(content, series_id=uuid.uuid4(), revision=1, parent=None,
                           base=base, actor=actor, action='fork', copied_from_version=source)
        row = TemplateDraft.objects.using(DB).create(template_id=KEY, document_key=KEY,
            base_version=base, revision=1, content=content, updated_by=actor,
            head_revision=snapshot)
        return {**_draft_payload(row), 'createdFromVersion': str(source.pk)}


def discard_draft(*, revision, snapshot_id, content_hash):
    """Remove only the matching working draft and retain its saved revision history."""
    with transaction.atomic(using=DB):
        _template_lock()
        draft = TemplateDraft.objects.using(DB).select_for_update().filter(pk=KEY, document_key=KEY).first()
        if not draft:
            return
        head = _head(draft) if draft.head_revision_id else None
        if (type(revision) is not int or revision != draft.revision
                or snapshot_id != (str(head.pk) if head else None)
                or content_hash != (head.content_hash if head else digest(draft.content))):
            raise ContractConflict('The working draft changed. Reload it before discarding.')
        if connections[DB].vendor == 'postgresql':
            with connections[DB].cursor() as cursor:
                cursor.execute("SELECT set_config('enrolment.contract_draft_discard_head', %s, true)",
                               [str(head.pk) if head else 'legacy'])
        draft.delete(using=DB)
        if connections[DB].vendor == 'postgresql':
            with connections[DB].cursor() as cursor:
                cursor.execute("SELECT set_config('enrolment.contract_draft_discard_head', '', true)")


def fork_working_revision(*, revision, content_hash, actor):
    with transaction.atomic(using=DB):
        _template_lock()
        draft = TemplateDraft.objects.using(DB).select_for_update().get(pk=KEY, document_key=KEY)
        head = _check_expected(draft, revision=revision, content_hash=content_hash)
        row = _append(head.content, series_id=head.draft_series_id, revision=revision + 1,
                      parent=head, base=draft.base_version, actor=actor, action='fork')
        return _advance(draft, row, actor=actor)


def restore_revision(snapshot_id, *, revision, content_hash, actor):
    with transaction.atomic(using=DB):
        _template_lock()
        draft = TemplateDraft.objects.using(DB).select_for_update().get(pk=KEY, document_key=KEY)
        head = _check_expected(draft, revision=revision, content_hash=content_hash)
        source = TemplateDraftRevision.objects.using(DB).get(pk=snapshot_id, template_id=KEY)
        if digest(source.content) != source.content_hash:
            raise ContractConflict('The selected contract revision failed its integrity check.')
        if source.content_hash == head.content_hash:
            return _draft_payload(draft)
        restored = validate_content(source.content)
        row = _append(restored, series_id=head.draft_series_id, revision=revision + 1,
                      parent=head, base=draft.base_version, actor=actor, action='restore',
                      restored_from=source)
        return _advance(draft, row, actor=actor)


def preview_draft(*, revision):
    draft = TemplateDraft.objects.using(DB).filter(pk=KEY).first()
    if not draft or draft.revision != revision:
        raise ContractConflict('Save the current draft before previewing.')
    return {'content': validate_content(draft.content), 'notice': 'Draft preview only. No contract was issued.'}


def publish_draft(*, revision, content_hash, actor, approval_note=None,
                  accept_review_findings=False, reviewed_parts=None, actor_account_id=None,
                  publication_confirmed=False):
    if publication_confirmed is not True and (
            not isinstance(approval_note, str) or not approval_note.strip() or len(approval_note) > 2000):
        raise ContractConflict('A written approval note is required.')
    with transaction.atomic(using=DB):
        _template_lock()
        draft = TemplateDraft.objects.using(DB).select_for_update().filter(pk=KEY).first()
        if not draft:
            raise ContractConflict('Save and review the current draft before publication.')
        head = _check_expected(draft, revision=revision, content_hash=content_hash)
        current = current_version()
        if draft.base_version != (str(current.pk) if current else 'new'):
            raise ContractConflict('A newer template was published; reload the draft.')
        stamp = timezone.now().isoformat()
        decision = None
        review_content = deepcopy(draft.content)
        if publication_confirmed is True:
            if actor_account_id is None or not actor:
                raise ContractConflict('An authenticated administrator must confirm publication.')
            # One explicit confirmation approves publication and eligible findings.
            # Eligibility is resolved from the locked source, never client flags.
            accept_review_findings = legal_review.assessment(draft.content)['canAcceptUnchanged']
            reviewed_parts = PART_NUMBERS[:]
            approval_note = (f'Publication confirmed by administrator account {actor_account_id}; '
                             + ('eligible documented findings accepted unchanged and retained for future review.'
                                if accept_review_findings else 'complete contract approved for publication.'))
        if accept_review_findings is True:
            decision = legal_review.decision_for(draft.content, head,
                reviewer_email=actor, reviewer_account_id=actor_account_id,
                note=approval_note, reviewed_at=stamp, reviewed_parts=reviewed_parts)
            if publication_confirmed is True:
                decision['confirmationAction'] = 'confirm_and_publish'
            # The explicit final review completes review metadata in the new
            # published copy only. The exact source draft stays immutable.
            review_content['completeParts'] = PART_NUMBERS[:]
        content = validate_content(review_content, publishing=True, review_decision=decision)
        content.update(legalStatus='approved', legalApprovedBy=actor,
                       legalApprovedAt=stamp)
        if decision is not None:
            content['legalReviewDecision'] = decision
        version = TemplateVersion.objects.using(DB).create(template_id=KEY, document_key=KEY,
            number=(current.number + 1 if current else 1), content=content,
            content_hash=digest(content), published_by=actor, approval_note=approval_note.strip(),
            source_draft_snapshot=head)
        draft.delete(using=DB)
        return _version(version)


def version_detail(version_id):
    row = TemplateVersion.objects.using(DB).get(pk=version_id, template_id=KEY, document_key=KEY)
    return {'version': _version(row), 'content': deepcopy(row.content)}
