"""Contact data for the active organisation directory."""

from .models import Organisation, OrganisationContact


def representative_contacts():
    return OrganisationContact.objects.using('enrolment').filter(
        contact_type=OrganisationContact.EMPLOYER_REPRESENTATIVE,
        organisation_id__isnull=False,
    )


def primary_contacts(organisation_ids):
    return {contact.organisation_id: contact for contact in representative_contacts().filter(
        organisation_id__in=organisation_ids, is_primary=True,
    )}


def save_application_contact(organisation_id, *, name, email):
    """Reuse the representative by email without replacing staff contact data."""
    if not name or not email:
        return
    # Share the organisation row lock used by the staff contact editor.
    Organisation.objects.using('enrolment').select_for_update().only('id').get(pk=organisation_id)
    contacts = representative_contacts().filter(organisation_id=organisation_id)
    contact = contacts.filter(contact_email__iexact=email).order_by('-is_primary', 'id').first()
    if contact:
        if not contact.contact_name:
            contact.contact_name = name
            contact.save(update_fields=['contact_name', 'updated_at'])
        return
    contacts.create(organisation_id=organisation_id, contact_name=name, contact_email=email,
                    is_primary=not contacts.filter(is_primary=True).exists())
