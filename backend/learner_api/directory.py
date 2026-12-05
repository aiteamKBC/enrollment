"""Small, read-only learner projection for the Users directory."""
from django.db import connections
from django.db.models import BooleanField, Case, Count, F, Func, Q, TextField, Value, When
from django.db.models.expressions import RawSQL
from django.db.models.functions import Coalesce, Lower, NullIf

from .models import EnrolmentUser
from .aptem_status import with_aptem_status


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

DIRECTORY_FILTERS = {
    'programme': 'programme', 'cohort': 'cohort', 'group': 'group',
    'caseOwner': 'case_owner', 'subscriptionStatus': 'status',
}
DIRECTORY_SORTS = {'id': 'id', 'name': 'username', 'email': 'email', 'programme': 'programme'}
_STRIP_CHARS = ''.join(chr(code) for code in range(0x3100) if chr(code).isspace())


def _trim(field):
    # Match the whitespace removed by the existing row mapper.
    return Func(Coalesce(field, Value('')), Value(_STRIP_CHARS), function='BTRIM', output_field=TextField())


def _effective_status(queryset):
    return queryset.alias(_aptem_status_key=Lower(_trim('_aptem_programme_status'))).alias(
        _effective_status=Case(When(_aptem_status_key='withdrawn', then=Value('Withdrawn')),
                               default=_trim('programme_status'), output_field=TextField()),
    )


def directory_facets(queryset):
    """Global totals and display values behind the Users page filters."""
    counts = _effective_status(queryset).aggregate(learners=Count('pk'), active=Count('pk', filter=Q(_effective_status='Active')))
    facets = queryset.order_by().annotate(
        _owner=_trim('case_owner'), _type=_trim('type'), _programme=_trim('programme'),
        _cohort=_trim('cohort'), _group=_trim('group'),
    )
    return {**counts, 'caseOwners': list(facets.exclude(_owner='').values_list('_owner', flat=True).distinct()),
            'types': list(facets.exclude(_type='').values_list('_type', flat=True).distinct()),
            'placements': list(facets.exclude(_programme='').values_list('_programme', '_cohort', '_group').distinct())}


def users_directory_page(queryset, params):
    """Page the learner segment before the client appends staff and employers."""
    page, size = params.get('page', '1'), params.get('pageSize', '8')
    if not (page.isascii() and page.isdecimal() and len(page) <= 9
            and size.isascii() and size.isdecimal() and len(size) <= 3):
        raise ValueError('Provide a valid page and pageSize.')
    page, size = int(page), int(size)
    if page < 1 or not 1 <= size <= 200:
        raise ValueError('page must be positive and pageSize must be 1 to 200.')

    def value(key):
        text = params.get(key, '')
        if len(text) > 1024:
            raise ValueError(f'{key} is too long.')
        return text

    def values(key):
        items = params.getlist(key)
        if len(items) > 100 or any(len(item) > 1024 for item in items):
            raise ValueError(f'{key} contains too many or overly long values.')
        return items

    summary = value('summary')
    if summary in {'admins', 'employers'}:
        return [], {'page': page, 'pageSize': size, 'total': 0, 'attendanceAvailable': True}
    search, name, email = value('search').strip().lower(), value('name').lower(), value('email').lower()
    if search or name or email:
        queryset = queryset.alias(_name_key=Lower(_trim('username')), _email_key=Lower(_trim('email')),
                                  _group_key=Lower(_trim('group')), _programme_key=Lower(_trim('programme')))
        if search:
            queryset = queryset.filter(Q(_name_key__contains=search) | Q(_email_key__contains=search)
                                       | Q(_group_key__contains=search) | Q(_programme_key__contains=search))
        if name:
            queryset = queryset.filter(_name_key__contains=name)
        if email:
            queryset = queryset.filter(_email_key__contains=email)
    for key, field in (('programme', 'programme'), ('cohort', 'cohort'), ('caseOwner', 'case_owner')):
        text = value(key)
        if text and (key != 'caseOwner' or text != 'any'):
            queryset = queryset.alias(_filter_text=Lower(_trim(field))).filter(_filter_text=text.strip().lower())
    groups, statuses = values('groups'), values('statuses')
    if groups:
        queryset = queryset.alias(_filter_group=Lower(_trim('group'))).filter(_filter_group__in=[g.strip().lower() for g in groups])
    if statuses:
        queryset = queryset.alias(_filter_status=_trim('status')).filter(_filter_status__in=statuses)
    kind = value('type')
    if kind and kind != 'all':
        queryset = queryset.alias(_display_type=Coalesce(NullIf(_trim('type'), Value('')), Value('User'), output_field=TextField()))
        queryset = queryset.filter(_display_type=kind)
    status = value('programmeStatus')
    if summary == 'active' and status not in ('', 'Active'):
        queryset = queryset.none()
    elif status or summary == 'active':
        queryset = _effective_status(queryset).filter(_effective_status=status or 'Active')

    mode = value('attendanceMode')
    if mode not in ('', 'live', 'lazy'):
        raise ValueError('Unknown attendance mode.')
    from .attendance_mode import TABLE, _ready
    with connections[queryset.db].cursor() as cursor:
        attendance_available = cursor.db.vendor == 'postgresql' and _ready(cursor)
    if attendance_available:
        queryset = queryset.annotate(_directory_mode=RawSQL(f'''COALESCE((SELECT CASE WHEN p.mode='lazy' THEN 'lazy' ELSE 'live' END
            FROM {TABLE} p WHERE p.learner_id="enrolment"."Created_users".id), 'live')''', [], output_field=TextField()))
        if mode:
            queryset = queryset.filter(_directory_mode=mode)
    elif mode:
        queryset = queryset.none()

    sort = value('sort') or 'id'
    field = DIRECTORY_SORTS.get(sort.removeprefix('-'))
    if field is None:
        raise ValueError('Unknown directory sort.')
    order = F(field).desc(nulls_last=True) if sort.startswith('-') else F(field).asc(nulls_last=True)
    total = queryset.count()
    start = (page - 1) * size
    rows = list(queryset.order_by(order, 'id')[start:start + size]) if start < total else []
    return rows, {'page': page, 'pageSize': size, 'total': total, 'attendanceAvailable': attendance_available}


def directory_page(queryset, params):
    """Return a bounded, deterministic page when a caller opts into pagination."""
    page_size = params.get('pageSize')
    if page_size is None:
        return list(queryset), None
    page = params.get('page', '1')
    if (not page_size.isascii() or not page_size.isdecimal() or len(page_size) > 3
            or not page.isascii() or not page.isdecimal() or len(page) > 5):
        raise ValueError('Provide a valid page and pageSize.')
    page, page_size = int(page), int(page_size)
    if page < 1 or not 1 <= page_size <= 200 or (page - 1) * page_size > 50_000:
        raise ValueError('pageSize must be 1 to 200 and the offset must be at most 50,000.')

    search = params.get('search', '').strip()
    if len(search) > 120:
        raise ValueError('Search must be at most 120 characters.')
    if search:
        queryset = queryset.filter(Q(username__icontains=search) | Q(email__icontains=search))
    for parameter, field in DIRECTORY_FILTERS.items():
        value = params.get(parameter, '').strip()
        if len(value) > 256:
            raise ValueError(f'{parameter} must be at most 256 characters.')
        if value:
            queryset = queryset.filter(**{f'{field}__iexact': value})

    sort = params.get('sort', 'id')
    field = DIRECTORY_SORTS.get(sort.removeprefix('-'))
    if field is None:
        raise ValueError('Unknown directory sort.')
    order = F(field).desc(nulls_last=True) if sort.startswith('-') else F(field).asc(nulls_last=True)
    queryset = queryset.order_by(order, 'id') if field != 'id' else queryset.order_by(order)
    start = (page - 1) * page_size
    rows = list(queryset[start:start + page_size + 1])
    return rows[:page_size], {'page': page, 'pageSize': page_size, 'hasMore': len(rows) > page_size}


def _has_plan(field):
    # Match bool() in to_list_row for all JSON types, including SQL NULL and
    # JSON null. Cast/transfer neither plan to Python just to check its presence.
    return (
        Q(**{f"{field}__isnull": False})
        & ~Q(**{field: None})
        & ~Q(**{f"{field}__in": [[], {}, "", False, 0]})
    )


def learner_directory_queryset(learner_type=""):
    queryset = EnrolmentUser.all_learners.only(*DIRECTORY_FIELDS).annotate(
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
