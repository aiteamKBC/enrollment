"""Organisation contacts and learner assignments."""

from django.core.exceptions import ValidationError as InvalidEmail
from django.core.validators import validate_email
from django.db.models.functions import Lower, Trim

from .mappers import ValidationError
from .models import Organisation, OrganisationContact

DB = "enrolment"
REPRESENTATIVE = OrganisationContact.EMPLOYER_REPRESENTATIVE
MANAGER = OrganisationContact.LINE_MANAGER
ASSIGNMENTS = {
    "representative_contact_id": REPRESENTATIVE,
    "line_manager_contact_id": MANAGER,
}


def representative_contacts():
    return OrganisationContact.objects.using('enrolment').filter(
        contact_type__in=(REPRESENTATIVE, OrganisationContact.BOTH),
        organisation_id__isnull=False,
    )


def primary_contacts(organisation_ids):
    return {contact.organisation_id: contact for contact in representative_contacts().filter(
        organisation_id__in=organisation_ids, is_primary=True,
    )}


def add_contact_use(contact, contact_type):
    if contact.contact_type not in (contact_type, OrganisationContact.BOTH):
        contact.contact_type = OrganisationContact.BOTH
        contact.save(using=DB, update_fields=["contact_type", "updated_at"])


def lock_organisation(organisation_id):
    organisation = Organisation.objects.using(DB).select_for_update().filter(
        pk=organisation_id, merged_into_organisation_id__isnull=True,
    ).first()
    if organisation is None:
        raise ValidationError("Select an active organisation.")
    return organisation


def match_or_create_contact(organisation_id, *, name, email, phone="", contact_type=REPRESENTATIVE,
                            primary_if_missing=False):
    """Call in the learner or contact write transaction."""
    if any(value is not None and not isinstance(value, str) for value in (name, email, phone)):
        raise ValidationError("Enter text for the contact name, email and phone.")
    name = " ".join((name or "").split())
    email = (email or "").strip().lower()
    phone = (phone or "").strip()
    if not name or not email:
        raise ValidationError("Enter a name and email for the new contact.")
    try:
        validate_email(email)
    except InvalidEmail as exc:
        raise ValidationError("Enter a valid contact email.") from exc
    lock_organisation(organisation_id)
    contacts = OrganisationContact.objects.using(DB).filter(organisation_id=organisation_id)
    contact = contacts.annotate(email_key=Lower(Trim("contact_email"))).filter(email_key=email).first()
    if contact:
        if " ".join(contact.contact_name.split()).casefold() != name.casefold():
            raise ValidationError("This email is held by another contact at this organisation. Review the contact details.")
        if phone and contact.contact_phone and phone != contact.contact_phone.strip():
            raise ValidationError("This contact has a different phone number. Review the contact details.")
        add_contact_use(contact, contact_type)
        return contact
    return contacts.create(
        organisation_id=organisation_id, contact_name=name, contact_email=email, contact_phone=phone,
        contact_type=contact_type, is_primary=primary_if_missing and not contacts.filter(is_primary=True).exists(),
    )


def save_application_contact(organisation_id, *, name, email):
    if not name or not email:
        return None
    return match_or_create_contact(organisation_id, name=name, email=email, primary_if_missing=True)


def assigned_contact(learner, field):
    organisation_id = getattr(learner, "organisation_id", None)
    contact_id = getattr(learner, field, None)
    if organisation_id and contact_id:
        return OrganisationContact.objects.using(DB).filter(
            pk=contact_id, organisation_id=organisation_id,
        ).first()


def validate_assignments(fields, existing=None):
    """Validate and promote contacts while holding the organisation lock."""
    if not ({"organisation_id", *ASSIGNMENTS} & fields.keys()):
        return
    old_org = getattr(existing, "organisation_id", None)
    organisation_id = fields.get("organisation_id", old_org)
    organisation = lock_organisation(organisation_id) if organisation_id else None
    fields["organization"] = organisation.name if organisation else ""
    fields["employer"] = fields["organization"]
    for field, contact_type in ASSIGNMENTS.items():
        if organisation_id != old_org:
            fields.setdefault(field, None)
        contact_id = fields.get(field, getattr(existing, field, None))
        contact = None
        if contact_id is not None:
            if organisation is not None:
                contact = OrganisationContact.objects.using(DB).filter(
                    pk=contact_id, organisation_id=organisation_id,
                ).first()
            if contact is None:
                raise ValidationError("The selected contact must belong to the learner's organisation.")
            add_contact_use(contact, contact_type)
        if field == "line_manager_contact_id" and field in fields:
            fields["line_manager"] = contact.contact_name if contact else ""
