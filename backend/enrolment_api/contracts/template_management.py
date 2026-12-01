"""Contract wording editor on the existing immutable document-template tables.

No legal text is seeded here. Publication requires a complete reviewed draft and
an explicit authorised actor, and never edits a published version in place.
"""
from copy import deepcopy
import re
from django.db import transaction
from django.utils import timezone

from enrolment_api.document_templates.models import TemplateDraft, TemplateVersion
from enrolment_api.document_templates.registry import digest
from .domain import ContractConflict
from .form_layout import default_layout, validate_layout

DB = 'enrolment'
KEY = 'contract-of-services'
DECLARATIONS = {'authority', 'employer', 'terms', 'logo'}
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


def validate_content(raw, *, publishing=False):
    if not isinstance(raw, dict) or raw.get('documentKey') != KEY or raw.get('schemaVersion') != 1:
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
    if publishing and (missing_clauses or not version.strip() or len(parts_clean) != 5
                       or any(not part['heading'] or not part['body'] for part in parts_clean)
                       or parts != PART_NUMBERS
                       or not MANDATORY.issubset(seen)
                       or any(not row['text'].strip() for row in declarations if row['key'] in MANDATORY)
                       or any(row['key'] == 'logo' and not row['text'].strip() for row in declarations)):
        raise ContractConflict('Complete approved Terms and mandatory declarations are required before publication.')
    clean = blank_content()
    clean.update(termsVersion=version.strip(), termsText=terms, termsParts=parts_clean, completeParts=parts,
                 contractDeclarations=deepcopy(declarations), signatureRequirements=deepcopy(signatures),
                 sourceHash=source_hash, sourceStatements=deepcopy(source_statements),
                 formLayout=form_layout,
                 missingClauses=deepcopy(missing_clauses), builderSections=builder_clean,
                 disabledBuilderSections=deepcopy(disabled))
    return clean


def current_version():
    return TemplateVersion.objects.using(DB).filter(template_id=KEY, document_key=KEY).order_by('-number').first()


def overview():
    current = current_version()
    draft = TemplateDraft.objects.using(DB).filter(pk=KEY, document_key=KEY).first()
    versions = list(TemplateVersion.objects.using(DB).filter(template_id=KEY, document_key=KEY).order_by('-number'))
    return {'draft': {'revision': draft.revision, 'baseVersion': draft.base_version,
                      'content': draft.content, 'updatedAt': draft.updated_at.isoformat(),
                      'updatedBy': draft.updated_by} if draft else None,
            'current': _version(current) if current else None,
            'versions': [_version(row) for row in versions]}


def _version(row):
    return {'id': str(row.pk), 'number': row.number, 'contentHash': row.content_hash,
            'publishedAt': row.published_at.isoformat(), 'publishedBy': row.published_by,
            'approvalNote': row.approval_note, 'termsVersion': row.content.get('termsVersion'),
            'superseded': row.pk != current_version().pk}


def save_draft(content, *, revision, base_version, actor):
    clean = validate_content(content)
    with transaction.atomic(using=DB):
        current = current_version()
        base = str(current.pk) if current else 'new'
        draft = TemplateDraft.objects.using(DB).select_for_update().filter(pk=KEY).first()
        if revision != (draft.revision if draft else 0) or base_version != base or (draft and draft.base_version != base):
            raise ContractConflict('Template draft changed; reload before saving.')
        next_revision = revision + 1
        TemplateDraft.objects.using(DB).update_or_create(pk=KEY, defaults={
            'document_key': KEY, 'base_version': base, 'revision': next_revision,
            'content': clean, 'updated_by': actor})
        return {'revision': next_revision, 'baseVersion': base, 'content': clean}


def create_draft(*, actor):
    with transaction.atomic(using=DB):
        existing = TemplateDraft.objects.using(DB).select_for_update().filter(pk=KEY).first()
        if existing:
            return {'revision': existing.revision, 'baseVersion': existing.base_version, 'content': existing.content}
        current = current_version()
        content = deepcopy(current.content) if current else blank_content()
        content.pop('legalApprovedBy', None)
        content.pop('legalApprovedAt', None)
        content['legalStatus'] = 'draft'
        base = str(current.pk) if current else 'new'
        row = TemplateDraft.objects.using(DB).create(template_id=KEY, document_key=KEY,
            base_version=base, revision=1, content=content, updated_by=actor)
        return {'revision': row.revision, 'baseVersion': base, 'content': content}


def create_draft_from_version(version_id, *, actor):
    """Fork archived wording into the single editable draft without changing publication."""
    with transaction.atomic(using=DB):
        if TemplateDraft.objects.using(DB).select_for_update().filter(pk=KEY).exists():
            raise ContractConflict('Save or publish the existing draft before starting another version.')
        source = TemplateVersion.objects.using(DB).get(pk=version_id, template_id=KEY, document_key=KEY)
        current = current_version()
        content = deepcopy(source.content)
        content.pop('legalApprovedBy', None)
        content.pop('legalApprovedAt', None)
        content['legalStatus'] = 'draft'
        base = str(current.pk) if current else 'new'
        row = TemplateDraft.objects.using(DB).create(template_id=KEY, document_key=KEY,
            base_version=base, revision=1, content=content, updated_by=actor)
        return {'revision': row.revision, 'baseVersion': row.base_version, 'content': content,
                'createdFromVersion': str(source.pk)}


def preview_draft(*, revision):
    draft = TemplateDraft.objects.using(DB).filter(pk=KEY).first()
    if not draft or draft.revision != revision:
        raise ContractConflict('Save the current draft before previewing.')
    return {'content': validate_content(draft.content), 'notice': 'Draft preview only. No contract was issued.'}


def publish_draft(*, revision, approval_note, actor):
    if not isinstance(approval_note, str) or not approval_note.strip() or len(approval_note) > 2000:
        raise ContractConflict('A written approval note is required.')
    with transaction.atomic(using=DB):
        draft = TemplateDraft.objects.using(DB).select_for_update().filter(pk=KEY).first()
        if not draft or draft.revision != revision:
            raise ContractConflict('Save and review the current draft before publication.')
        current = current_version()
        if draft.base_version != (str(current.pk) if current else 'new'):
            raise ContractConflict('A newer template was published; reload the draft.')
        content = validate_content(draft.content, publishing=True)
        content.update(legalStatus='approved', legalApprovedBy=actor,
                       legalApprovedAt=timezone.now().isoformat())
        version = TemplateVersion.objects.using(DB).create(template_id=KEY, document_key=KEY,
            number=(current.number + 1 if current else 1), content=content,
            content_hash=digest(content), published_by=actor, approval_note=approval_note.strip())
        draft.delete(using=DB)
        return _version(version)


def version_detail(version_id):
    row = TemplateVersion.objects.using(DB).get(pk=version_id, template_id=KEY, document_key=KEY)
    return {'version': _version(row), 'content': deepcopy(row.content)}
