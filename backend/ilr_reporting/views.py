"""Staff-only, read-only reference and pure validation APIs; no ORM access."""
from __future__ import annotations

import json

from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from enrolment_api.auth import enrolment_login_required
from programme_suitability.permissions import is_staff

from .catalogue import SUPPORTED_YEARS, options, release
from .lars import search, search_standards
from .rules import validate_aim
from .template_rules import publication_snapshot, validate_template


def _error(message: str, status: int = 400) -> JsonResponse:
    return JsonResponse({"error": message}, status=status)


@never_cache
@enrolment_login_required
@require_http_methods(["GET"])
def reference_releases(request):
    return JsonResponse({"releases": [
        {"year": year, "schema_release": release(year)["schema_release"],
         "validation_release": release(year)["validation_release"],
         "lars_release": release(year)["lars_release"]}
        for year in sorted(SUPPORTED_YEARS)
    ]})


@never_cache
@enrolment_login_required
@require_http_methods(["GET"])
def reference_options(request):
    query = request.GET
    year = query.get("year", "2026-27")
    field = query.get("field", "")
    try:
        result = options(
            field, year=year, start_date=query.get("start_date") or None,
            funding_model=query.get("funding_model") or None,
            programme_type=query.get("programme_type") or None,
            aim_type=query.get("aim_type") or None,
            completion_status=query.get("completion_status") or None,
            outcome=query.get("outcome") or None,
            learn_aim_ref=query.get("learn_aim_ref") or None,
            financial_type=query.get("financial_type") or None,
            hours_type=query.get("hours_type") or None,
            fam_type=query.get("fam_type") or None,
            prescribed_he=query.get("prescribed_he") == "true",
            template_default=query.get("template_default") == "true",
            learner_child_record=query.get("learner_child_record") == "true",
            english_maths_component=query.get("english_maths_component") == "true",
            existing_code=query.get("existing_code") or None,
        )
        metadata = release(year)
    except ValueError as exc:
        return _error(str(exc))
    return JsonResponse({"year": year, "field": field, "schema_release": metadata["schema_release"],
                         "validation_release": metadata["validation_release"],
                         "lars_release": metadata["lars_release"], "options": result})


@never_cache
@enrolment_login_required
@require_http_methods(["GET"])
def learning_aim_search(request):
    query = request.GET
    year = query.get("year", "2026-27")
    funding = query.get("funding_model", "")
    start = query.get("start_date", "")
    if not funding or not start:
        return _error("funding_model and start_date are required")
    try:
        release(year)
        result = search(query.get("q", ""), funding_model=funding, start_date=start,
                        standard_code=query.get("standard_code") or None,
                        programme_type=query.get("programme_type") or None)
    except ValueError as exc:
        return _error(str(exc))
    return JsonResponse({"year": year, "lars_release": "v12", "options": result})


@never_cache
@enrolment_login_required
@require_http_methods(["GET"])
def apprenticeship_standard_search(request):
    if not is_staff(request):
        return _error("Programme staff access required", 403)
    year = request.GET.get("year", "2026-27")
    start = request.GET.get("start_date", "")
    if not start:
        return _error("start_date is required")
    try:
        release(year)
        result = search_standards(request.GET.get("q", ""), start_date=start)
    except ValueError as exc:
        return _error(str(exc))
    return JsonResponse({"year": year, "lars_release": "v12", "options": result})


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(["POST"])
def template_preflight(request):
    """Validate or preview publication; never read or write a database."""
    if not is_staff(request):
        return _error("Programme staff access required", 403)
    if len(request.body) > 256_000:
        return _error("Validation request is too large", 413)
    try:
        payload = json.loads(request.body)
        if not isinstance(payload, dict) or not isinstance(payload.get("template"), dict):
            return _error("Expected a template object")
        stage = payload.get("stage", "draft")
        result = validate_template(payload["template"], stage=stage)
        if stage == "publish" and result["publishable"]:
            _snapshot, digest = publication_snapshot(payload["template"])
            result["snapshot_sha256"] = digest
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        return _error(str(exc))
    return JsonResponse(result)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(["POST"])
def validate_aim_record(request):
    if len(request.body) > 256_000:
        return _error("Validation request is too large", 413)
    try:
        payload = json.loads(request.body)
        if not isinstance(payload, dict) or not isinstance(payload.get("record"), dict):
            return _error("Expected a record object")
        result = validate_aim(payload["record"], stage=payload.get("stage", "draft"))
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        return _error(str(exc))
    return JsonResponse(result)
