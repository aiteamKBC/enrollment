"""Bounded staff and manager-contact slice for the mixed Users directory.

The legacy staff/employer collections stay available to existing callers. This
read returns counts and filter choices without serialising their full tables;
only the rows visible after the learner slice are mapped into JSON.
"""

from django.db import DatabaseError
from django.db.models import Q, TextField, Value
from django.db.models.functions import Coalesce, Lower, NullIf, Trim
from django.http import JsonResponse
from django.views.decorators.http import require_GET

from login.permissions import staff_only

from .models import Organisation, OrganisationContact, StaffUser
from .mappers import to_employer_row, to_staff_row
from .employers import _resolve_groups
from .directory import filter_directory_name
from login.identity import accesses_for_staff


def _csv_filter(params, name):
    return [value for value in params.get(name, "").split("~") if value]


def _non_learner_excluded(params):
    return any(params.get(name) for name in (
        "programme", "cohort", "programmeStatus", "attendanceMode",
    ))


def staff_directory_filtered(queryset, params):
    if _non_learner_excluded(params) or params.get("summary") in ("learners", "active", "employers"):
        return queryset.none()
    search = params.get("search", "").strip()
    if search and params.get('searchBy') == 'name':
        queryset = filter_directory_name(queryset, 'username', search)
    elif search:
        queryset = queryset.filter(
            Q(username__icontains=search) | Q(email__icontains=search)
            | Q(organization__icontains=search)
        )
    if params.get("name"):
        queryset = queryset.filter(username__icontains=params["name"])
    if params.get("email"):
        queryset = queryset.filter(email__icontains=params["email"])
    groups = _csv_filter(params, "groups")
    if groups:
        queryset = queryset.alias(_directory_group=Lower(Trim("organization"))).filter(
            _directory_group__in=[value.strip().lower() for value in groups]
        )
    statuses = _csv_filter(params, "statuses")
    if statuses:
        queryset = queryset.alias(_directory_status=Trim("status")).filter(_directory_status__in=statuses)
    kind = params.get("type")
    if kind and kind != "all":
        queryset = queryset.alias(_directory_type=Coalesce(
            NullIf(Trim("position"), Value("")),
            NullIf(Trim("type"), Value("")), Value("Admin"), output_field=TextField(),
        )).filter(_directory_type=kind)
    owner = params.get("caseOwner")
    if owner and owner != "any":
        queryset = queryset.alias(_directory_owner=Lower(Trim("case_owner"))).filter(
            _directory_owner=owner.strip().lower()
        )
    return queryset


def employer_directory_filtered(queryset, params):
    if (_non_learner_excluded(params)
            or params.get("summary") in ("learners", "active", "admins")
            or _csv_filter(params, "statuses")
            or (params.get("type") and params.get("type") not in ("all", "Employer"))
            or params.get("caseOwner") not in (None, "", "any")):
        return queryset.none()
    search = params.get("search", "").strip()
    if search and params.get('searchBy') == 'name':
        queryset = filter_directory_name(queryset, 'contact_name', search)
    elif search:
        matching_orgs = Organisation.objects.filter(name__icontains=search).values("pk")
        queryset = queryset.filter(
            Q(contact_name__icontains=search) | Q(contact_email__icontains=search)
            | Q(organisation_id__in=matching_orgs)
        )
    if params.get("name"):
        queryset = queryset.filter(contact_name__icontains=params["name"])
    if params.get("email"):
        queryset = queryset.filter(contact_email__icontains=params["email"])
    groups = _csv_filter(params, "groups")
    if groups:
        matching_orgs = Organisation.objects.alias(_directory_name=Lower(Trim("name"))).filter(
            _directory_name__in=[value.strip().lower() for value in groups]
        ).values("pk")
        queryset = queryset.filter(organisation_id__in=matching_orgs)
    return queryset


def staff_directory_facets():
    staff = StaffUser.objects.all()
    display_types = staff.annotate(_directory_type=Coalesce(
        NullIf(Trim("position"), Value("")),
        NullIf(Trim("type"), Value("")), Value("Admin"), output_field=TextField(),
    )).order_by().values_list("_directory_type", flat=True).distinct()
    owners = staff.order_by().values_list("case_owner", flat=True).distinct()
    return {
        "types": sorted({value for value in display_types if value}),
        "caseOwners": sorted({str(value).strip() for value in owners if value and str(value).strip()}),
    }


def staff_assignment_choices(staff_rows):
    """Project assignment choices without serialising unrelated staff details."""
    from .skills_coach_eligibility import active_staff_ids, issue as coach_issue
    staff_rows = list(staff_rows)
    active_ids = active_staff_ids(staff_rows)
    owners, coaches = [], []
    for person in staff_rows:
        name = (person.username or "").strip()
        email = (person.email or "").strip()
        grants = accesses_for_staff(person)
        if name and "super-admin" in grants:
            owners.append(name)
        if not coach_issue(person, active_ids=active_ids):
            coaches.append({"id": str(person.uuid), "name": name, "email": email})
    return {"caseOwners": owners, "coaches": coaches}


@require_GET
@staff_only()
def staff_assignment_options(request):
    try:
        staff = StaffUser.objects.only("uuid", "username", "email", "access", "access_extra", "status").order_by("username", "id")
        return JsonResponse(staff_assignment_choices(staff))
    except DatabaseError as exc:
        return JsonResponse({"error": f"Database error: {exc}"}, status=502)


@require_GET
@staff_only()
def support_directory(request):
    """Return an ordered staff-then-employer slice and accurate totals.

    includeMetadata=false skips the whole-directory total and filter choices.
    includeActionMetadata=false also omits the legacy learning-plan flag.
    """
    try:
        include_action_metadata = request.GET.get('includeActionMetadata') != 'false'
        limit = int(request.GET.get("limit", "0"))
        offset = int(request.GET.get("offset", "0"))
    except ValueError:
        return JsonResponse({"error": "limit and offset must be whole numbers."}, status=400)
    if not 0 <= limit <= 100 or offset < 0:
        return JsonResponse({"error": "limit must be 0–100 and offset must be non-negative."}, status=400)

    try:
        all_staff = StaffUser.objects.all()
        all_managers = OrganisationContact.objects.filter(
            contact_type__in=(OrganisationContact.LINE_MANAGER, OrganisationContact.BOTH),
            organisation_id__isnull=False,
        )
        if request.GET.get('metadataOnly') == 'true':
            return JsonResponse({'totalCount': all_staff.count() + all_managers.count(), **staff_directory_facets()})
        staff = staff_directory_filtered(all_staff, request.GET)
        managers = employer_directory_filtered(all_managers, request.GET)
        staff_count = staff.count()
        employer_count = managers.count()
        metadata = {}
        if request.GET.get("includeMetadata") != "false":
            total_staff = staff_count if staff is all_staff else all_staff.count()
            total_managers = employer_count if managers is all_managers else all_managers.count()
            metadata = {"totalCount": total_staff + total_managers, **staff_directory_facets()}
        rows = []
        if limit:
            if offset < staff_count:
                visible_staff = staff.order_by("username", "id")[offset:offset + limit]
                rows.extend({
                    **to_staff_row(person, include_action_metadata=include_action_metadata), "source": "staff",
                } for person in visible_staff)
            remaining = limit - len(rows)
            if remaining:
                manager_offset = max(0, offset - staff_count)
                visible_managers = list(managers.order_by("contact_name", "id")[manager_offset:manager_offset + remaining])
                names = _resolve_groups({person.organisation_id for person in visible_managers})
                rows.extend({
                    "id": row["id"], "uuid": None, "name": row["name"], "type": "Employer",
                    "email": row["email"], "group": ", ".join(row["employerGroupNames"]),
                    "subscriptionStatus": "", "subscriptionVerified": False,
                    **({"learningPlan": False} if include_action_metadata else {}),
                    "programmeStatus": "", "source": "employer",
                    "employer": row,
                } for row in (to_employer_row(person, names) for person in visible_managers))
    except DatabaseError as exc:
        return JsonResponse({"error": f"Database error: {exc}"}, status=502)
    return JsonResponse({
        "count": staff_count + employer_count,
        "staffCount": staff_count,
        "employerCount": employer_count,
        "results": rows,
        **metadata,
    })
