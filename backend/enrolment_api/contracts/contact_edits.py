"""Commit employer edits to the records bound to the verified agreement."""
from django.utils import timezone

from learner_api.models import EnrolmentUser, Organisation, OrganisationContact
from learner_api.organisation_contacts import assigned_contact, primary_contacts
from login.identity import normalize_email

from .domain import ContractConflict
from .models import ContractEvent, ContractScope, ContractSignature

DB = 'enrolment'
ORGANISATION_FIELDS = {
    'name': 'name', 'address_1': 'address_1', 'address_2': 'address_2',
    'city': 'city_town', 'county': 'county', 'postcode': 'post_code',
    'size': 'approx_no_of_employees', 'levy_status': 'levy_status',
}
REPRESENTATIVE_FIELDS = {'name': 'contact_name', 'phone': 'contact_phone',
                         'position': 'contact_role', 'email': 'contact_email'}
SHARED_FIELDS = {'organisation': ORGANISATION_FIELDS, 'representative': REPRESENTATIVE_FIELDS}
PENDING_EMAIL = 'representative_handover'
STAGED = 'employer_contact_edits'


def unlock_unsigned(contract):
    if not contract.current_issue_id:
        return
    if contract.status != 'awaiting_employer_signature' or ContractSignature.objects.using(DB).filter(
            issue_id=contract.current_issue_id).exists():
        raise ContractConflict('Signed contracts cannot be edited.')
    ContractEvent.objects.using(DB).create(contract=contract, event_type='unsigned_issue_replaced',
        details={'issue_id': str(contract.current_issue_id)})
    contract.current_issue_id = None
    contract.status = 'invited'


def _normalized(attribute, value):
    if attribute == 'contact_email':
        return normalize_email(value) or ''
    return value.strip() if isinstance(value, str) else value if value is not None else ''


def _records(contract, invitation, *, representative):
    scope = ContractScope.objects.using(DB).get(pk=invitation.scope_id, contract=contract, status='active')
    learner = EnrolmentUser.all_learners.using(DB).select_for_update().get(pk=scope.learner_id)
    if learner.organisation_id != contract.organisation_id:
        raise ContractConflict('The learner’s employer has changed. Contact the enrolment team.')
    organisation = Organisation.objects.using(DB).select_for_update().get(pk=contract.organisation_id)
    if not representative:
        return learner, organisation, None
    contact = assigned_contact(learner, 'representative_contact_id') or primary_contacts([organisation.pk]).get(organisation.pk)
    source = (contract.draft_source.get('fields') or {}).get('representative.email') or {}
    source = source.get('original_source') or source
    if not contact or source.get('source_entity') != 'organisation_contact' or str(contact.pk) != str(source.get('source_record_id')):
        raise ContractConflict('The linked representative has changed. Contact the enrolment team.')
    contact = OrganisationContact.objects.using(DB).select_for_update().get(pk=contact.pk, organisation_id=organisation.pk)
    return learner, organisation, contact


def _apply(contract, record, group, changes, *, actor_email):
    if not changes:
        return
    metadata = contract.draft_source.setdefault('fields', {})
    audit = {}
    for key, value in changes.items():
        attribute = SHARED_FIELDS[group][key]
        path = f'{group}.{key}'
        saved = metadata.get(path) or {}
        before = getattr(record, attribute)
        if _normalized(attribute, before) not in (_normalized(attribute, saved.get('value')), _normalized(attribute, value)):
            raise ContractConflict(f'{path} was updated by another user. Ask the enrolment team to refresh the contract.')
        after = value.strip() if isinstance(value, str) else value
        if after is None and group == 'representative' and key == 'name':
            after = ''
        if before != after:
            setattr(record, attribute, after)
            audit[attribute] = {'before': before, 'after': after}
        contract.draft_answers.setdefault(group, {})[key] = after
        metadata[path] = {'field_key': path, 'value': after, 'source_field': attribute,
                          'source_record_id': str(record.pk), 'prefilled_at': timezone.now().isoformat(),
                          'source_entity': 'organisation' if group == 'organisation' else 'organisation_contact'}
    if audit:
        record.save(using=DB, update_fields=[*audit, 'updated_at'])
        ContractEvent.objects.using(DB).create(contract=contract,
            event_type='employer_contact_details_updated', actor_email=actor_email,
            details={'record': group, 'record_id': str(record.pk), 'changes': audit})


def commit(contract, invitation):
    from . import invitation_workflow as invitations

    staged = contract.draft_source.get(STAGED) or {}
    if not staged:
        return contract
    groups = {group: {} for group in SHARED_FIELDS}
    for path, value in staged.items():
        group, key = path.split('.', 1)
        groups[group][key] = value
    learner, organisation, contact = _records(contract, invitation, representative=bool(groups['representative']))
    _apply(contract, organisation, 'organisation', groups['organisation'], actor_email=invitation.recipient_email)
    representative = groups['representative']
    if 'email' in representative:
        email = normalize_email(representative.pop('email'))
        if not email:
            raise ValueError('Enter a representative email address.')
        if email == normalize_email(learner.email):
            raise ValueError('Use the employer representative’s work email address.')
        if normalize_email(contact.contact_email) != normalize_email(invitation.recipient_email):
            raise ContractConflict('The linked email address has changed. Contact the enrolment team.')
        invitations.stage_handover(contract, invitation, email, contact.pk)
    _apply(contract, contact, 'representative', representative, actor_email=invitation.recipient_email)
    contract.draft_source.pop(STAGED, None)
    contract.revision += 1
    contract.save(using=DB, update_fields=['draft_answers', 'draft_source', 'revision', 'updated_at'])
    return contract


def accept_handover(contract, invitation, pending):
    learner, _, contact = _records(contract, invitation, representative=True)
    if (str(contact.pk) != pending['contactId']
            or normalize_email(contact.contact_email) != pending['previousEmail']):
        raise ContractConflict('The representative has changed. Contact the enrolment team.')
    if OrganisationContact.objects.using(DB).filter(organisation_id=contract.organisation_id,
            contact_email__iexact=invitation.recipient_email).exclude(pk=contact.pk).exists():
        raise ContractConflict('This email address is already assigned to another contact.')
    if normalize_email(learner.email) == normalize_email(invitation.recipient_email):
        raise ContractConflict('Use the employer representative’s work email address.')
    unlock_unsigned(contract)
    if (contact.contact_type in {OrganisationContact.BOTH, OrganisationContact.LINE_MANAGER}
            or EnrolmentUser.all_learners.using(DB).filter(line_manager_contact_id=contact.pk).exists()):
        # Changing the signatory must not transfer an existing manager identity or account.
        representative = OrganisationContact.objects.using(DB).create(organisation_id=contract.organisation_id,
            contact_name=contact.contact_name, contact_phone=contact.contact_phone, contact_role=contact.contact_role,
            contact_email=invitation.recipient_email, contact_type=OrganisationContact.EMPLOYER_REPRESENTATIVE)
        learner.representative_contact_id = representative.pk
        learner.save(using=DB, update_fields=['representative_contact_id'])
        details = {key: getattr(representative, attribute) for key, attribute in REPRESENTATIVE_FIELDS.items()}
        _apply(contract, representative, 'representative', details, actor_email=invitation.recipient_email)
        ContractEvent.objects.using(DB).create(contract=contract, event_type='representative_contact_reassigned',
            actor_email=invitation.recipient_email,
            details={'before_contact_id': contact.pk, 'after_contact_id': representative.pk})
    else:
        _apply(contract, contact, 'representative', {'email': invitation.recipient_email},
               actor_email=invitation.recipient_email)
    contract.draft_source.pop(PENDING_EMAIL, None)
    contract.draft_source.get(STAGED, {}).pop('representative.email', None)
    for section in ('employer', 'agreement', 'declarations'):
        contract.draft_source.get('section_confirmations', {}).pop(section, None)
    declarations = contract.draft_answers.get('declarations', {})
    for key in list(declarations):
        if key in {'employer', 'accuracy', 'terms_accepted'} or key.startswith('terms_part_'):
            declarations.pop(key)
    contract.draft_answers.setdefault('representative', {}).pop('authority_declared', None)
    manager = contract.draft_answers.get('line_manager')
    if manager:
        manager.pop('confirmed', None)
        if manager.get('same_as_representative') and learner.line_manager_contact_id == contact.pk:
            manager.update(same_as_representative=False, first_name=contact.first_name,
                           surname=contact.surname, name=contact.contact_name, email=contact.contact_email,
                           phone=contact.contact_phone)
    contract.revision += 1
    contract.save(using=DB, update_fields=['draft_answers', 'draft_source', 'revision', 'status',
                                         'current_issue_id', 'updated_at'])
