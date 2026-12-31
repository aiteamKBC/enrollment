"""Builder-configured defaults from a learner's verified Eligibility Form."""

from copy import deepcopy
from datetime import date
from decimal import Decimal, InvalidOperation
from math import isfinite

from . import eligibility_form, eligibility_layout
from .eligibility_link import verified_application
from .employment_status_history import STATUS_CODES
from .wizard_layout import LayoutError, _is_shown, _read_path, effective_layout


# Only scalar answers in the existing wizard save contract are targets.
# Identity, signatures and the mandatory eligibility evidence use their own rules.
BUILTIN_TARGETS = {
    "ild.yearsAtAddress": ("ilrDetails.yearsAtAddress", "number", ()),
    "ild.pronouns": ("ilrDetails.pronouns", "text", ()),
    "ild.disability": ("ilrDetails.longTermDisability", "yesno", ()),
    "ild.additionalSupport": ("ilrDetails.additionalSupportDetails", "text", ()),
    "ild.employmentStatus": ("ilrDetails.employmentStatus", "dropdown", tuple(STATUS_CODES)),
    "ild.fullTimeEducation": ("ilrDetails.fullTimeEducation", "yesno", ()),
    "ild.workingHours": ("ilrDetails.workingHoursPerWeek", "number", ()),
    "xilr.contactPost": ("ilr.contact.byPost", "yesno", ()),
    "xilr.contactPhone": ("ilr.contact.byPhone", "yesno", ()),
    "xilr.contactEmail": ("ilr.contact.byEmail", "yesno", ()),
    "xilr.nokName": ("ilr.nextOfKin.fullName", "text", ()),
    "xilr.nokRelationship": ("ilr.nextOfKin.relationship", "text", ()),
    "xilr.nokSameAddress": ("ilr.nextOfKin.sameAddressAsLearner", "yesno", ()),
    "xilr.employedInEngland": ("ilr.eligibility.employedInEngland", "yesno", ()),
    "xilr.countryOfResidence": ("ilr.eligibility.countryOfResidence", "dropdown", eligibility_form.COUNTRY_OPTIONS),
    "xilr.ukEeaNational": ("ilr.eligibility.ukEeaNational", "yesno", ()),
    "xilr.nationality": ("ilr.eligibility.nationality", "dropdown", eligibility_form.NATIONALITY_OPTIONS),
    "xilr.yearsInUk": ("ilr.eligibility.yearsInUk", "number", ()),
    "xilr.workPermit": ("ilr.eligibility.requiresWorkPermit", "yesno", ()),
    # The combined visa answer remains valid when importing older applications.
    "xilr.residencyStatus": (
        "ilr.eligibility.residencyStatus", "dropdown",
        (*eligibility_form.RESIDENCY_STATUSES, "Student Visa", "Graduate Visa"),
    ),
    "xilr.employerName": ("ilr.employer.organisationName", "text", ()),
    "xilr.employerPostcode": ("ilr.employer.postcode", "text", ()),
    "xilr.employerAddress": ("ilr.employer.address", "text", ()),
    "xilr.employerCity": ("ilr.employer.city", "text", ()),
    "xilr.lineManagerName": ("ilr.employer.lineManagerName", "text", ()),
    "xilr.otherTraining": ("ilr.otherTraining.attended12m", "yesno", ()),
    "xilr.caring": ("ilr.circumstances.caringResponsibilities", "text", ()),
    "xilr.otherCircumstances": ("ilr.circumstances.other", "text", ()),
    "xilr.careLeaver": ("ilr.circumstances.careLeaver", "yesno", ()),
    "xilr.knownByOtherName": ("ilr.declarations.knownByOtherName", "yesno", ()),
    "cv.programmeUnderstanding": ("cvJob.programmeUnderstanding", "text", ()),
    "cv.careerProgression": ("cvJob.careerProgression", "text", ()),
    "cv.jobRoleRelevance": ("cvJob.jobRoleRelevance", "text", ()),
    "cv.experience": ("cvJob.experienceText", "text", ()),
    "cv.highestQualification": ("cvJob.highestQualification", "text", ()),
    "cv.highestQualificationField": ("cvJob.highestQualificationField", "text", ()),
    "cv.fieldQualification": ("cvJob.hasFieldQualification", "yesno", ()),
    "cv.gcseEnglish": ("cvJob.gcseEnglish", "yesno", ()),
    "cv.gcseMaths": ("cvJob.gcseMaths", "yesno", ()),
}
CUSTOM_TYPES = {
    "text": "text", "single_line": "text", "multi_line": "text",
    "number": "number", "date": "date", "yesno": "yesno", "dropdown": "dropdown",
}
SOURCE_TYPES = {
    "text": "text", "email": "text", "tel": "text",
    "number": "number", "date": "date", "bool": "yesno", "choice": "dropdown",
}
BUILTIN_STEPS = {"ilrDetails": "ilr-details", "ilr": "ilr", "cvJob": "cv-job"}


def target_spec(item):
    if item.get("builtin"):
        return BUILTIN_TARGETS.get(item["key"])
    kind = CUSTOM_TYPES.get(item.get("type"))
    options = item.get("options") or ()
    # Existing single-choice radio fields with a literal Yes/No pair already
    # act as binary questions and store those option values as text.
    if item.get("type") == "radio" and set(options) == {"Yes", "No"}:
        kind = "yesno"
    return (f'custom.{item["key"]}', kind, options) if kind else None


def sources(layout, *, historical=False):
    builtin, custom = eligibility_form.asked_questions(layout, include_retired_residency=historical)
    texts = (layout or {}).get("texts") or {}
    result = {}
    for key, details in builtin.items():
        if key in eligibility_form.LEGACY_ADDRESS_FIELDS or key == "programme":
            continue
        column, kind, *_ = eligibility_form.FIELD_BY_KEY[key]
        if kind in SOURCE_TYPES:
            result[key] = {"type": SOURCE_TYPES[kind], "column": column,
                           "label": texts.get(f"{key}.label"), "options": details.get("options")}
    for item in custom:
        result[item["key"]] = {key: item.get(key) for key in ("column", "label", "type", "options")}
    return result


def catalogue(cursor):
    current = eligibility_layout.read_current(cursor)
    return {
        "sources": [{**{key: value for key, value in source.items() if key != "column"}, "key": key}
                    for key, source in sources(current[1] if current else None).items()],
        "targets": {key: {"type": kind, "options": options}
                    for key, (_, kind, options) in BUILTIN_TARGETS.items()},
    }


def _mapped_items(layout):
    return [(step, item) for step in (layout or {}).get("steps") or [] for item in step["items"]
            if item.get("prefillFromEligibility") and not item.get("hidden") and not step.get("hidden")]


def validate_mappings(cursor, layout, kind):
    mappings = _mapped_items(layout)
    if not mappings:
        return
    if kind != "apprenticeship":
        raise LayoutError("Eligibility Form prefills are available for apprenticeship wizards.")
    current = eligibility_layout.read_current(cursor)
    available = sources(current[1] if current else None)
    for step, item in mappings:
        source = available.get(item["prefillFromEligibility"])
        if item["prefillFromEligibility"] == "residencyStatus":
            # Existing mappings can still read historical answers without blocking new publishes.
            source = {"type": "dropdown", "options": ()}
        target = target_spec(item)
        if not source or not target or source["type"] != target[1] or (
            target[1] == "dropdown" and not set(source["options"] or ()).issubset(target[2])
        ) or (
            item.get("builtin") and BUILTIN_STEPS[target[0].split(".", 1)[0]] != step["slug"]
        ):
            raise LayoutError(f'Choose a compatible Eligibility Form question for {item.get("label") or item["key"]}.')


def _value(item, target, source, raw):
    path, kind, options = target
    if source["type"] != kind:
        return None
    if kind == "yesno" and isinstance(raw, bool):
        return ("Yes" if raw else "No") if path.startswith("custom.") else raw
    if kind == "dropdown" and raw in (source["options"] or ()) and raw in options:
        return raw
    if kind == "text" and isinstance(raw, str) and raw.strip():
        if item.get("type") == "single_line" and (len(raw) > 500 or "\n" in raw or "\r" in raw):
            return None
        return raw
    if kind == "date" and isinstance(raw, str) and len(raw) == 10:
        try:
            return date.fromisoformat(raw).isoformat()
        except ValueError:
            return None
    if kind == "number" and isinstance(raw, (str, int, float, Decimal)) and not isinstance(raw, bool):
        try:
            number = Decimal(str(raw))
        except InvalidOperation:
            return None
        if not number.is_finite():
            return None
        if path in {"ilrDetails.yearsAtAddress", "ilr.eligibility.yearsInUk"}:
            return int(number) if 0 <= number <= 120 and number == number.to_integral_value() else None
        if path == "ilrDetails.workingHoursPerWeek":
            return str(round(number, 2)) if 0 < number <= 168 and number == round(number, 2) else None
        ui_number = float(number)
        if not isfinite(ui_number) or (ui_number == 0 and number != 0):
            return None
        return str(number)
    return None


def _put(document, path, value):
    *parents, name = path.split(".")
    for part in parents:
        document = document.setdefault(part, {})
    document[name] = value


def _blank(value):
    return value is None or value == ""


def _target_visible(path, state):
    details = state.get("ilrDetails") or {}
    if path == "ilrDetails.yearsAtAddress":
        return details.get("sinceBirth") is not True
    if path == "ilrDetails.workingHoursPerWeek":
        return details.get("employmentStatus") == "In paid employment"
    if path == "ilrDetails.additionalSupportDetails":
        return details.get("longTermDisability") is True and not (
            {"98", "99"} & set(details.get("healthConditionCodes") or ())
        )
    if path == "ilr.eligibility.yearsInUk":
        return _read_path(state, "ilr.eligibility.residentPrev3Years") is False
    if path == "ilr.eligibility.requiresWorkPermit":
        return _read_path(state, "ilr.eligibility.ukEeaNational") is False
    return True


def wizard_defaults(cursor, learner_id, payload, *, signed_ilr=False, signed_extended=False):
    current = effective_layout(cursor, "apprenticeship", learner_id, layout_keys=("steps", "contractRollout"))
    layout = current[1] if current else None
    mappings = _mapped_items(layout)
    if not mappings:
        return {}
    application = verified_application(learner_id)
    if not application:
        return {}
    version = application.get("layout_version")
    publication = eligibility_layout.read_published_version(cursor, version) if version else None
    if version and not publication:
        return {}
    available = sources(publication["layout"] if publication else None, historical=True)
    state = deepcopy({**(payload.get("draft") or {}), "ilr": payload.get("answers") or {}})
    saved_custom = state.get("custom") or {}
    existing = payload.get("prefill") or {}
    candidates = []
    for step, item in mappings:
        slug = step["slug"]
        if (signed_ilr and slug in {"ilr-details", "personal-details"}) or (signed_extended and slug == "ilr"):
            continue
        target = target_spec(item)
        source = available.get(item["prefillFromEligibility"])
        if not target or not source:
            continue
        path = target[0]
        if path.startswith("custom.") and item["key"] in saved_custom:
            continue
        if not _blank(_read_path(state, path)):
            continue
        if path.startswith("ilr."):
            if not _blank(_read_path(existing.get("answers"), path[4:])):
                continue
        elif (payload.get("meta", {}).get("ilrFieldPolicy", {}).get("fields", {}).get(path) or {}).get("readOnly"):
            continue
        value = _value(item, target, source, application.get(source["column"]))
        if value is not None:
            candidates.append((item, path, value))

    steps = layout["steps"]
    items = {item["key"]: item for step in steps for item in step["items"] if not item.get("builtin")}
    item_steps = {item["key"]: step["slug"] for step in steps for item in step["items"]}
    hidden_steps = {step["slug"] for step in steps if step.get("hidden")}
    hidden_builtin = {item["key"] for step in steps for item in step["items"]
                      if item.get("builtin") and (step.get("hidden") or item.get("hidden"))}
    context = (items, item_steps, hidden_steps, hidden_builtin)
    # Fill triggers before evaluating their conditional follow-ups.
    result = {}
    while candidates:
        remaining = []
        for item, path, value in candidates:
            if _target_visible(path, state) and _is_shown(item, context, state, state.get("ilr")):
                _put(state, path, value)
                _put(result, path, value)
            else:
                remaining.append((item, path, value))
        if len(remaining) == len(candidates):
            break
        candidates = remaining
    return result
