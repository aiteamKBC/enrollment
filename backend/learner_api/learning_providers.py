"""Assignment and document data for the organisation delivering the learning."""
from base64 import b64encode

from .constants import ORGANISATION_TYPES_WITH_UKPRN_AND_LOGO
from .mappers import ValidationError
from .models import Organisation


def eligible_providers():
    return Organisation.objects.filter(
        organisation_type__in=ORGANISATION_TYPES_WITH_UKPRN_AND_LOGO,
        status="Confirmed",
        merged_into_organisation_id__isnull=True,
    )


def validate_provider_assignment(fields):
    if "learning_provider_id" not in fields:
        return
    provider_id = fields["learning_provider_id"]
    if provider_id is None or not eligible_providers().select_for_update().filter(pk=provider_id).exists():
        raise ValidationError("Choose a confirmed Learning Provider from Organisations.")


def provider_snapshot(learner, *, include_logo=False):
    """Copy the assigned organisation so issued documents can keep its details."""
    provider_id = getattr(learner, "learning_provider_id", None)
    if provider_id is None:
        return {}
    providers = Organisation.objects.using(learner._state.db).filter(pk=provider_id)
    provider = (providers.defer(None) if include_logo else providers).get()
    address = ", ".join(str(part).strip() for part in (
        provider.address_1, provider.address_2, provider.city_town,
        provider.county, provider.post_code, provider.country,
    ) if part and str(part).strip())
    snapshot = {
        "id": provider.pk, "name": provider.name or "", "ukprn": provider.ukprn or "",
        "address": address,
    }
    if include_logo and provider.logo:
        snapshot["logo"] = "data:image/webp;base64," + b64encode(provider.logo).decode("ascii")
    return snapshot
