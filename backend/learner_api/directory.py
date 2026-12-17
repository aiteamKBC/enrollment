"""Small, read-only learner projection for the Users directory."""
from hashlib import sha256
import json
from time import time

from django.core import signing
from django.db import connections
from django.db.models import BooleanField, Case, Q, TextField, Value, When
from django.db.models.functions import Coalesce, Lower, Trim
from django.db.models.expressions import RawSQL

from .models import EnrolmentUser
from .aptem_status import with_aptem_status

COUNT_MAX_AGE = 30
COUNT_SALT = 'learner-api.users-directory-count'


def directory_count_key(request):
    account = getattr(request, 'login_account', None)
    if request.GET.get('searchBy') != 'name' or account is None:
        return None
    scope = [account.pk, account.role, account.subject_type, account.subject_id]
    filters = sorted((key, values) for key, values in request.GET.lists()
                     if key not in {'limit', 'offset', 'includeMetadata', 'includeActionMetadata', 'countToken'})
    return sha256(json.dumps([scope, filters]).encode()).hexdigest()


def read_directory_count(key, token):
    if not key or not token or len(token) > 1024:
        return None
    try:
        snapshot = signing.loads(token, salt=COUNT_SALT, max_age=COUNT_MAX_AGE)
    except signing.BadSignature:
        return None
    if snapshot['key'] == key:
        return {'count': snapshot['count'], 'countAsOf': snapshot['countAsOf'], 'countToken': token}
    return None


def sign_directory_count(key, count):
    count_as_of = int(time() * 1000)
    token = signing.dumps({'key': key, 'count': count, 'countAsOf': count_as_of}, salt=COUNT_SALT)
    return {'count': count, 'countAsOf': count_as_of, 'countToken': token}


def filter_directory_name(queryset, field, search):
    for word in search.split():
        queryset = queryset.filter(**{f'{field}__icontains': word})
    return queryset

# Keep this projection aligned with mappers.to_list_row. Plans and wizard JSON
# can be many megabytes; the directory needs only a boolean for its Add/Edit
# action, not the full documents or a lifecycle sweep for every learner.
DIRECTORY_FIELDS = (
    "id", "uuid", "username", "type", "email", "group", "status",
    "programme_status", "programme", "cohort", "organization", "learner_type",
    # The directory's Case owner filter offers the owners actually present in
    # these rows, so the column has to come back with them.
    "case_owner",
)


def _has_plan(field):
    # Match bool() in to_list_row for all JSON types, including SQL NULL and
    # JSON null. Cast/transfer neither plan to Python just to check its presence.
    return (
        Q(**{f"{field}__isnull": False})
        & ~Q(**{field: None})
        & ~Q(**{f"{field}__in": [[], {}, "", False, 0]})
    )


def learner_directory_queryset(learner_type="", *, include_action_metadata=True):
    queryset = EnrolmentUser.all_learners.only(*DIRECTORY_FIELDS)
    if include_action_metadata:
        queryset = queryset.annotate(
            _directory_has_learning_plan=Case(
                When(_has_plan("learning_plan") | _has_plan("training_plan"), then=Value(True)),
                default=Value(False),
                output_field=BooleanField(),
            ),
        )
    if learner_type == "commercial":
        queryset = queryset.filter(learner_type="commercial")
    elif learner_type == "apprenticeship":
        # Rows predating the merge have a NULL type and are apprenticeship.
        queryset = queryset.exclude(learner_type="commercial")
    return with_aptem_status(queryset).order_by("id")


def _folded(queryset, field, value):
    """Match the directory's trim/lower equality without materialising rows."""
    alias = f"_directory_match_{field}"
    return queryset.alias(**{alias: Lower(Trim(field))}).filter(**{alias: value.strip().lower()})


def _with_display_status(queryset):
    # Aptem Withdrawn takes precedence over the local status in to_list_row.
    return queryset.alias(
        _directory_aptem_status=Lower(Trim("_aptem_programme_status")),
    ).alias(
        _directory_display_status=Case(
            When(_directory_aptem_status="withdrawn", then=Value("Withdrawn")),
            default=Trim(Coalesce("programme_status", Value("", output_field=TextField()))),
            output_field=TextField(),
        ),
    )


def learner_directory_filtered(queryset, params, *, attendance_status=None):
    """Apply the same filters as the Users page, before LIMIT/OFFSET."""
    search = params.get("search", "").strip()
    if search and params.get('searchBy') == 'name':
        queryset = filter_directory_name(queryset, 'username', search)
    elif search:
        queryset = queryset.filter(
            Q(username__icontains=search) | Q(email__icontains=search)
            | Q(group__icontains=search) | Q(programme__icontains=search)
        )
    for param, field in (("name", "username"), ("email", "email")):
        value = params.get(param, "")
        if value:
            queryset = queryset.filter(**{f"{field}__icontains": value})
    for param, field in (("programme", "programme"), ("cohort", "cohort"),
                         ("caseOwner", "case_owner")):
        value = params.get(param, "")
        if value and value != "any":
            queryset = _folded(queryset, field, value)
    groups = [value for value in params.get("groups", "").split("~") if value]
    if groups:
        queryset = queryset.alias(_directory_group=Lower(Trim("group"))).filter(
            _directory_group__in=[value.strip().lower() for value in groups]
        )
    statuses = [value for value in params.get("statuses", "").split("~") if value]
    if statuses:
        queryset = queryset.alias(_directory_subscription=Trim("status")).filter(
            _directory_subscription__in=statuses
        )
    kind = params.get("type", "")
    if kind and kind != "all":
        # The row mapper displays an empty Type as User.
        queryset = queryset.alias(_directory_type=Trim(Coalesce("type", Value("", output_field=TextField()))))
        allowed_types = [kind, ""] if kind == "User" else [kind]
        queryset = queryset.filter(_directory_type__in=allowed_types)
    display_status = params.get("programmeStatus", "")
    summary = params.get("summary", "all")
    if display_status or summary == "active":
        queryset = _with_display_status(queryset)
        if display_status:
            queryset = queryset.filter(_directory_display_status=display_status)
        if summary == "active":
            queryset = queryset.filter(_directory_display_status="Active")
    if summary in ("admins", "employers"):
        return queryset.none()
    mode = params.get("attendanceMode", "")
    if mode in ("live", "lazy"):
        with connections["enrolment"].cursor() as cursor:
            cursor.execute("SELECT to_regclass(%s)", ['"Learner".attendance_preferences'])
            available = cursor.fetchone()[0] is not None
        if attendance_status is not None:
            attendance_status['attendanceAvailable'] = available
        if not available:
            return queryset.none()
        queryset = queryset.alias(_directory_recorded=RawSQL(
            'EXISTS (SELECT 1 FROM "Learner".attendance_preferences p '
            'WHERE p.learner_id = "enrolment"."Created_users".id AND p.mode = %s)',
            ["lazy"], output_field=BooleanField(),
        )).filter(_directory_recorded=(mode == "lazy"))
    return queryset


def learner_directory_facets(queryset, programme="", cohort=""):
    """Distinct options from all learners, including those beyond page one."""
    def distinct(field, source):
        # Clear the directory's id ordering before DISTINCT, or PostgreSQL
        # includes id in the select and sends one option per learner.
        values = source.order_by().values_list(field, flat=True).distinct()
        return sorted({str(value).strip() for value in values if value and str(value).strip()})

    facets = {
        "programmes": distinct("programme", queryset),
        "caseOwners": distinct("case_owner", queryset),
        "types": sorted(set(["User", *distinct("type", queryset)])),
    }
    if programme:
        scoped = _folded(queryset, "programme", programme)
        facets["cohorts"] = distinct("cohort", scoped)
        if cohort:
            scoped = _folded(scoped, "cohort", cohort)
        facets["groups"] = distinct("group", scoped)
    else:
        facets["cohorts"] = []
        facets["groups"] = []
    return facets


def learner_directory_totals(queryset):
    return {"totalCount": queryset.count(),
            "activeCount": _with_display_status(queryset).filter(_directory_display_status="Active").count()}
