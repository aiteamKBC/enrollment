"""Transactional backend foundation. No routes or onboarding gate use this yet."""
import hashlib
import json
import base64
import os
from copy import deepcopy
from django.db import connections, transaction
from django.utils import timezone

from learner_api.models import EnrolmentUser, Organisation
from learner_api.learning_providers import provider_snapshot
from learner_api.mappers import ValidationError as ContactValidationError
from learner_api.organisation_contacts import (MANAGER, REPRESENTATIVE, match_or_create_contact,
                                                representative_contacts)
from login.identity import ensure_account, normalize_email
from login.models import LoginAccount
from .catalogue import BY_PATH
from .form_layout import custom_fields, validate_layout, DISPLAY_KINDS
from .domain import ContractConflict, completion_valid, is_sensitive, issuance_missing, merge_answers, transition, validated_answers
from .template import approved_terms, is_kbc_provider, issued_binding_matches, require_provider_terms
from .request_reads import once, bound_version
from .models import (Contract, ContractCorrection, ContractEvent, ContractInvitation,
                     ContractScope, ContractSignature, EmployerMembership, ManagerAssignment)

DB = 'enrolment'
SECTION_GROUPS = {'employer': {'representative', 'organisation'}, 'learner': {'learner'},
                  'programme': {'programme', 'funding'}}


def source_provenance(metadata):
    if metadata and metadata.get('source_entity')=='approved_correction' and metadata.get('correction_status')=='applied':
        return metadata.get('original_source') or metadata
    return metadata or {}


def _section_for_group(group, contract=None):
    if contract and group in {'organisation','representative','learner'} and _contract_layout(contract)[0]['key']=='agreement':
        return 'agreement'
    return next((section for section, groups in SECTION_GROUPS.items() if group in groups), None)


def _contract_layout(contract):
    """Read the bound version; synthetic, unissued contracts use the original layout."""
    version_id = getattr(contract, 'template_version_id', None)
    return _layout_for_version(version_id)


@once
def _layout_for_version(version_id):
    from .form_layout import default_layout
    if version_id is None:
        return default_layout()
    from enrolment_api.document_templates.models import TemplateVersion
    version = bound_version(version_id)
    return validate_layout(version.content.get('formLayout'))


def _missing_section_confirmations(contract):
    layout = _contract_layout(contract)
    source_sections = {'employer', 'learner', 'programme'} if layout[0]['key'] != 'agreement' else {'agreement', 'programme'}
    path_sections = {item['path']: section['key'] for section in layout for item in section['fields']}
    sourced_sections = {path_sections.get(path) for path in ((contract.draft_source or {}).get('fields') or {})}
    sourced_sections &= source_sections
    confirmations = (contract.draft_source or {}).get('section_confirmations') or {}
    return [f'{section}_section_confirmation' for section in sorted(sourced_sections - {None})
            if section not in confirmations]


def _sourced_master_value(contract, group, key):
    """Only a populated value traced to a master source needs a correction."""
    if group not in {'representative', 'organisation', 'learner', 'programme'}:
        return False
    metadata = ((contract.draft_source or {}).get('fields') or {}).get(f'{group}.{key}')
    return bool(metadata and metadata.get('value') is not None and metadata.get('value') != '')


def _database_identity(config):
    keys = ('ENGINE', 'HOST', 'PORT', 'NAME')
    identity = {key: str(config.get(key) or '') for key in keys}
    if identity['ENGINE'] == 'django.db.backends.postgresql':
        options = config.get('OPTIONS') or {}
        # Match Django/libpq precedence without opening another connection.
        port = config.get('PORT') or options.get('port')
        if not port and not (options.get('service') or os.environ.get('PGSERVICE')):
            port = os.environ.get('PGPORT') or '5432'
        # A service may supply its own port; fail closed rather than assume 5432.
        identity['PORT'] = str(port or '')
    return identity


def assert_single_database():
    """The records touched by provisioning must share one physical database."""
    a, b = connections['default'].settings_dict, connections[DB].settings_dict
    if _database_identity(a) != _database_identity(b):
        raise ContractConflict('Contract provisioning requires default and enrolment on the same database.')


def create_draft(*, learner_id, organisation_id, programme_source, programme_ref,
                 template_version_id, provider_signature_required, prefill, source):
    """Start one learner/programme contract; caller-supplied prefill remains traceable."""
    from enrolment_api.document_templates.models import TemplateVersion
    answers = validated_answers(prefill)
    if not isinstance(source, dict) or not programme_source.strip():
        raise ValueError('A programme source and prefill provenance are required.')
    with transaction.atomic(using=DB):
        with connections[DB].cursor() as cursor:
            cursor.execute('SELECT pg_advisory_xact_lock(%s)', [int(learner_id)])
        learner = EnrolmentUser.all_learners.using(DB).select_for_update().get(pk=learner_id)
        if learner.organisation_id != organisation_id:
            raise ContractConflict('Learner is not linked to this organisation.')
        if not TemplateVersion.objects.using(DB).filter(pk=template_version_id, document_key='contract-of-services').exists():
            raise ContractConflict('Published contract template version is unavailable.')
        existing = ContractScope.objects.using(DB).filter(learner_id=learner_id, programme_source=programme_source,
            programme_ref=programme_ref, status='active',
            contract__status__in=['draft','invited','correction_pending','ready_to_issue',
                                  'awaiting_employer_signature','awaiting_provider_signature']).first()
        if existing:
            return existing.contract, existing
        source = {**source, 'learningProvider': provider_snapshot(learner, include_logo=True)}
        contract = Contract.objects.using(DB).create(organisation_id=organisation_id, template_version_id=template_version_id,
            provider_signature_required=provider_signature_required, draft_answers=answers, draft_source=source)
        scope = ContractScope.objects.using(DB).create(contract=contract, learner_id=learner_id,
            programme_source=programme_source, programme_ref=programme_ref,
            learner_snapshot=source.get('learner', {}), organisation_snapshot=source.get('organisation', {}),
            representative_snapshot=source.get('representative', {}), programme_snapshot=source.get('programme', {}))
        ContractEvent.objects.using(DB).create(contract=contract, scope=scope, event_type='draft_created')
        return contract, scope


def create_prefilled_draft(*, learner_id, template_version_id, provider_signature_required):
    """Use linked source records only; preparing a draft never provisions users."""
    from .prefill import prepare_prefill
    prepared = prepare_prefill(learner_id)
    programme = prepared['answers'].get('programme', {})
    if not programme.get('programme_ref'):
        raise ContractConflict('A verified intended programme is required to scope the draft.')
    source = prepared['source']
    return create_draft(learner_id=learner_id, organisation_id=int(source['organisation']['id']),
        programme_source=source['fields']['programme.programme_ref']['source_entity'],
        programme_ref=programme['programme_ref'], template_version_id=template_version_id,
        provider_signature_required=provider_signature_required,
        prefill=prepared['answers'], source=source)


def refresh_unissued_draft(contract_id, prepared):
    """Refresh traceable master fields while retaining employer-entered answers.

    An issued contract and its signed artifact are immutable. A changed source
    invalidates an unissued invitation and its section confirmations.
    """
    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        if contract.current_issue_id or contract.status not in {
                'draft', 'invited', 'correction_pending', 'ready_to_issue'}:
            return contract
        answers = deepcopy(contract.draft_answers or {})
        source = deepcopy(contract.draft_source or {})
        old_fields = source.setdefault('fields', {})
        new_fields = prepared['source'].get('fields') or {}
        provider = prepared['source'].get('learningProvider') or {}
        provider_changed = (source.get('learningProvider') or {}) != provider
        changed_groups = set()
        for path in set(old_fields) | set(new_fields):
            group, key = path.split('.', 1)
            previous = old_fields.get(path)
            if previous and previous.get('source_entity') == 'approved_correction':
                continue
            incoming = new_fields.get(path)
            current = answers.get(group, {}).get(key)
            if not previous and current not in (None, ''):
                continue  # an employer-entered draft field is not master data
            value = incoming.get('value') if incoming else None
            if current != value:
                changed_groups.add(group)
                if incoming:
                    answers.setdefault(group, {})[key] = deepcopy(value)
                else:
                    answers.get(group, {}).pop(key, None)
            if incoming:
                old_fields[path] = deepcopy(incoming)
            else:
                old_fields.pop(path, None)
        if not changed_groups and not provider_changed:
            return contract
        if provider_changed:
            source['learningProvider'] = deepcopy(provider)
            declarations = answers.setdefault('declarations', {})
            for key in list(declarations):
                if key in {'terms_version', 'terms_accepted'} or key.startswith('terms_part_'):
                    declarations.pop(key)
        for group in changed_groups:
            section = _section_for_group(group,contract)
            if section:
                source.setdefault('section_confirmations', {}).pop(section, None)
        for key in ('learner', 'organisation', 'representative', 'programme', 'existing_manager', 'conflicts'):
            source[key] = deepcopy(prepared['source'].get(key))
        ContractInvitation.objects.using(DB).filter(
            contract=contract, revoked_at__isnull=True, used_at__isnull=True
        ).update(revoked_at=timezone.now(), otp_hash=None, otp_expires_at=None)
        if contract.status in {'invited', 'ready_to_issue'}:
            contract.status = 'draft'
        contract.draft_answers = validated_answers(answers)
        contract.draft_source = source
        contract.revision += 1
        contract.save(using=DB, update_fields=['status', 'draft_answers', 'draft_source', 'revision', 'updated_at'])
        ContractEvent.objects.using(DB).create(contract=contract, event_type='draft_refreshed',
                                                details={'source_groups': sorted(changed_groups),
                                                         'learning_provider_changed': provider_changed})
        return contract


def ensure_current_provider(contract):
    """Keep an outstanding contract on the party the employer was shown."""
    scope = ContractScope.objects.using(DB).get(contract=contract, status='active')
    learner = EnrolmentUser.all_learners.using(DB).select_for_update().get(pk=scope.learner_id)
    provider = (contract.draft_source or {}).get('learningProvider') or {}
    if provider.get('id') == learner.learning_provider_id:
        return
    if not provider:
        assigned = provider_snapshot(learner, include_logo=True)
        if is_kbc_provider(assigned):
            # Existing KBC drafts keep the same legal party and gain the
            # organisation details for any document they issue after rollout.
            contract.draft_source = {**(contract.draft_source or {}), 'learningProvider': assigned}
            contract.save(using=DB, update_fields=['draft_source'])
            return
    raise ContractConflict('The assigned Learning Provider changed. Refresh the draft before continuing.')


def close_contract(contract_id, *, target, replacement_id=None, actor_account_id):
    """Cancel an unfinished contract or supersede a completed one; retain evidence."""
    if target not in {'cancelled', 'superseded'}:
        raise ValueError('Unknown closure state.')
    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        if target == 'superseded':
            if not replacement_id or str(replacement_id) == str(contract_id):
                raise ContractConflict('A distinct replacement contract is required.')
            replacement = Contract.objects.using(DB).get(pk=replacement_id)
            if replacement.organisation_id != contract.organisation_id:
                raise ContractConflict('Replacement belongs to another organisation.')
            contract.superseded_by_id = replacement_id
        contract.status = transition(contract.status, target)
        contract.save(using=DB, update_fields=['status', 'superseded_by_id', 'updated_at'])
        ContractEvent.objects.using(DB).create(contract=contract, event_type=target,
            actor_account_id=actor_account_id, details={'replacement_id': str(replacement_id) if replacement_id else None})
        return contract


def save_draft(contract_id, patch, *, expected_revision):
    patch = validated_answers(patch)
    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        if contract.status not in {'draft', 'invited', 'correction_pending'} or contract.revision != expected_revision:
            raise ContractConflict('Contract draft has changed; reload before saving.')
        from enrolment_api.document_templates.models import TemplateVersion
        layout = _contract_layout(contract)
        custom = custom_fields(layout)
        selected_options = {item['path']: item for section in layout for item in section['fields']
                            if item['path'] in {'funding.option', 'funding.transfer_subsidy'}}
        path_sections = {item['path']: section['key'] for section in layout for item in section['fields']}
        for group, fields in patch.items():
            for key, value in fields.items():
                if group == 'custom':
                    setting = custom.get(f'custom.{key}')
                    if not setting or not setting['visible']:
                        raise ContractConflict('This custom question is not in the contract version.')
                    kind = setting['kind']
                    if (kind in DISPLAY_KINDS
                            or kind == 'bool' and value is not None and type(value) is not bool
                            or kind == 'integer' and value is not None and (type(value) is not int or value < 0)
                            or kind in {'text', 'email', 'phone', 'date', 'select', 'radio'}
                            and value is not None and not isinstance(value, str)
                            or kind in {'select', 'radio'} and value not in (None, '', *[row['value'] for row in setting['options']])):
                        raise ContractConflict('Invalid custom question answer.')
                    if value not in (None, '') and kind == 'date':
                        from datetime import date
                        try: date.fromisoformat(value)
                        except ValueError as exc: raise ContractConflict('Invalid custom date.') from exc
                    if value not in (None, '') and kind == 'email':
                        from django.core.validators import validate_email
                        from django.core.exceptions import ValidationError
                        try: validate_email(value)
                        except ValidationError as exc: raise ContractConflict('Invalid custom email.') from exc
                    if value not in (None,'') and kind=='phone':
                        from .input_rules import validate_input
                        validate_input('learner.phone',value)
                    continue
                if group == 'funding' and key in {'option', 'transfer_subsidy'}:
                    setting = selected_options.get(f'funding.{key}')
                    if not setting or not setting['visible'] or value not in (None, '', *[row['value'] for row in setting['options']]):
                        raise ContractConflict('Funding option is not available in this contract version.')
                    continue
                if group == 'declarations' and key == 'terms_accepted' and value is True:
                    raise ContractConflict('Terms acceptance requires the verified invitation workflow.')
                if group == 'declarations' and key == 'data_processing_consent':
                    raise ContractConflict('Unspecified data processing consent is unavailable.')
                if group == 'declarations' and key == 'employer' and value is True:
                    from enrolment_api.document_templates.models import TemplateVersion
                    approved_terms(TemplateVersion.objects.using(DB).get(
                        pk=contract.template_version_id, document_key='contract-of-services'))
                mode = BY_PATH[f'{group}.{key}'].mode
                if mode == 'system':
                    raise ContractConflict(f'{group}.{key} is system controlled.')
                if (group in {'representative', 'organisation', 'learner', 'programme'}
                        and _sourced_master_value(contract, group, key)
                        and value != contract.draft_answers.get(group, {}).get(key)):
                    raise ContractConflict(f'{group}.{key} requires an approved correction.')
        from .input_rules import validate_patch
        validate_patch(patch)
        changed_sections = {path_sections.get(f'{group}.{key}') for group, fields in patch.items()
                            for key, value in fields.items()
            if (group, key) != ('representative', 'authority_declared')
                            if value != contract.draft_answers.get(group, {}).get(key)}
        changed_sections &= {'employer', 'learner', 'programme', 'agreement'}
        contract.draft_answers = merge_answers(contract.draft_answers, patch)
        for section in changed_sections - {None}:
            contract.draft_source.setdefault('section_confirmations', {}).pop(section, None)
        manager = contract.draft_answers.get('line_manager', {})
        if manager.get('first_name') and manager.get('surname'):
            manager['name'] = f"{manager['first_name'].strip()} {manager['surname'].strip()}"
        contract.revision += 1
        contract.save(using=DB, update_fields=['draft_answers', 'draft_source', 'revision', 'updated_at'])
        return contract


def save_representative_progress(contract_id, progress, *, expected_revision):
    """Persist only navigation and unfinished correction text; never master data."""
    if not isinstance(progress, dict) or set(progress) != {'lastSection', 'maxReached', 'correctionDrafts'}:
        raise ValueError('Provide valid draft progress.')
    section = progress['lastSection']
    max_reached = progress['maxReached']
    drafts = progress['correctionDrafts']
    if (type(section) is not int or not 0 <= section <= 18
            or type(max_reached) is not int or not section <= max_reached <= 18
            or not isinstance(drafts, dict) or len(drafts) > 40):
        raise ValueError('Provide valid draft progress.')
    cleaned = {}
    for path, value in drafts.items():
        if (not isinstance(path, str) or path not in BY_PATH and path != 'organisation.legal_entity'
                or path.split('.', 1)[0] not in {'organisation', 'representative', 'learner', 'programme'}
                or not isinstance(value, dict) or set(value) != {'proposed', 'reason'}
                or any(not isinstance(value[key], str) or len(value[key]) > 2000 for key in ('proposed', 'reason'))):
            raise ValueError('Provide valid correction draft progress.')
        cleaned[path] = {'proposed': value['proposed'], 'reason': value['reason']}
    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        last_step = sum(row.get('visible', True) for row in _contract_layout(contract))
        if max_reached > last_step:
            raise ValueError('Progress exceeds this contract version.')
        if contract.current_issue_id or contract.status not in {'draft', 'invited', 'correction_pending', 'ready_to_issue'}:
            raise ContractConflict('Issued contracts cannot be edited.')
        if contract.revision != expected_revision:
            raise ContractConflict('Contract draft has changed; reload before saving.')
        fields = contract.draft_source.get('fields') or {}
        if any(path != 'organisation.legal_entity'
               and (path not in fields or fields[path].get('value') in (None, ''))
               for path in cleaned):
            raise ContractConflict('Correction draft has no prefilled source.')
        next_progress = {'lastSection': section, 'maxReached': max_reached,
                         'correctionDrafts': cleaned}
        if contract.draft_source.get('representative_progress') == next_progress:
            return contract
        contract.draft_source['representative_progress'] = next_progress
        contract.revision += 1
        contract.save(using=DB, update_fields=['draft_source', 'revision', 'updated_at'])
        return contract


def confirm_section(contract_id, section, *, expected_revision):
    """Confirm displayed information once per section; corrections remain independent."""
    if section not in set(SECTION_GROUPS) | {'agreement'}:
        raise ValueError('Unknown contract section.')
    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        layout = _contract_layout(contract)
        allowed = {'agreement', 'programme'} if layout[0]['key'] == 'agreement' else set(SECTION_GROUPS)
        if section not in allowed:
            raise ValueError('Unknown contract section for this version.')
        if contract.status not in {'draft', 'invited'} or contract.revision != expected_revision:
            raise ContractConflict('Contract draft changed before section confirmation.')
        contract.draft_source.setdefault('section_confirmations', {})[section] = {
            'confirmed_at': timezone.now().isoformat(), 'revision': contract.revision + 1}
        contract.revision += 1
        contract.save(using=DB, update_fields=['draft_source', 'revision', 'updated_at'])
        return contract


def record_terms_acceptance(contract_id, *, invitation_id, expected_revision):
    """Bind signatory acceptance to one complete approved legal version."""
    from enrolment_api.document_templates.models import TemplateVersion
    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        if contract.status not in {'draft', 'invited'} or contract.revision != expected_revision:
            raise ContractConflict('Contract draft changed before terms acceptance.')
        invitation = ContractInvitation.objects.using(DB).get(pk=invitation_id, contract=contract)
        rep_email = contract.draft_answers.get('representative', {}).get('email')
        from .invitation_workflow import has_direct_link_access
        if (not (invitation.email_verified_at or has_direct_link_access(invitation)) or invitation.revoked_at or invitation.used_at
                or invitation.expires_at <= timezone.now()
                or normalize_email(invitation.recipient_email) != normalize_email(rep_email)):
            raise ContractConflict('Email verification is required for terms acceptance.')
        version = TemplateVersion.objects.using(DB).get(pk=contract.template_version_id,
                                                         document_key='contract-of-services')
        approved = approved_terms(version)
        ensure_current_provider(contract)
        require_provider_terms(version, (contract.draft_source or {}).get('learningProvider'))
        layout = validate_layout(version.content.get('formLayout'))
        required_parts = [number for number in range(1, 6) if any(
            item['path'] == f'declarations.terms_part_{number}_accepted' and item['visible']
            for section in layout for item in section['fields'])]
        if any(contract.draft_answers.get('declarations', {}).get(
                f'terms_part_{number}_accepted') is not True for number in required_parts):
            raise ContractConflict('Each applicable Terms part must be accepted before continuing.')
        if version.content.get('signatureRequirements', {}).get('provider') is not contract.provider_signature_required:
            raise ContractConflict('Provider signing rule differs from the approved template.')
        contract.draft_answers.setdefault('declarations', {}).update(
            terms_accepted=True, terms_version=approved['terms_version'])
        contract.revision += 1
        contract.save(using=DB, update_fields=['draft_answers', 'revision', 'updated_at'])
        ContractEvent.objects.using(DB).create(contract=contract, event_type='terms_accepted',
            actor_email=normalize_email(rep_email), details={'terms_version': approved['terms_version'],
                'terms_hash': approved['terms_hash'], 'template_version_id': approved['template_version_id'],
                'accepted_parts': required_parts,
                'access_method': 'email_otp' if invitation.email_verified_at else 'secure_email_link'})
        return contract


def mark_ready_to_issue(contract_id, *, expected_revision, invitation_id):
    """Validate the draft; the later document workflow owns freezing an issue."""
    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        if contract.revision != expected_revision or contract.status not in {'draft', 'invited'}:
            raise ContractConflict('Contract draft changed or is not issuable.')
        from .input_rules import validate_patch
        validate_patch(contract.draft_answers)
        invitation = ContractInvitation.objects.using(DB).get(pk=invitation_id, contract=contract)
        from .invitation_workflow import has_direct_link_access
        verified = bool((invitation.email_verified_at or has_direct_link_access(invitation)) and not invitation.revoked_at and
                        not invitation.used_at and invitation.expires_at > timezone.now() and
                        normalize_email(invitation.recipient_email) == normalize_email(contract.draft_answers.get('representative', {}).get('email')))
        pending = ContractCorrection.objects.using(DB).filter(contract=contract,
            status__in=['pending', 'approved', 'stale']).exists()
        missing = []
        if pending:
            missing.append('pending_corrections')
        missing += _missing_section_confirmations(contract)
        from enrolment_api.document_templates.models import TemplateVersion
        version = TemplateVersion.objects.using(DB).get(pk=contract.template_version_id,
                                                         document_key='contract-of-services')
        missing += issuance_missing(contract.draft_answers, False, verified_email=verified,
                                    form_layout=validate_layout(version.content.get('formLayout')))
        approved = approved_terms(version)
        ensure_current_provider(contract)
        require_provider_terms(version, (contract.draft_source or {}).get('learningProvider'))
        if version.content.get('signatureRequirements', {}).get('provider') is not contract.provider_signature_required:
            missing.append('provider_signature_rule_mismatch')
        if contract.draft_answers.get('declarations', {}).get('terms_version') != approved['terms_version']:
            missing.append('accepted_terms_version_mismatch')
        if not ContractEvent.objects.using(DB).filter(contract=contract, event_type='terms_accepted',
                actor_email=normalize_email(contract.draft_answers.get('representative', {}).get('email')),
                details__terms_version=approved['terms_version'],
                details__terms_hash=approved['terms_hash']).exists():
            missing.append('verified_terms_acceptance_missing')
        required_parts = [number for number in range(1, 6) if any(
            item['path'] == f'declarations.terms_part_{number}_accepted' and item['visible']
            for section in validate_layout(version.content.get('formLayout')) for item in section['fields'])]
        if required_parts and not ContractEvent.objects.using(DB).filter(
                contract=contract, event_type='terms_accepted',
                actor_email=normalize_email(contract.draft_answers.get('representative', {}).get('email')),
                details__terms_version=approved['terms_version'],
                details__terms_hash=approved['terms_hash'],
                details__accepted_parts=required_parts).exists():
            missing.append('verified_part_acceptance_missing')
        if _manager_change_required(contract) and not _manager_change_reviewed(contract):
            missing.append('existing_line_manager_change_requires_review')
        if _source_identity_review_required(contract) and not _source_identity_reviewed(contract):
            missing.append('source_identity_conflict_requires_review')
        if _programme_source_mismatch(contract):
            missing.append('programme_source_mismatch_requires_review')
        if missing:
            raise ContractConflict('Contract is not ready: ' + ', '.join(missing))
        if ContractScope.objects.using(DB).filter(contract=contract, status='active').count() != 1:
            raise ContractConflict('The initial workflow requires exactly one learner/programme scope.')
        contract.status = transition(contract.status, 'ready_to_issue')
        contract.save(using=DB, update_fields=['status', 'updated_at'])
        return contract


def prepare_invitation(contract_id, *, recipient_email, actor_account_id):
    """Compatibility service that enforces scoped permissions and recipient binding."""
    from .invitation_workflow import create_or_retrieve
    scope = ContractScope.objects.using(DB).get(contract_id=contract_id, status='active')
    contract = Contract.objects.using(DB).get(pk=contract_id)
    if normalize_email(recipient_email) != normalize_email(contract.draft_answers.get('representative', {}).get('email')):
        raise ContractConflict('Changing the representative requires an approved correction.')
    return create_or_retrieve(contract_id, learner_id=scope.learner_id, actor_account_id=actor_account_id)


def prepare_invitation_otp(invitation_id, *, token):
    """Send the code to the stored recipient, never return the plaintext code."""
    from .invitation_workflow import request_otp
    return request_otp(invitation_id, token=token)


def verify_invitation_otp(invitation_id, *, token, otp):
    """Return a short-lived contract session after consuming link and OTP."""
    from .invitation_workflow import verify_otp
    return verify_otp(invitation_id, token=token, code=otp)


def bind_issued_document(contract_id, *, issue_id, expected_revision):
    """Attach a server-issued, exact PDF without modifying its snapshot or bytes."""
    from enrolment_api.document_templates.models import IssuedTemplate, RenderHistory
    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        if contract.status != 'ready_to_issue' or contract.revision != expected_revision:
            raise ContractConflict('Contract changed before issue.')
        scope = ContractScope.objects.using(DB).get(contract=contract, status='active')
        issue = IssuedTemplate.objects.using(DB).get(pk=issue_id, document_key='contract-of-services', learner_id=scope.learner_id)
        approved = approved_terms(issue.version)
        if issue.version.content.get('signatureRequirements', {}).get('provider') is not contract.provider_signature_required:
            raise ContractConflict('Provider signing rule differs from the approved template.')
        if not issued_binding_matches(contract, issue, approved):
            raise ContractConflict('Issued terms, answers or programme snapshot do not match this contract.')
        snapshot = issue.template_snapshot
        representative = contract.draft_answers.get('representative', {})
        if (not issue.version_id or issue.version_id != contract.template_version_id
                or snapshot.get('contractId') != str(contract.pk)
                or snapshot.get('contractRevision') != contract.revision
                or str(snapshot.get('organisationId')) != str(contract.organisation_id)
                or not isinstance(snapshot.get('representative'), dict)
                or normalize_email(snapshot['representative'].get('email')) != normalize_email(representative.get('email'))
                or snapshot['representative'].get('name') != representative.get('name')
                or str(snapshot['representative'].get('phone') or '') != str(representative.get('phone') or '')
                or snapshot.get('providerSignatureRequired') is not contract.provider_signature_required):
            raise ContractConflict('Issued snapshot does not match this contract revision.')
        if not RenderHistory.objects.using(DB).filter(issue=issue, payload__sha256=snapshot.get('pdfSha256')).exists():
            raise ContractConflict('Issued PDF artifact is missing.')
        contract.current_issue_id = issue_id
        contract.status = transition(contract.status, 'awaiting_employer_signature')
        contract.save(using=DB, update_fields=['current_issue_id', 'status', 'updated_at'])
        return contract


def request_correction(contract_id, scope_id, *, target_kind, target_id, field_key,
                       original_value, proposed_value, reason, requester_email):
    if not reason.strip() or not requester_email.strip():
        raise ValueError('A reason and requester email are required.')
    if target_kind not in {'organisation', 'learner', 'representative', 'programme'}:
        raise ValueError('Unknown correction target.')
    if target_kind == 'representative' and not str(target_id).startswith(('organisation:', 'application:', 'contact:')):
        raise ContractConflict('Representative correction must target the linked organisation contact or application.')
    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        if contract.status not in {'draft', 'invited', 'correction_pending', 'ready_to_issue'}:
            raise ContractConflict('This contract can no longer be corrected.')
        scope = ContractScope.objects.using(DB).get(pk=scope_id, contract_id=contract_id) if scope_id else None
        if target_kind == 'organisation' and field_key not in {'legal_entity'} and str(target_id) != str(contract.organisation_id):
            raise ContractConflict('Correction targets a different organisation.')
        if target_kind in {'learner', 'programme'} and (not scope or str(target_id) != str(scope.learner_id)):
            raise ContractConflict('Correction targets a different learner.')
        if target_kind == 'organisation' and field_key == 'legal_entity' and (not scope or str(target_id) != str(scope.learner_id)):
            raise ContractConflict('Legal employer change targets a different learner.')
        if target_kind == 'representative' and str(target_id).startswith('organisation:') and str(target_id) != f'organisation:{contract.organisation_id}':
            raise ContractConflict('Representative contact belongs to another organisation.')
        path = f'{target_kind}.{field_key}'
        metadata = (contract.draft_source.get('fields') or {}).get(path)
        provenance = source_provenance(metadata)
        if target_kind == 'representative' and str(target_id).startswith('contact:') and (
            not metadata or provenance.get('source_entity') != 'organisation_contact'
            or str(target_id) != f'contact:{provenance.get("source_record_id")}'
        ):
            raise ContractConflict('Representative contact was not used for this field.')
        definition = BY_PATH.get(path)
        if definition and definition.kind == 'integer' and path != 'programme.schedule_version' and isinstance(proposed_value, str):
            if not proposed_value.isdecimal():
                raise ValueError('The proposed value must be a non-negative integer.')
            proposed_value = int(proposed_value)
        if definition and path not in {'programme.schedule', 'programme.schedule_version'}:
            validated_answers({target_kind: {field_key: proposed_value}})
            from .input_rules import validate_input
            validate_input(path,proposed_value)
        if path in BY_PATH and (not metadata or metadata.get('value') is None or metadata.get('value') == ''):
            raise ContractConflict('There is no prefilled master value to correct; enter missing information in the draft.')
        if path in BY_PATH and json.dumps(metadata['value'], sort_keys=True, default=str) != json.dumps(original_value, sort_keys=True, default=str):
            raise ContractConflict('The displayed source value changed; refresh before requesting a correction.')
        if json.dumps(proposed_value, sort_keys=True, default=str) == json.dumps(original_value, sort_keys=True, default=str):
            raise ValueError('Proposed correction must differ from the current value.')
        subject = type('CorrectionTarget', (), {'target_kind': target_kind, 'target_id': str(target_id),
                                                 'field_key': field_key, 'scope_id': scope_id,
                                                 'contract_id': contract_id})()
        actual = _current_master_value(subject)
        if json.dumps(actual, sort_keys=True, default=str) != json.dumps(original_value, sort_keys=True, default=str):
            raise ContractConflict('Master data changed; refresh before requesting a correction.')
        correction = ContractCorrection.objects.using(DB).create(
            contract=contract, scope=scope, target_kind=target_kind, target_id=str(target_id),
            field_key=field_key, original_value=original_value, proposed_value=proposed_value,
            reason=reason.strip(), requested_by_email=normalize_email(requester_email),
            sensitive=is_sensitive(target_kind, field_key),
        )
        ContractEvent.objects.using(DB).create(contract=contract, scope=scope,
            event_type='correction_requested', actor_email=normalize_email(requester_email),
            details={'correction_id': str(correction.pk), 'field': path,
                     'source_entity': metadata.get('source_entity') if metadata else None,
                     'source_record_id': metadata.get('source_record_id') if metadata else None})
        if correction.sensitive and contract.status != 'correction_pending':
            contract.status = transition(contract.status, 'correction_pending')
        section = _section_for_group(target_kind,contract)
        if section:
            contract.draft_source.setdefault('section_confirmations', {}).pop(section, None)
        representative_progress = contract.draft_source.setdefault(
            'representative_progress', {'lastSection': 0, 'maxReached': 0, 'correctionDrafts': {}})
        representative_progress.setdefault('correctionDrafts', {}).pop(path, None)
        contract.revision += 1
        contract.save(using=DB, update_fields=['status', 'draft_source', 'revision', 'updated_at'])
        return correction


def _current_master_value(correction):
    """Read and lock the canonical field; unsupported fields need a reviewed resolver."""
    if correction.target_kind == 'representative' and correction.target_id.startswith('application:'):
        if correction.field_key not in {'name', 'email'} or not correction.scope_id:
            raise ContractConflict('Invalid eligibility representative correction.')
        from enrolment_api.eligibility_link import verified_application
        scope = ContractScope.objects.using(DB).get(pk=correction.scope_id)
        application = verified_application(scope.learner_id)
        if not application or str(application['id']) != correction.target_id.removeprefix('application:'):
            raise ContractConflict('Eligibility source does not match this learner.')
        return application['representative_name' if correction.field_key == 'name' else 'representative_email']
    if correction.target_kind == 'representative' and correction.target_id.startswith(('organisation:', 'contact:')):
        attr = {'name': 'contact_name', 'email': 'contact_email', 'phone': 'contact_phone',
                'position': 'contact_role'}.get(correction.field_key)
        if not attr:
            raise ContractConflict('Unsupported organisation contact correction.')
        target_type, raw_id = correction.target_id.split(':', 1)
        try:
            pk = int(raw_id)
        except ValueError as exc:
            raise ContractConflict('Invalid representative contact target.') from exc
        contract = Contract.objects.using(DB).only('organisation_id').get(pk=correction.contract_id)
        contacts = representative_contacts().select_for_update().filter(organisation_id=contract.organisation_id)
        if target_type == 'contact':
            contact = contacts.filter(pk=pk).first()
        else:
            # Existing drafts recorded the organisation ID before contacts moved.
            contact = contacts.filter(is_primary=True).first() if pk == contract.organisation_id else None
        if contact is None:
            raise ContractConflict('Representative contact no longer exists.')
        return (getattr(contact, attr) or '').strip()
    if correction.target_kind == 'organisation' and correction.field_key == 'company_registration_number':
        # No reviewed canonical CRN column exists on Organisations yet. The
        # approved value is contract-only; never pretend to update master data.
        contract = Contract.objects.using(DB).select_for_update().get(pk=correction.contract_id)
        return contract.draft_answers.get('organisation', {}).get('company_registration_number')
    columns = {
        'organisation': {'name': 'Name'},
        'learner': {'name': 'Username', 'email': 'Email'},
    }
    tables = {'organisation': 'Organisations', 'learner': 'Created_users'}
    column = columns.get(correction.target_kind, {}).get(correction.field_key)
    special = (correction.target_kind, correction.field_key)
    if column is None and special not in {('organisation', 'legal_entity'), ('programme', 'programme_ref')}:
        # Re-read the same provenance through the prefill engine. This covers
        # addresses, contact details and published programme values without
        # inventing master columns or writing to them.
        contract = Contract.objects.using(DB).get(pk=correction.contract_id)
        source = (contract.draft_source.get('fields') or {}).get(f'{correction.target_kind}.{correction.field_key}')
        source = source_provenance(source)
        if not source or not correction.scope_id:
            raise ContractConflict('This correction needs a linked source record.')
        from .prefill import prepare_prefill
        scope = ContractScope.objects.using(DB).get(pk=correction.scope_id, contract=contract)
        latest = (prepare_prefill(scope.learner_id)['source'].get('fields') or {}).get(f'{correction.target_kind}.{correction.field_key}')
        # A draft made before the column rename still points at the same value.
        if special == ('organisation', 'levy_status') and source.get('source_field') == 'levy_payer':
            source = {**source, 'source_field': 'levy_status'}
        if not latest or any(str(latest.get(key)) != str(source.get(key)) for key in
                             ('source_entity', 'source_field', 'source_record_id')):
            raise ContractConflict('The correction source changed; refresh the draft for review.')
        return latest['value']
    try:
        pk = int(correction.target_id)
    except ValueError as exc:
        raise ContractConflict('Invalid correction target.') from exc
    if special == ('organisation', 'legal_entity'):
        query = 'SELECT "Organisation_id" FROM enrolment."Created_users" WHERE id=%s FOR UPDATE'
    elif special == ('programme', 'programme_ref'):
        query = 'SELECT selected_programme FROM programme_suitability_assessments WHERE learner_id=%s FOR UPDATE'
    else:
        query = f'SELECT "{column}" FROM enrolment."{tables[correction.target_kind]}" WHERE id=%s FOR UPDATE'
    with connections[DB].cursor() as cursor:
        cursor.execute(query, [pk])
        row = cursor.fetchone()
    if row is None:
        raise ContractConflict('Correction target no longer exists.')
    return row[0]


def edit_correction_proposal(correction_id, *, approver_account_id, proposed_value, reason):
    """Retain the request and audit every staff edit before a decision."""
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError('A written edit reason is required.')
    with transaction.atomic(using=DB):
        correction = ContractCorrection.objects.using(DB).select_for_update().get(pk=correction_id)
        if correction.status != 'pending':
            raise ContractConflict('Only a pending correction can be edited.')
        if not LoginAccount.objects.using(DB).filter(pk=approver_account_id, role='admin', is_active=True).exists():
            raise ContractConflict('An active admin must edit this request.')
        contract = Contract.objects.using(DB).select_for_update().get(pk=correction.contract_id)
        if contract.current_issue_id or contract.status not in {'draft', 'invited', 'correction_pending', 'ready_to_issue'}:
            raise ContractConflict('Issued contracts need a separate amendment.')
        path = f'{correction.target_kind}.{correction.field_key}'
        if path in BY_PATH and BY_PATH[path].kind == 'integer' and isinstance(proposed_value, str):
            if not proposed_value.isdecimal():
                raise ValueError('The proposed value must be a non-negative integer.')
            proposed_value = int(proposed_value)
        if path in BY_PATH:
            validated_answers({correction.target_kind: {correction.field_key: proposed_value}})
        if json.dumps(_current_master_value(correction), sort_keys=True, default=str) != json.dumps(correction.original_value, sort_keys=True, default=str):
            raise ContractConflict('Master data changed; review the latest source before editing.')
        if json.dumps(proposed_value, sort_keys=True, default=str) == json.dumps(correction.original_value, sort_keys=True, default=str):
            raise ValueError('Proposed correction must differ from the current value.')
        old_proposal = correction.proposed_value
        correction.proposed_value = proposed_value
        correction.save(using=DB, update_fields=['proposed_value'])
        ContractEvent.objects.using(DB).create(contract=contract, scope_id=correction.scope_id,
            event_type='correction_proposal_edited', actor_account_id=approver_account_id,
            details={'correction_id': str(correction.pk), 'field': path,
                     'previous_proposal': old_proposal, 'new_proposal': proposed_value,
                     'reason': reason.strip()})
        return correction


def decide_correction(correction_id, *, approver_account_id, approve, reason):
    """Compare to the locked master row; applying the approved change is separate."""
    if not reason.strip():
        raise ValueError('Decision reason is required.')
    with transaction.atomic(using=DB):
        correction = ContractCorrection.objects.using(DB).select_for_update().get(pk=correction_id)
        if correction.status != 'pending':
            raise ContractConflict('Correction was already decided.')
        if not LoginAccount.objects.using(DB).filter(pk=approver_account_id, role='admin', is_active=True).exists():
            raise ContractConflict('An active admin must decide this correction.')
        # Canonical JSON comparison also handles dict/list values without relying on object identity.
        old = json.dumps(correction.original_value, sort_keys=True, default=str)
        current = json.dumps(_current_master_value(correction), sort_keys=True, default=str)
        correction.status = 'stale' if old != current else 'approved' if approve else 'rejected'
        correction.decided_by_account_id = approver_account_id
        correction.decided_at = timezone.now()
        correction.decision_reason = reason.strip()
        correction.save(using=DB, update_fields=['status', 'decided_by_account_id', 'decided_at', 'decision_reason'])
        ContractEvent.objects.using(DB).create(contract_id=correction.contract_id,
            scope_id=correction.scope_id, event_type='correction_decided',
            actor_account_id=approver_account_id,
            details={'correction_id': str(correction.pk), 'status': correction.status,
                     'field': f'{correction.target_kind}.{correction.field_key}'})
        return correction


def confirm_correction_applied(correction_id, *, approver_account_id):
    """Only mark applied after the canonical master field visibly equals the proposal.

    The normal staff edit workflow performs the actual change and its audit record.
    A legal-employer change is a learner reassignment, not this field operation.
    """
    with transaction.atomic(using=DB):
        correction = ContractCorrection.objects.using(DB).select_for_update().get(pk=correction_id)
        if correction.status != 'approved':
            raise ContractConflict('Correction is not eligible for field reconciliation.')
        if (correction.target_kind, correction.field_key) in {
                ('organisation', 'legal_entity'), ('programme', 'programme_ref'),
                ('programme', 'schedule'), ('programme', 'schedule_version')}:
            raise ContractConflict('Changing the legal employer or scoped programme requires a replacement draft.')
        if not LoginAccount.objects.using(DB).filter(pk=approver_account_id, role='admin', is_active=True).exists():
            raise ContractConflict('An active admin must confirm application.')
        contract_only = (correction.target_kind == 'organisation' and correction.field_key == 'company_registration_number') or (
            correction.target_kind == 'representative' and correction.target_id.startswith('application:'))
        if contract_only:
            contract = Contract.objects.using(DB).select_for_update().get(pk=correction.contract_id)
            if contract.status not in {'draft', 'invited', 'correction_pending'}:
                raise ContractConflict('A signed or issued contract cannot be corrected.')
            current_value = _current_master_value(correction)
            if json.dumps(current_value, sort_keys=True, default=str) != json.dumps(correction.original_value, sort_keys=True, default=str):
                raise ContractConflict('Correction source changed after approval.')
            current_value = correction.proposed_value
        else:
            current_value = _current_master_value(correction)
        current = json.dumps(current_value, sort_keys=True, default=str)
        proposed = json.dumps(correction.proposed_value, sort_keys=True, default=str)
        if current != proposed:
            raise ContractConflict('Master data does not match the approved proposal.')
        path = f'{correction.target_kind}.{correction.field_key}'
        if path in BY_PATH:
            contract = Contract.objects.using(DB).select_for_update().get(pk=correction.contract_id)
            if contract.status not in {'draft', 'invited', 'correction_pending'}:
                raise ContractConflict('A signed or issued contract cannot be corrected.')
            contract.draft_answers.setdefault(correction.target_kind, {})[correction.field_key] = correction.proposed_value
            section = _section_for_group(correction.target_kind,contract)
            if section:
                contract.draft_source.setdefault('section_confirmations', {}).pop(section, None)
            prior = contract.draft_source.setdefault('fields', {}).get(path, {})
            contract.draft_source['fields'][path] = {**prior, 'field_key': path,
                'initial_value': prior.get('initial_value', correction.original_value),
                'original_source': prior.get('original_source', {
                    'source_entity': prior.get('source_entity'), 'source_field': prior.get('source_field'),
                    'source_record_id': prior.get('source_record_id')}),
                'value': correction.proposed_value, 'source_entity': 'approved_correction',
                'source_field': correction.field_key, 'source_record_id': str(correction.pk),
                'correction_status': 'applied'}
            if correction.target_kind == 'representative' and correction.field_key in {'name', 'email'}:
                ContractInvitation.objects.using(DB).filter(contract=contract, revoked_at__isnull=True).update(
                    revoked_at=timezone.now(), email_verified_at=None, otp_hash=None, otp_expires_at=None)
                ContractEvent.objects.using(DB).create(contract=contract,
                    event_type='representative_identity_changed', actor_account_id=approver_account_id,
                    details={'correction_id': str(correction.pk), 'field': path,
                             'invitations_revoked': True})
            contract.revision += 1
            contract.save(using=DB, update_fields=['draft_answers', 'draft_source', 'revision', 'updated_at'])
        correction.status = 'applied'
        correction.applied_at = timezone.now()
        correction.save(using=DB, update_fields=['status', 'applied_at'])
        ContractEvent.objects.using(DB).create(contract_id=correction.contract_id,
            scope_id=correction.scope_id, event_type='correction_applied',
            actor_account_id=approver_account_id,
            details={'correction_id': str(correction.pk),
                     'field': f'{correction.target_kind}.{correction.field_key}'})
        return correction


def close_stale_correction(correction_id, *, approver_account_id, reason):
    """Resolve a stale request without writing master data or changing history."""
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError('A written review note is required.')
    with transaction.atomic(using=DB):
        correction = ContractCorrection.objects.using(DB).select_for_update().get(pk=correction_id)
        if correction.status != 'stale':
            raise ContractConflict('Only stale corrections can be closed this way.')
        if not LoginAccount.objects.using(DB).filter(pk=approver_account_id, role='admin', is_active=True).exists():
            raise ContractConflict('An active admin must close a stale correction.')
        correction.status = 'rejected'
        correction.decision_reason = f'{correction.decision_reason or ""}\nStale request closed: {reason.strip()}'.strip()
        correction.decided_by_account_id = approver_account_id
        correction.decided_at = timezone.now()
        correction.save(using=DB, update_fields=['status', 'decision_reason', 'decided_by_account_id', 'decided_at'])
        ContractEvent.objects.using(DB).create(contract_id=correction.contract_id,
            scope_id=correction.scope_id, event_type='stale_correction_closed',
            actor_account_id=approver_account_id,
            details={'correction_id': str(correction.pk), 'note': reason.strip()})
        return correction


def replace_after_legal_employer_change(correction_id, *, approver_account_id, reason):
    """After a staff-controlled learner reassignment, create a fresh scoped draft.

    The old contract, its invitations and its audit stay intact. This service
    never edits the learner's Organisation_id or any other learner's records.
    """
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError('A written replacement reason is required.')
    with transaction.atomic(using=DB):
        correction = ContractCorrection.objects.using(DB).select_for_update().get(pk=correction_id)
        if (correction.status != 'approved' or correction.target_kind != 'organisation'
                or correction.field_key != 'legal_entity' or not correction.scope_id):
            raise ContractConflict('An approved legal employer request is required.')
        if not LoginAccount.objects.using(DB).filter(pk=approver_account_id, role='admin', is_active=True).exists():
            raise ContractConflict('An active admin must replace the contract.')
        old = Contract.objects.using(DB).select_for_update().get(pk=correction.contract_id)
        if old.status not in {'draft', 'invited', 'correction_pending'} or old.current_issue_id:
            raise ContractConflict('An issued or closed contract cannot be replaced this way.')
        scope = ContractScope.objects.using(DB).get(pk=correction.scope_id, contract=old, status='active')
        learner = EnrolmentUser.all_learners.using(DB).select_for_update().get(pk=scope.learner_id)
        if str(correction.original_value) != str(old.organisation_id):
            raise ContractConflict('Original legal employer does not match the draft.')
        if not learner.organisation_id or learner.organisation_id == old.organisation_id:
            raise ContractConflict('The learner must first be reassigned through the controlled staff workflow.')
        new_organisation = Organisation.objects.using(DB).get(pk=learner.organisation_id)
        proposal = str(correction.proposed_value or '').strip()
        if proposal.casefold() != str(new_organisation.name or '').strip().casefold() and proposal != str(new_organisation.pk):
            raise ContractConflict('The learner’s new organisation does not match the approved request.')
        old.status = transition(old.status, 'cancelled')
        old.save(using=DB, update_fields=['status', 'updated_at'])
        scope.status = 'superseded'
        scope.save(using=DB, update_fields=['status'])
        ContractInvitation.objects.using(DB).filter(contract=old, revoked_at__isnull=True).update(
            revoked_at=timezone.now(), email_verified_at=None, otp_hash=None, otp_expires_at=None)
        replacement, replacement_scope = create_prefilled_draft(
            learner_id=learner.pk, template_version_id=old.template_version_id,
            provider_signature_required=old.provider_signature_required)
        correction.status = 'applied'
        correction.applied_at = timezone.now()
        correction.save(using=DB, update_fields=['status', 'applied_at'])
        ContractEvent.objects.using(DB).create(contract=old, scope=scope,
            event_type='legal_employer_contract_replaced', actor_account_id=approver_account_id,
            details={'correction_id': str(correction.pk), 'replacement_contract_id': str(replacement.pk),
                     'replacement_scope_id': str(replacement_scope.pk), 'note': reason.strip()})
        return replacement


def resume_after_corrections(contract_id):
    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        if contract.status != 'correction_pending':
            raise ContractConflict('Contract is not awaiting corrections.')
        if ContractCorrection.objects.using(DB).filter(contract=contract, sensitive=True,
                status__in=['pending', 'approved', 'stale']).exists():
            raise ContractConflict('Sensitive corrections remain unresolved.')
        contract.status = transition('correction_pending', 'invited')
        contract.save(using=DB, update_fields=['status', 'updated_at'])
        return contract


def _contract_contact(details, organisation_id, contact_type):
    try:
        return match_or_create_contact(
            organisation_id, name=details['name'], email=details['email'],
            phone=details.get('phone', ''), contact_type=contact_type,
        )
    except ContactValidationError as exc:
        raise ContractConflict(str(exc)) from exc


def _membership(person, organisation_id):
    """Record the contract verification for the contact's own organisation."""
    memberships = EmployerMembership.objects.using(DB).select_for_update()
    existing = memberships.filter(
        contact_id=person.pk, organisation_id=organisation_id, ended_at__isnull=True,
    ).first()
    if existing:
        if existing.verification_status != 'verified':
            raise ContractConflict('Organisation membership requires approval.')
        return existing
    return memberships.create(contact_id=person.pk, organisation_id=organisation_id,
                              verification_status='verified', approved_at=timezone.now())


def _account(person):
    from login.identity import AccountError
    try:
        account, created = ensure_account('employer', person.pk, subject=person)
    except AccountError as exc:
        raise ContractConflict(str(exc)) from exc
    if account.subject_type != 'employer' or account.subject_id != person.pk or account.role != 'employer':
        raise ContractConflict('Email belongs to another account identity; staff review required.')
    if not account.is_active:
        raise ContractConflict('Existing inactive account requires staff review.')
    return account, created


def _manager_change_required(contract):
    existing = (contract.draft_source or {}).get('existing_manager') or {}
    if not existing.get('id'):
        return False
    manager = contract.draft_answers.get('line_manager', {})
    rep = contract.draft_answers.get('representative', {})
    proposed = rep.get('email') if manager.get('same_as_representative') else manager.get('email')
    metadata = (contract.draft_source.get('fields') or {}).get('line_manager.email', {})
    original = metadata.get('initial_value', metadata.get('value'))
    return bool(proposed and original and normalize_email(proposed) != normalize_email(original))


def _source_identity_review_required(contract):
    return any(row.get('action') in {'review_company_identity', 'review_contact_identity'}
               for row in (contract.draft_source or {}).get('conflicts', []))


def _programme_source_mismatch(contract):
    return any(row.get('action') == 'staff_review_programme_source_mismatch'
               for row in (contract.draft_source or {}).get('conflicts', []))


def _source_identity_reviewed(contract):
    return ContractEvent.objects.using(DB).filter(contract=contract, event_type='source_identity_reviewed',
        details__revision=contract.revision).exists()


def review_source_identity(contract_id, *, approver_account_id, expected_revision, reason):
    """Record an admin's review of conflicting linked company/contact identities."""
    if not reason.strip():
        raise ValueError('A review reason is required.')
    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        if contract.status not in {'draft', 'invited'} or contract.revision != expected_revision or not _source_identity_review_required(contract):
            raise ContractConflict('No current identity conflict is available for review.')
        if not LoginAccount.objects.using(DB).filter(pk=approver_account_id, role='admin', is_active=True).exists():
            raise ContractConflict('An active admin must review the source identity conflict.')
        return ContractEvent.objects.using(DB).create(contract=contract, event_type='source_identity_reviewed',
            actor_account_id=approver_account_id, details={'revision': contract.revision,
                'reason': reason.strip(), 'conflicts': contract.draft_source.get('conflicts', [])})


def _manager_change_reviewed(contract):
    manager = contract.draft_answers.get('line_manager', {})
    rep = contract.draft_answers.get('representative', {})
    proposed = rep.get('email') if manager.get('same_as_representative') else manager.get('email')
    return ContractEvent.objects.using(DB).filter(contract=contract, event_type='manager_change_approved',
        details__revision=contract.revision, details__proposed_email=normalize_email(proposed)).exists()


def review_manager_change(contract_id, *, approver_account_id, expected_revision, reason):
    """Explicit staff approval for changing an existing assignment; no account is created."""
    if not reason.strip():
        raise ValueError('A review reason is required.')
    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        if contract.status not in {'draft', 'invited'} or contract.revision != expected_revision or not _manager_change_required(contract):
            raise ContractConflict('No current manager change is available for review.')
        if not LoginAccount.objects.using(DB).filter(pk=approver_account_id, role='admin', is_active=True).exists():
            raise ContractConflict('An active admin must review manager replacement.')
        manager = contract.draft_answers.get('line_manager', {})
        rep = contract.draft_answers.get('representative', {})
        proposed = rep.get('email') if manager.get('same_as_representative') else manager.get('email')
        return ContractEvent.objects.using(DB).create(contract=contract, event_type='manager_change_approved',
            actor_account_id=approver_account_id, details={'revision': contract.revision,
                'proposed_email': normalize_email(proposed), 'reason': reason.strip(),
                'previous_manager': contract.draft_source.get('existing_manager')})


def submit_employer_signature(contract_id, *, issue_id, artifact_sha256, signer_email,
                              invitation_id, signature_data, consent_version, signer_name,
                              accepted_terms=False, authority_declared=False,
                              ip_address=None, user_agent=None, signature_method='drawn'):
    """Accept a previously issued exact PDF; provisioning is idempotent and atomic."""
    assert_single_database()
    if signature_method not in {'drawn', 'uploaded'}:
        raise ContractConflict('A drawn or uploaded signature is required.')
    if (not accepted_terms or not authority_declared or not isinstance(signature_data, str)
            or not signature_data.startswith('data:image/png;base64,')
            or len(signature_data) > 380000 or len(artifact_sha256) != 64):
        raise ContractConflict('Signature and issued PDF are required.')
    from .pdf import validate_signature
    validate_signature(signature_data)
    from enrolment_api.document_templates.models import IssuedTemplate, RenderHistory
    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        if str(contract.current_issue_id) != str(issue_id) or contract.status not in {'awaiting_employer_signature', 'awaiting_provider_signature'}:
            raise ContractConflict('Contract issue or state changed.')
        prior = ContractSignature.objects.using(DB).filter(issue_id=issue_id, signer_party='employer_representative').first()
        if prior:
            if (prior.pdf_sha256 == artifact_sha256 and prior.signature_data == signature_data
                    and normalize_email(prior.verified_email) == normalize_email(signer_email)):
                return prior
            raise ContractConflict('This issue has already been signed with different evidence.')
        invitation = ContractInvitation.objects.using(DB).select_for_update().get(pk=invitation_id, contract=contract)
        from .invitation_workflow import has_direct_link_access
        if (invitation.revoked_at or invitation.used_at or invitation.expires_at <= timezone.now()
                or not (invitation.email_verified_at or has_direct_link_access(invitation))
                or normalize_email(invitation.recipient_email) != normalize_email(signer_email)):
            raise ContractConflict('A current email-verified contract invitation is required.')
        scope = ContractScope.objects.using(DB).select_for_update().get(contract=contract, status='active')
        learner = EnrolmentUser.all_learners.using(DB).select_for_update().get(pk=scope.learner_id)
        if learner.organisation_id != contract.organisation_id:
            raise ContractConflict('Learner organisation changed.')
        if ContractCorrection.objects.using(DB).filter(contract=contract,
                status__in=['pending', 'approved', 'stale']).exists():
            raise ContractConflict('A correction is unresolved.')
        answers = contract.draft_answers
        if issuance_missing(answers, False, verified_email=True, form_layout=_contract_layout(contract)):
            raise ContractConflict('Contract answers are incomplete.')
        if _manager_change_required(contract) and not _manager_change_reviewed(contract):
            raise ContractConflict('Existing Line Manager change requires staff review.')
        if _source_identity_review_required(contract) and not _source_identity_reviewed(contract):
            raise ContractConflict('Source identity conflict requires staff review.')
        rep = answers['representative']
        manager = answers['line_manager']
        if (normalize_email(signer_email) != normalize_email(rep['email'])
                or normalize_email(signer_email) == normalize_email(learner.email)
                or not rep['authority_declared']):
            raise ContractConflict('Signer does not match the verified representative.')
        if signer_name.strip().casefold() != str(rep['name']).strip().casefold():
            raise ContractConflict('Signatory name differs from the reviewed contract.')
        issue = IssuedTemplate.objects.using(DB).get(pk=issue_id, learner_id=learner.pk, document_key='contract-of-services')
        approved = approved_terms(issue.version)
        if issue.version.content.get('signatureRequirements', {}).get('provider') is not contract.provider_signature_required:
            raise ContractConflict('Provider signing rule differs from the approved template.')
        if not issued_binding_matches(contract, issue, approved):
            raise ContractConflict('Issued terms or contract snapshot changed before signing.')
        if consent_version != approved['terms_version']:
            raise ContractConflict('Signatory consent version differs from the issued terms.')
        issued_rep = issue.template_snapshot.get('representative') or {}
        if (issue.template_snapshot.get('pdfSha256') != artifact_sha256
                or str(issue.template_snapshot.get('organisationId')) != str(contract.organisation_id)
                or normalize_email(issued_rep.get('email')) != normalize_email(signer_email)):
            raise ContractConflict('Issued document binding changed.')
        artifact = RenderHistory.objects.using(DB).filter(issue=issue, payload__sha256=artifact_sha256).first()
        if not artifact or hashlib.sha256(base64.b64decode(artifact.payload['pdf'])).hexdigest() != artifact_sha256:
            raise ContractConflict('Issued PDF checksum mismatch.')
        # Employer acceptance binds the exact immutable issue and checksum above.
        # Opening/reviewing the viewer is optional; never invent review evidence.
        representative = _contract_contact(rep, contract.organisation_id, REPRESENTATIVE)
        person = _contract_contact(
            rep if manager.get('same_as_representative') else manager, contract.organisation_id, MANAGER,
        )
        membership = _membership(person, contract.organisation_id)
        assignment = ManagerAssignment.objects.using(DB).select_for_update().filter(learner_id=learner.pk, ended_at__isnull=True).first()
        if assignment and assignment.membership_id != membership.pk:
            if not _manager_change_reviewed(contract):
                raise ContractConflict('Existing active Line Manager assignment requires staff review.')
            assignment.ended_at = timezone.now()
            assignment.ended_by_account_id = ContractEvent.objects.using(DB).filter(contract=contract,
                event_type='manager_change_approved').order_by('-occurred_at').values_list('actor_account_id', flat=True).first()
            assignment.save(using=DB, update_fields=['ended_at', 'ended_by_account_id'])
            assignment = None
        if learner.line_manager_contact_id and learner.line_manager_contact_id != person.pk:
            if not _manager_change_reviewed(contract):
                raise ContractConflict('Existing Line Manager assignment requires staff review.')
        if not assignment:
            ManagerAssignment.objects.using(DB).create(learner_id=learner.pk, organisation_id=contract.organisation_id,
                                                       membership=membership, contract_scope=scope)
        learner.line_manager_contact_id = person.pk
        learner.representative_contact_id = representative.pk
        learner.line_manager = person.full_name
        learner.save(using=DB, update_fields=['line_manager_contact_id', 'representative_contact_id', 'line_manager'])
        account, _account_created = _account(person)
        contract.status = transition(contract.status, 'awaiting_provider_signature') if contract.status == 'awaiting_employer_signature' else contract.status
        contract.submitted_at = timezone.now()
        contract.save(using=DB, update_fields=['status', 'submitted_at', 'updated_at'])
        signed = ContractSignature.objects.using(DB).create(contract=contract, issue_id=issue_id,
            signer_party='employer_representative',
            contact_id=representative.pk,
            account_id=account.pk if person.pk == representative.pk else None,
            signer_name=signer_name, verified_email=normalize_email(signer_email), signature_method=signature_method,
            signature_data=signature_data, authority_declared=True, consent_version=consent_version,
            pdf_sha256=artifact_sha256, signed_at=timezone.now(),
            ip_address=ip_address, user_agent=(user_agent or '')[:500])
        invitation.used_at = timezone.now()
        invitation.save(using=DB, update_fields=['used_at'])
        ContractEvent.objects.using(DB).create(contract=contract, scope=scope, event_type='employer_signed',
            actor_email=normalize_email(signer_email), details={'issue_id': str(issue_id), 'pdf_sha256': artifact_sha256,
                'access_method': 'email_otp' if invitation.email_verified_at else 'secure_email_link'})
        if not account.has_password:
            ContractEvent.objects.using(DB).create(contract=contract, scope=scope,
                event_type='manager_activation_queued', details={'account_id': account.pk,
                    'employer_id': person.pk})
            from .phase8 import retry_manager_activation
            transaction.on_commit(lambda: retry_manager_activation(contract.pk), using=DB)
        from .phase8 import persist_employer_signed_pdf
        persist_employer_signed_pdf(contract.pk)
        Organisation.objects.using(DB).filter(
            pk=contract.organisation_id, status='Opportunity', merged_into_organisation_id__isnull=True,
        ).update(status='Confirmed', updated_at=timezone.now())
        return signed


def record_provider_signature(contract_id, *, account_id, issue_id, signer_name,
                              signature_data, consent_version, authority_declared=False):
    """Provider counter-signs the already frozen issue; no PDF is rewritten."""
    from enrolment_api.document_templates.models import RenderHistory
    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        if contract.status != 'awaiting_provider_signature' or str(contract.current_issue_id) != str(issue_id):
            raise ContractConflict('Contract is not awaiting this provider signature.')
        account = LoginAccount.objects.using(DB).get(pk=account_id, is_active=True)
        if account.subject_type != 'staff' or account.role not in {'admin', 'staff'}:
            raise ContractConflict('Provider signing needs a staff account.')
        from learner_api.constants import ACCESS_ENROLMENT, ACCESS_SUPER_ADMIN
        from enrolment_api.auth import _accesses_of
        if not (_accesses_of(account) & {ACCESS_ENROLMENT, ACCESS_SUPER_ADMIN}):
            raise ContractConflict('Provider signing needs enrolment access.')
        if (authority_declared is not True or not isinstance(signature_data, str) or not signature_data.startswith('data:image/png;base64,')
                or len(signature_data) > 380000 or signer_name.strip().casefold() != account.display_name.strip().casefold()):
            raise ContractConflict('Provider signature is required.')
        from .pdf import validate_signature
        validate_signature(signature_data)
        from enrolment_api.document_templates.models import IssuedTemplate
        issue = IssuedTemplate.objects.using(DB).get(pk=issue_id, document_key='contract-of-services')
        approved = approved_terms(issue.version)
        if consent_version != approved['terms_version'] or not issued_binding_matches(contract, issue, approved):
            raise ContractConflict('Provider consent does not match the issued contract.')
        from .current_terms import contract_terms_conflict
        if conflict := contract_terms_conflict(contract):
            raise ContractConflict(conflict)
        artifact = RenderHistory.objects.using(DB).filter(issue=issue, payload__sha256=issue.template_snapshot.get('pdfSha256')).first()
        if not artifact:
            raise ContractConflict('Issued PDF is unavailable.')
        from .phase8 import review_exists
        if not review_exists(contract, party='provider', issue_id=issue_id,
                             sha256=artifact.payload['sha256'], actor_account_id=account.pk):
            raise ContractConflict('Provider must review the exact issued PDF before signing.')
        if not ContractSignature.objects.using(DB).filter(issue_id=issue_id,
            signer_party='employer_representative').exists():
            raise ContractConflict('The employer must sign first.')
        prior = ContractSignature.objects.using(DB).filter(issue_id=issue_id, signer_party='provider').first()
        if prior:
            if prior.account_id == account.pk and prior.signature_data == signature_data:
                return prior
            raise ContractConflict('A provider signature already exists for this issue.')
        signature, _ = ContractSignature.objects.using(DB).get_or_create(issue_id=issue_id, signer_party='provider',
            defaults={'contract': contract, 'account_id': account.pk, 'signer_name': signer_name,
              'verified_email': account.email, 'signature_method': 'drawn', 'signature_data': signature_data,
              'authority_declared': True, 'consent_version': consent_version, 'pdf_sha256': artifact.payload['sha256'],
              'signed_at': timezone.now()})
        ContractEvent.objects.using(DB).create(contract=contract, event_type='provider_signed',
            actor_account_id=account.pk, details={'issue_id': str(issue_id),
                'pdf_sha256': artifact.payload['sha256']})
        return signature


def complete_contract(contract_id):
    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        if contract.status == 'completed':
            return contract
        if contract.status != 'awaiting_provider_signature':
            raise ContractConflict('Contract is not awaiting completion.')
        signatures = {s.signer_party: s for s in ContractSignature.objects.using(DB).filter(issue_id=contract.current_issue_id)}
        from enrolment_api.document_templates.models import IssuedTemplate, RenderHistory
        issue = IssuedTemplate.objects.using(DB).get(pk=contract.current_issue_id, document_key='contract-of-services')
        approved = approved_terms(issue.version)
        if not issued_binding_matches(contract, issue, approved):
            raise ContractConflict('Issued legal text or contract snapshot changed.')
        from .current_terms import contract_terms_conflict
        if conflict := contract_terms_conflict(contract):
            raise ContractConflict(conflict)
        if issue.version.content.get('signatureRequirements', {}).get('provider') is not contract.provider_signature_required:
            raise ContractConflict('Provider signing rule differs from the approved template.')
        if issue.template_snapshot.get('providerSignatureRequired') is not contract.provider_signature_required:
            raise ContractConflict('Provider signing rule differs from issued document.')
        issued_rep = issue.template_snapshot.get('representative') or {}
        if (str(issue.template_snapshot.get('organisationId')) != str(contract.organisation_id)
                or normalize_email(issued_rep.get('email')) != normalize_email(contract.draft_answers.get('representative', {}).get('email'))
                or issued_rep.get('name') != contract.draft_answers.get('representative', {}).get('name')
                or str(issued_rep.get('phone') or '') != str(contract.draft_answers.get('representative', {}).get('phone') or '')):
            raise ContractConflict('Representative identity differs from issued document.')
        artifact_sha256 = issue.template_snapshot.get('pdfSha256')
        artifact = RenderHistory.objects.using(DB).filter(issue=issue, payload__sha256=artifact_sha256).first()
        if not artifact or hashlib.sha256(base64.b64decode(artifact.payload['pdf'])).hexdigest() != artifact_sha256:
            raise ContractConflict('Issued PDF is unavailable or corrupted.')
        final = RenderHistory.objects.using(DB).filter(issue=issue,
            payload__kind='completed_signed_pdf').first()
        if not final or final.payload.get('unsignedSha256') != artifact_sha256:
            raise ContractConflict('The final signed PDF is missing.')
        try:
            final_bytes = base64.b64decode(final.payload['pdf'], validate=True)
        except (KeyError, ValueError) as exc:
            raise ContractConflict('The final signed PDF is corrupted.') from exc
        if hashlib.sha256(final_bytes).hexdigest() != final.payload.get('sha256'):
            raise ContractConflict('The final signed PDF checksum failed.')
        scope = ContractScope.objects.using(DB).get(contract=contract, status='active')
        assigned = ManagerAssignment.objects.using(DB).filter(contract_scope=scope, ended_at__isnull=True,
            membership__verification_status='verified').exists()
        if not completion_valid(issue_id=contract.current_issue_id, artifact_hash=artifact_sha256,
                employer_signature=signatures.get('employer_representative'), provider_signature=signatures.get('provider'),
                provider_required=contract.provider_signature_required,
                representative_email=issued_rep.get('email'),
                terms_version=approved['terms_version'],
                pending_sensitive=ContractCorrection.objects.using(DB).filter(contract=contract,
                    status__in=['pending', 'approved', 'stale']).exists(),
                manager_assigned=assigned):
            raise ContractConflict('Contract completion conditions have not been met.')
        contract.status = transition(contract.status, 'completed')
        contract.completed_at = timezone.now()
        contract.save(using=DB, update_fields=['status', 'completed_at', 'updated_at'])
        return contract
