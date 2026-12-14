"""Resolve the employing company from a verified eligibility application.

Call within the same enrolment transaction that creates the learner. The
representative is a company contact, not the learner's line manager.
"""
import re
from difflib import SequenceMatcher

from django.db import connections

from learner_api.constants import DEFAULT_ORGANISATION_EDRS_ERN
from learner_api.models import Organisation


def _clean(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _key(value):
    return re.sub(r"[^0-9a-z]+", " ", _clean(value).lower()).strip()


def _postcode(value):
    return re.sub(r"\s+", "", str(value or "")).upper()


def _postcode_area(value):
    """Outward UK postcode: same area is a review hint, never an auto-link."""
    compact = _postcode(value)
    return compact[:-3] if len(compact) > 3 else compact


def _candidate_organisations(postcode, *, name=None):
    """Load only possible exact offices, or same-area offices for fuzzy review.

    Postcodes are normally ASCII letters and digits. Unusual submitted codes
    keep the original full scan. The SQL also includes stored Unicode/control
    postcodes conservatively: Python's whitespace and uppercasing semantics
    decide the final match, so the SQL must never exclude a possible match.
    """
    name_key = _key(name) if name is not None else None
    if not re.fullmatch(r"[A-Z0-9]+", postcode) or (name is not None and not name_key):
        return list(Organisation.objects.filter(merged_into_organisation_id__isnull=True))
    exact = name is not None
    # A regex subsequence is a superset of Python's normalised exact name.
    # SQL narrows the rows; Python below retains the final identity decision.
    def ascii_case_pattern(char):
        return f"[{char.lower()}{char.upper()}]" if char.isalpha() else re.escape(char)

    name_pattern = ".*".join(ascii_case_pattern(char) for char in name_key.replace(" ", "")) if exact else None
    with connections["enrolment"].cursor() as cursor:
        cursor.execute("""
            WITH active AS (
              SELECT id, "Name", "Post_code",
                     translate(regexp_replace(coalesce("Post_code", ''),
                               '[[:space:]]+', '', 'g'),
                               'abcdefghijklmnopqrstuvwxyz',
                               'ABCDEFGHIJKLMNOPQRSTUVWXYZ') AS compact
              FROM enrolment."Organisations"
              WHERE "Merged_into_organisation_id" IS NULL
            )
            SELECT id FROM active
            WHERE ((%s AND compact = %s)
               OR (NOT %s AND (CASE WHEN length(compact) > 3
                        THEN left(compact, length(compact) - 3)
                        ELSE compact END) = %s)
               OR octet_length("Post_code") <> length("Post_code")
               OR "Post_code" ~ '[[:cntrl:]]')
              AND (NOT %s OR "Name" ~ %s
                   OR octet_length("Name") <> length("Name")
                   OR "Name" ~ '[[:cntrl:]]')
            ORDER BY id
        """, [exact, postcode, exact, _postcode_area(postcode), exact, name_pattern or ""])
        ids = [found[0] for found in cursor.fetchall()]
    return list(Organisation.objects.filter(
        pk__in=ids, merged_into_organisation_id__isnull=True
    ).only('name', 'post_code').order_by('pk')) if ids else []


def resolve_application_organisation(row):
    """Reuse one unambiguous company/office, or create it; never guess a match.

    Exact normalised name plus full postcode is the only automatic match.
    Similar names in the same postcode area create a separate profile flagged
    for staff review. Street and contact details never decide identity.
    The transaction advisory lock serialises two simultaneous applications for
    the same company/office while the first one is being created.
    """
    name = _clean(row.get("employer_name"))
    postcode = _postcode(row.get("employer_postcode"))
    street = _clean(row.get("employer_address_line1"))
    if not name or not postcode or not street:
        raise ValueError("Employer name, street address and postcode are required to link an organisation.")
    submitted = {
        "address_1": street,
        "address_2": _clean(row.get("employer_address_line2")),
        "city_town": _clean(row.get("employer_town_city")),
        "county": _clean(row.get("employer_county")),
    }
    with connections["enrolment"].cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s), hashtext(%s))", [_key(name), postcode])
    active = _candidate_organisations(postcode, name=name)
    exact = [org for org in active if _key(org.name) == _key(name)
             and _postcode(org.post_code) == postcode]
    if len(exact) > 1:
        raise ValueError("Multiple exact organisation matches need staff review.")
    if exact:
        organisation = exact[0]
    else:
        active = _candidate_organisations(postcode)
        possible = [org.pk for org in active
                    if _postcode_area(org.post_code) == _postcode_area(postcode)
                    and SequenceMatcher(None, _key(org.name), _key(name)).ratio() >= 0.8]
        organisation = Organisation.objects.create(
            name=name, post_code=postcode, country="United Kingdom",
            status="Opportunity",
            edrs_ern_number=DEFAULT_ORGANISATION_EDRS_ERN,
            **submitted, potential_match_ids=possible,
        )
    return organisation
