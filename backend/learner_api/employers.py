"""JSON API for organisations and employers (no DRF — plain Django views).

Routes (mounted under /learner_api/ in config/urls.py):
    GET   /learner_api/organisations/         -> {count, results:[organisation rows]}
    POST  /learner_api/organisations/         -> create; returns the new row
    GET   /learner_api/organisations/<id>/    -> one organisation
    PATCH /learner_api/organisations/<id>/    -> update; returns the row
    GET   /learner_api/organisations/<id>/profile/ -> company profile (summary=1 for company details)
    GET   /learner_api/organisations/<id>/learners/ -> paginated linked learners
    DELETE /learner_api/organisations/<id>/delete/ -> permanently delete an unlinked company
    GET   /learner_api/employers/             -> {count, results:[employer rows]}
    POST  /learner_api/employers/             -> create; returns the new row
    GET   /learner_api/employers/<id>/        -> one employer
    PATCH /learner_api/employers/<id>/        -> update; returns the row
    GET   /learner_api/employers/options/     -> dropdown option lists for both forms

Each contact belongs to one organisation. The employer routes keep their
existing URLs and read/write line manager contacts.

Authentication follows views.py: write methods require an authenticated staff
or admin session. Legacy JSON writes use the ``X-Requested-With`` header and
the SameSite=Lax session cookie. Organisation deletion requires an admin
session and Django CSRF protection.
"""
from hashlib import md5

from django.conf import settings
from django.db import DatabaseError, IntegrityError, connections, transaction
from django.db.models import F
from django.db.models.functions import MD5
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_GET, require_http_methods
from django.http import HttpResponse, JsonResponse

from .aptem_status import programme_status, with_aptem_status
from .constants import (
    ORGANISATION_CATEGORY_CHOICES,
    ORGANISATION_STATUS_CHOICES,
    ORGANISATION_TYPE_CHOICES,
    ORGANISATION_TYPES_WITH_UKPRN_AND_LOGO,
    OUR_ORGANISATION,
    LEVY_STATUS_CHOICES,
)
from .mappers import (
    ValidationError,
    to_employer_row,
    to_organisation_row,
    write_employer_fields,
    write_organisation_contact_fields,
    write_organisation_fields,
)
from login.permissions import login_required, staff_only

from .models import EnrolmentUser, Organisation, OrganisationContact
from .organisation_contacts import (MANAGER, REPRESENTATIVE, lock_organisation,
                                    match_or_create_contact, primary_contacts, representative_contacts)
from .organisation_export import organisations_workbook
from .profile_email import (
    ProfileEmailInUse, assert_available_for_email_change,
)
from .views import _error, _parse_body
from login.services import sync_account

# The picker in the reference UI pages ten rows at a time.
PAGE_SIZE = 10
LAST_OUR_ORGANISATION = "At least one organisation must have the type Our Organisation. Set another organisation to this type first."
DEFAULT_PROVIDER = "Set another organisation as the default Learning Provider first."


def _assigned_as_provider(pk):
    return EnrolmentUser.all_learners.filter(learning_provider_id=pk).exists()


def _our_organisations():
    return Organisation.objects.filter(
        organisation_type=OUR_ORGANISATION,
        merged_into_organisation_id__isnull=True,
    )


def _lock_our_organisation_changes():
    # Serialize organisation role changes and default switches before locking rows.
    with connections["enrolment"].cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ["organisation-branding"])


def _is_last_our_organisation(org):
    return (
        org.organisation_type == OUR_ORGANISATION
        and org.merged_into_organisation_id is None
        and not _our_organisations().exclude(pk=org.pk).exists()
    )


def _branding_provider():
    return _our_organisations().order_by(F("our_organisation_since").asc(nulls_last=True), "pk")


def _check_training_provider_fields(fields, current_type="Employer"):
    if (fields.get("organisation_type", current_type) not in ORGANISATION_TYPES_WITH_UKPRN_AND_LOGO
            and any(fields.get(field) is not None for field in ("ukprn", "logo"))):
        raise ValidationError("Choose Training Provider or Our Organisation to set a UKPRN or logo.")


def _resolve_groups(ids):
    """{organisation id: current name} for the ids that actually exist.

    Passed into write_employer_fields, where a missing id is rejected — so this
    doubles as the existence check for the Employer Group selection.
    """
    if not ids:
        return {}
    rows = Organisation.objects.filter(pk__in=ids, merged_into_organisation_id__isnull=True).values_list("pk", "name")
    return {pk: (name or "").strip() for pk, name in rows}


def _filtered_organisations(params):
    search = (params.get("search") or "").strip()
    organisation_type = (params.get("type") or "").strip()
    postcode = (params.get("postcode") or "").strip()
    city_town = (params.get("cityTown") or "").strip()
    status = (params.get("status") or "").strip()
    categories = [value.strip() for value in params.getlist("category") if value.strip()]
    contact_name = (params.get("contactName") or "").strip()
    contact_email = (params.get("contactEmail") or "").strip()
    qs = Organisation.objects.all()
    if params.get("includeMerged") != "1":
        qs = qs.filter(merged_into_organisation_id__isnull=True)
    if search:
        qs = qs.filter(name__icontains=search)
    if organisation_type:
        qs = qs.filter(organisation_type=organisation_type)
    if postcode:
        qs = qs.filter(post_code__icontains=postcode)
    if city_town:
        qs = qs.filter(city_town__icontains=city_town)
    if status:
        qs = qs.filter(status=status)
    if categories:
        qs = qs.filter(category__has_any_keys=categories)
    if contact_name or contact_email:
        contacts = representative_contacts().filter(is_primary=True)
        if contact_name:
            contacts = contacts.filter(contact_name__icontains=contact_name)
        if contact_email:
            contacts = contacts.filter(contact_email__icontains=contact_email)
        qs = qs.filter(pk__in=contacts.values("organisation_id"))
    return qs.order_by("name", "id")


@csrf_exempt
@staff_only()  # A4: organisation directory — staff/admin only, reads too.
def organisations(request):
    """Organisation profiles — enrolment."Organisations".

    The directory and Employer Group picker share this paged endpoint. Filters
    include search, type, postcode, cityTown, status, category, contactName and contactEmail.
    """
    if request.method == "GET":
        provider_view = request.GET.get("providerView")
        if provider_view:
            if provider_view not in {"default", "eligible"}:
                return _error("Invalid provider view.", 400)
            from .learning_providers import eligible_providers

            def option(row):
                return {"id": str(row["id"]), "name": row["name"] or "",
                        "ukprn": row["ukprn"] or "", "isDefault": row["is_default"]}

            try:
                providers = eligible_providers()
                if provider_view == "default":
                    default = providers.filter(is_default=True).values(
                        "id", "name", "ukprn", "is_default").first()
                    return JsonResponse({"provider": option(default) if default else None})
                try:
                    page_no = int(request.GET.get("page", "1"))
                except (TypeError, ValueError):
                    return _error("page must be a whole number.", 400)
                if page_no < 1:
                    return _error("page must be positive.", 400)
                search = (request.GET.get("search") or "").strip()
                if search:
                    providers = providers.filter(name__icontains=search)
                providers = providers.order_by("name", "pk")
                total = providers.count()
                start = (page_no - 1) * PAGE_SIZE
                rows = providers.values("id", "name", "ukprn", "is_default")[start:start + PAGE_SIZE]
                return JsonResponse({"count": total, "page": page_no, "pageSize": PAGE_SIZE,
                                     "results": [option(row) for row in rows]})
            except DatabaseError as exc:
                return _error(f"Database error: {exc}", 502)
        try:
            qs = _filtered_organisations(request.GET)
            total = qs.count()

            # ?page= is optional: without it the whole list is returned, which is
            # what a plain "list all organisations" caller wants.
            page = request.GET.get("page")
            page_size = PAGE_SIZE
            if page:
                try:
                    page_no = max(1, int(page))
                except (TypeError, ValueError):
                    return _error("page must be a whole number.", 400)
                try:
                    page_size = max(1, min(PAGE_SIZE, int(request.GET.get("pageSize", PAGE_SIZE))))
                except ValueError:
                    return _error("pageSize must be a whole number.", 400)
                start = (page_no - 1) * page_size
                qs = qs[start:start + page_size]
            else:
                page_no = 1

            organisations_page = list(qs)
            contacts = primary_contacts([org.pk for org in organisations_page])
            rows = [to_organisation_row(org, contacts.get(org.pk)) for org in organisations_page]
        except DatabaseError as exc:
            return _error(f"Database error: {exc}", 502)
        return JsonResponse({
            "count": total,
            "page": page_no,
            "pageSize": page_size,
            "results": rows,
            "backgroundExportEnabled": settings.BACKGROUND_ORGANISATION_EXPORTS_ENABLED,
        })

    if request.method == "POST":
        try:
            payload = _parse_body(request)
            fields = write_organisation_fields(payload, require_create=True)
            if "isDefault" in payload:
                return _error("Set the default Learning Provider from Edit organisation.", 400)
            contact_fields = write_organisation_contact_fields(payload)
            _check_training_provider_fields(fields)
        except ValidationError as exc:
            return _error(str(exc), 400)
        try:
            with transaction.atomic(using="enrolment"):
                if fields.get("organisation_type") == OUR_ORGANISATION:
                    _lock_our_organisation_changes()
                    fields["our_organisation_since"] = timezone.now()
                org = Organisation.objects.create(**fields)
                contact = None
                if any(contact_fields.values()):
                    contact = representative_contacts().create(
                        organisation_id=org.pk, is_primary=True, contact_type=REPRESENTATIVE, **contact_fields,
                    )
        except DatabaseError as exc:
            return _error(f"Database error: {exc}", 502)
        return JsonResponse(to_organisation_row(org, contact), status=201)

    return _error("Method not allowed.", 405)


@require_GET
@staff_only()
def export_organisations(request):
    try:
        content = organisations_workbook(_filtered_organisations(request.GET))
    except DatabaseError:
        return _error("Could not load the organisations for export.", 503)
    response = HttpResponse(content, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = 'attachment; filename="organisations.xlsx"'
    response["Cache-Control"] = "private, no-store"
    return response


@csrf_exempt
@staff_only()  # A4: organisation detail — staff/admin only, reads too.
def organisation_detail(request, pk):
    if request.method == "GET":
        try:
            org = Organisation.objects.get(pk=pk)
            return JsonResponse(to_organisation_row(org, primary_contacts([pk]).get(pk)))
        except Organisation.DoesNotExist:
            return _error("Organisation not found.", 404)
        except ProfileEmailInUse as exc:
            return _error(str(exc), 409)
        except DatabaseError as exc:
            return _error(f"Database error: {exc}", 502)

    if request.method in ("PATCH", "PUT"):
        try:
            payload = _parse_body(request)
            fields = write_organisation_fields(payload)
            change_default = "isDefault" in payload
            if change_default:
                if getattr(getattr(request, "login_account", None), "role", None) != "admin":
                    return _error("Only an admin can change the default Learning Provider.", 403)
                if payload["isDefault"] is not True or payload.get("confirmDefaultChange") is not True:
                    return _error("Confirm the replacement default Learning Provider.", 400)
            contact_fields = write_organisation_contact_fields(payload)
        except ValidationError as exc:
            return _error(str(exc), 400)
        try:
            with transaction.atomic(using="enrolment"):
                if change_default or {"organisation_type", "status"} & fields.keys():
                    _lock_our_organisation_changes()
                org = Organisation.objects.select_for_update().get(pk=pk)
                if org.merged_into_organisation_id is not None:
                    return _error("This organisation was merged. Edit its active target.", 409)
                _check_training_provider_fields(fields, org.organisation_type)
                next_type = fields.get("organisation_type", org.organisation_type)
                next_status = fields.get("status", org.status)
                provider_type = next_type in ORGANISATION_TYPES_WITH_UKPRN_AND_LOGO
                if (change_default or org.is_default) and (not provider_type or next_status != "Confirmed"):
                    return _error(DEFAULT_PROVIDER if org.is_default else
                                  "Only a confirmed Our Organisation or Training Provider can be the default.", 409)
                if next_type != org.organisation_type:
                    if not provider_type and _assigned_as_provider(pk):
                        return _error("Reassign its learners before changing this Learning Provider to an Employer.", 409)
                    if _is_last_our_organisation(org):
                        return _error(LAST_OUR_ORGANISATION, 409)
                    if next_type == OUR_ORGANISATION:
                        fields["our_organisation_since"] = timezone.now()
                    elif org.organisation_type == OUR_ORGANISATION:
                        fields["our_organisation_since"] = None
                contacts = representative_contacts().filter(organisation_id=pk)
                contact = contacts.filter(is_primary=True).select_for_update().first()
                if contact_fields and contact:
                    has_manager_role = contact.contact_type == OrganisationContact.BOTH
                    if has_manager_role and "contact_email" in contact_fields:
                        assert_available_for_email_change(contact.contact_email, contact_fields["contact_email"])
                    for attr, value in contact_fields.items():
                        setattr(contact, attr, value)
                    contact.save(update_fields=[*contact_fields, "updated_at"])
                    if has_manager_role and {"contact_email", "contact_name"} & contact_fields.keys():
                        sync_account("employer", contact.pk, subject=contact)
                elif any(contact_fields.values()):
                    contact = contacts.create(
                        organisation_id=pk, is_primary=True, contact_type=REPRESENTATIVE, **contact_fields,
                    )
                if change_default and not org.is_default:
                    Organisation.objects.filter(is_default=True).update(is_default=False, updated_at=timezone.now())
                    fields["is_default"] = True
                for attr, value in fields.items():
                    setattr(org, attr, value)
                if fields or contact_fields:
                    org.save(update_fields=[*fields, "updated_at"])
                row = to_organisation_row(org, contact)
        except Organisation.DoesNotExist:
            return _error("Organisation not found.", 404)
        except ValidationError as exc:
            return _error(str(exc), 400)
        except ProfileEmailInUse as exc:
            return _error(str(exc), 409)
        except DatabaseError as exc:
            return _error(f"Database error: {exc}", 502)
        if "name" in fields:
            _resync_group_names(org)
        return JsonResponse(row)

    return _error("Method not allowed.", 405)


@require_GET
@staff_only()
def organisation_logo(request, pk):
    try:
        logo = Organisation.objects.filter(pk=pk, organisation_type__in=ORGANISATION_TYPES_WITH_UKPRN_AND_LOGO).values_list("logo", flat=True).first()
    except DatabaseError:
        return _error("Could not load the organisation logo. Try again.", 503)
    if logo is None:
        return _error("Organisation logo not found.", 404)
    response = HttpResponse(bytes(logo), content_type="image/webp")
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@require_GET
@login_required
def organisation_branding(request):
    try:
        provider = _branding_provider().annotate(logo_version=MD5("logo")).values_list(
            "pk", "name", "logo_version",
        ).first()
    except DatabaseError:
        return _error("Could not load organisation branding.", 503)
    branding = None
    if provider is not None:
        pk, name, version = provider
        if version:
            branding = {
                "name": name or "Our Organisation",
                "logoUrl": reverse("organisation-branding-logo", kwargs={"pk": pk, "version": version}),
            }
    response = JsonResponse({"branding": branding})
    response["Cache-Control"] = "private, no-store"
    return response


@require_GET
@login_required
def organisation_branding_logo(request, pk, version):
    try:
        provider = _branding_provider().values_list("pk", "logo").first()
    except DatabaseError:
        return _error("Could not load organisation branding.", 503)
    if provider and provider[0] == pk and provider[1]:
        logo = bytes(provider[1])
        if md5(logo, usedforsecurity=False).hexdigest() == version:
            response = HttpResponse(logo, content_type="image/webp")
            response["Cache-Control"] = "private, max-age=31536000, immutable"
            response["X-Content-Type-Options"] = "nosniff"
            return response
    return _error("Organisation logo not found.", 404)


@require_GET
@staff_only()
def organisation_profile(request, pk):
    """Read company details, with contacts and learners for existing full-profile callers."""
    try:
        page = max(1, int(request.GET.get("learnerPage", "1")))
    except ValueError:
        return _error("learnerPage must be a whole number.", 400)

    try:
        org = Organisation.objects.get(pk=pk)
        primary = representative_contacts().filter(organisation_id=pk, is_primary=True).only(
            "contact_name", "contact_email", "contact_phone", "contact_role",
        ).first()
        actor = getattr(request, "login_account", None)
        data = {
            "organisation": to_organisation_row(org, primary),
            "canDelete": actor is not None and actor.role == "admin",
        }
        if request.GET.get("summary") != "1":
            data["contacts"] = [_contact_row(contact) for contact in _organisation_contacts(pk)
                                .order_by("-is_primary", "contact_name", "pk")]
            data["learners"] = _organisation_learner_page(pk, page)
    except Organisation.DoesNotExist:
        return _error("Organisation not found.", 404)
    except DatabaseError:
        return _error("Could not load this organisation profile. Try again.", 503)

    response = JsonResponse(data)
    response["Cache-Control"] = "private, no-store"
    return response


def _organisation_learner_page(pk, page):
    learners = EnrolmentUser.all_learners.filter(organisation_id=pk)
    count = learners.count()
    page = min(page, max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE))
    start = (page - 1) * PAGE_SIZE
    rows = list(with_aptem_status(learners.order_by("username", "pk").only(
        "id", "username", "learner_type", "programme", "programme_status",
        "representative_contact_id", "line_manager_contact_id",
    ))[start:start + PAGE_SIZE])
    contact_ids = {contact_id for learner in rows
                   for contact_id in (learner.representative_contact_id, learner.line_manager_contact_id)
                   if contact_id is not None}
    names = dict(OrganisationContact.objects.filter(organisation_id=pk, pk__in=contact_ids)
                 .values_list("pk", "contact_name"))
    return {
        "results": [{
            "id": str(learner.pk),
            "name": (learner.username or "").strip(),
            "source": "commercial" if (learner.learner_type or "").strip().casefold() == "commercial" else "apprenticeship",
            "programme": learner.programme or "",
            "status": programme_status(learner),
            "representativeName": names.get(learner.representative_contact_id) or "",
            "lineManagerName": names.get(learner.line_manager_contact_id) or "",
        } for learner in rows],
        "count": count, "page": page, "pageSize": PAGE_SIZE,
    }


@require_GET
@staff_only()
def organisation_learners(request, pk):
    try:
        page = max(1, int(request.GET.get("page", "1")))
    except ValueError:
        return _error("page must be a whole number.", 400)
    try:
        response = JsonResponse(_organisation_learner_page(pk, page))
    except DatabaseError:
        return _error("Could not load this organisation’s learners. Try again.", 503)
    response["Cache-Control"] = "private, no-store"
    return response


@require_http_methods(["DELETE"])
@csrf_protect
@staff_only()
def delete_organisation(request, pk):
    actor = getattr(request, "login_account", None)
    if actor is None or actor.role != "admin":
        return _error("Only a Super Admin can delete organisations.", 403)
    try:
        with transaction.atomic(using="enrolment"):
            _lock_our_organisation_changes()
            org = Organisation.objects.select_for_update().get(pk=pk)
            if org.is_default:
                return _error(DEFAULT_PROVIDER, 409)
            if _is_last_our_organisation(org):
                return _error(LAST_OUR_ORGANISATION, 409)
            if org.merged_into_organisation_id or Organisation.objects.filter(merged_into_organisation_id=pk).exists():
                return _error("This organisation is part of a merge history and cannot be deleted.", 409)
            if EnrolmentUser.all_learners.filter(organisation_id=pk).exists() or _assigned_as_provider(pk):
                return _error("This organisation has linked learners. You can archive it from Edit organisation.", 409)
            if OrganisationContact.objects.filter(organisation_id=pk).exists():
                return _error("This organisation has linked contacts. You can archive it from Edit organisation.", 409)
            org.delete(using="enrolment")
    except Organisation.DoesNotExist:
        return _error("Organisation not found.", 404)
    except IntegrityError:
        return _error("Other records still link to this organisation. You can archive it from Edit organisation.", 409)
    except DatabaseError:
        return _error("Could not delete this organisation. Try again.", 503)
    return HttpResponse(status=204)


@csrf_exempt
@staff_only()
def merge_organisation(request, pk):
    """Merge a source profile into an active target without erasing its history."""
    if request.method != "POST":
        return _error("Method not allowed.", 405)
    actor = getattr(request, "login_account", None)
    if actor is None or actor.role != "admin":
        return _error("Only an admin can merge organisations.", 403)
    try:
        payload = _parse_body(request)
        target_id = int(payload.get("targetOrganisationId"))
    except (ValueError, TypeError, ValidationError):
        return _error("targetOrganisationId must identify an organisation.", 400)
    if pk == target_id:
        return _error("An organisation cannot be merged into itself.", 400)
    try:
        with transaction.atomic(using="enrolment"):
            _lock_our_organisation_changes()
            locked = {
                org.pk: org for org in Organisation.objects.select_for_update()
                .filter(pk__in=[pk, target_id]).order_by("pk")
            }
            source, target = locked.get(pk), locked.get(target_id)
            if source is None or target is None:
                return _error("Organisation not found.", 404)
            if source.merged_into_organisation_id or target.merged_into_organisation_id:
                return _error("Both organisations must be active.", 409)
            if source.is_default:
                return _error(DEFAULT_PROVIDER, 409)
            if _assigned_as_provider(pk):
                return _error("Reassign its learners before merging this Learning Provider.", 409)
            if _is_last_our_organisation(source):
                return _error(LAST_OUR_ORGANISATION, 409)
            # Contact and learner changes are checked together at commit.
            contacts = OrganisationContact.objects.filter(organisation_id=pk)
            from enrolment_api.contracts.models import ManagerAssignment
            if ManagerAssignment.objects.filter(organisation_id=pk, ended_at__isnull=True).exists():
                return _error("Resolve active Contract of Services assignments before merging.", 409)
            from django.db.models.functions import Lower, Trim
            email_key = Lower(Trim("contact_email"))
            target_keys = OrganisationContact.objects.filter(organisation_id=target_id).exclude(
                contact_email__isnull=True,
            ).exclude(contact_email="").annotate(email_key=email_key).values("email_key")
            if contacts.annotate(email_key=email_key).filter(email_key__in=target_keys).exists():
                return _error("Review duplicate contacts before merging these organisations.", 409)
            if OrganisationContact.objects.filter(organisation_id=target_id, is_primary=True).exists():
                contacts.filter(is_primary=True).update(is_primary=False)
            contacts.update(organisation_id=target_id)
            reassigned = EnrolmentUser.all_learners.filter(organisation_id=pk).update(
                organisation_id=target_id, organization=target.name, employer=target.name,
            )
            source.merged_into_organisation_id = target_id
            source.merged_at = timezone.now()
            source.merged_by_account_id = actor.pk
            source.save(update_fields=["merged_into_organisation_id", "merged_at", "merged_by_account_id", "updated_at"])
            contacts = primary_contacts([source.pk, target.pk])
        return JsonResponse({"source": to_organisation_row(source, contacts.get(source.pk)),
                             "target": to_organisation_row(target, contacts.get(target.pk)), "learnersReassigned": reassigned})
    except DatabaseError as exc:
        return _error(f"Database error: {exc}", 502)


def _resync_group_names(org):
    name = (org.name or "").strip()
    EnrolmentUser.all_learners.filter(organisation_id=org.pk).update(organization=name, employer=name)


def _contact_row(contact):
    return {"id": str(contact.pk), "name": contact.contact_name, "email": contact.contact_email,
            "phone": contact.contact_phone, "type": contact.contact_type,
            "organisationId": str(contact.organisation_id), "role": contact.contact_role,
            "isPrimary": contact.is_primary}


def _organisation_contacts(pk):
    return OrganisationContact.objects.filter(organisation_id=pk).only(
        "organisation_id", "contact_name", "contact_email", "contact_phone",
        "contact_role", "contact_type", "is_primary",
    )


@csrf_exempt
@staff_only()
def organisation_contacts(request, pk):
    if request.method == "GET":
        try:
            response = JsonResponse({"results": [
                _contact_row(c) for c in _organisation_contacts(pk).order_by("contact_name", "pk")
            ]})
        except DatabaseError:
            return _error("Could not load this organisation’s contacts. Try again.", 503)
        response["Cache-Control"] = "private, no-store"
        return response
    if request.method == "POST":
        try:
            payload = _parse_body(request)
            if not isinstance(payload, dict):
                raise ValidationError("Request body must be a JSON object.")
            contact_type = payload.get("type")
            if contact_type not in (MANAGER, REPRESENTATIVE):
                raise ValidationError("Choose representative or line manager.")
            with transaction.atomic(using="enrolment"):
                contact = match_or_create_contact(
                    pk, name=payload.get("name"), email=payload.get("email"),
                    phone=payload.get("phone"), contact_type=contact_type,
                )
        except ValidationError as exc:
            return _error(str(exc), 400)
        except DatabaseError:
            return _error("The contact could not be saved. Please try again.", 409)
        return JsonResponse(_contact_row(contact), status=201)
    return _error("Method not allowed.", 405)


def _manager_contacts():
    return OrganisationContact.objects.filter(
        contact_type__in=(MANAGER, OrganisationContact.BOTH), organisation_id__isnull=False,
    )



@csrf_exempt
@staff_only()
def employers(request):
    """Compatibility API for manager contact profiles."""
    if request.method == "GET":
        from django.db.models import Q

        search = (request.GET.get("search") or "").strip()
        organisation = (request.GET.get("organisation") or "").strip()
        try:
            contacts = _manager_contacts()
            if search:
                contacts = contacts.filter(Q(contact_name__icontains=search) | Q(contact_email__icontains=search))
            if organisation:
                contacts = contacts.filter(organisation_id=int(organisation))
            contacts = list(contacts.order_by("contact_name", "id"))
            names = _resolve_groups({contact.organisation_id for contact in contacts})
            rows = [to_employer_row(contact, names) for contact in contacts]
        except ValueError:
            return _error("organisation must be a whole number.", 400)
        except DatabaseError as exc:
            return _error(f"Database error: {exc}", 502)
        return JsonResponse({"count": len(rows), "results": rows})

    if request.method == "POST":
        try:
            fields = write_employer_fields(_parse_body(request), require_create=True, resolve_groups=_resolve_groups)
            ids = fields.get("employer_group_ids") or []
            if len(ids) != 1:
                raise ValidationError("Select exactly one organisation.")
            with transaction.atomic(using="enrolment"):
                contact = match_or_create_contact(
                    ids[0], name=f'{fields["first_name"]} {fields["surname"]}',
                    email=fields.get("email"), phone=fields.get("mobile"), contact_type=MANAGER,
                )
                if "gender" in fields:
                    contact.gender = fields["gender"]
                    contact.save(update_fields=["gender", "updated_at"])
        except ValidationError as exc:
            return _error(str(exc), 400)
        except DatabaseError:
            return _error("The contact could not be saved. Please try again.", 409)
        return JsonResponse(to_employer_row(contact), status=201)
    return _error("Method not allowed.", 405)


@csrf_exempt
@staff_only()
def employer_detail(request, pk):
    if request.method not in ("GET", "PUT", "PATCH"):
        return _error("Method not allowed.", 405)
    try:
        with transaction.atomic(using="enrolment"):
            contact = _manager_contacts().filter(pk=pk).first()
            if contact is None:
                return _error("Line manager not found.", 404)
            if request.method != "GET":
                lock_organisation(contact.organisation_id)
                contact.refresh_from_db()
                fields = write_employer_fields(_parse_body(request), resolve_groups=_resolve_groups)
                if fields.get("employer_group_ids", [contact.organisation_id]) != [contact.organisation_id]:
                    raise ValidationError("A contact belongs to one organisation. Create a new contact for a different organisation.")
                name = " ".join(filter(None, [fields.get("first_name", contact.first_name),
                                             fields.get("surname", contact.surname)]))
                if not name:
                    raise ValidationError("Enter a contact name.")
                identity_changed = name != contact.contact_name
                contact.contact_name = name
                if "email" in fields:
                    email = (fields["email"] or "").strip().lower()
                    assert_available_for_email_change(contact.contact_email, email)
                    identity_changed |= email != contact.contact_email
                    contact.contact_email = email
                if "mobile" in fields:
                    contact.contact_phone = fields["mobile"]
                if "gender" in fields:
                    contact.gender = fields["gender"]
                contact.save(update_fields=["contact_name", "contact_email", "contact_phone", "gender", "updated_at"])
                if identity_changed:
                    sync_account("employer", contact.pk, subject=contact)
    except ValidationError as exc:
        return _error(str(exc), 400)
    except (ProfileEmailInUse, DatabaseError):
        return _error("The contact could not be saved. Check for a duplicate email.", 409)
    return JsonResponse(to_employer_row(contact))


@staff_only()
def employer_options(request):
    """Return the choices used to validate the organisation form."""
    if request.method != "GET":
        return _error("Method not allowed.", 405)

    return JsonResponse({
        "status": ORGANISATION_STATUS_CHOICES,
        "type": ORGANISATION_TYPE_CHOICES,
        "category": ORGANISATION_CATEGORY_CHOICES,
        "levyStatus": LEVY_STATUS_CHOICES,
    })
