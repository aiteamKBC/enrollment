"""RequestFactory checks for read-only ILR reference endpoints; no test DB."""
from __future__ import annotations

import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "enrollment_service.settings")

import django  # noqa: E402

django.setup()

from django.test import RequestFactory  # noqa: E402

from .test_catalogue import programme  # noqa: E402
from .test_template_rules import synthetic_template  # noqa: E402
from .views import (apprenticeship_standard_search, learning_aim_search, reference_options,
                    reference_releases, template_preflight, validate_aim_record)  # noqa: E402


class ReferenceApiTests(unittest.TestCase):
    def setUp(self):
        self.factory = RequestFactory()

    @patch("enrolment_api.auth.auth_required", return_value=False)
    def test_filtered_options_and_search(self, _auth):
        releases = reference_releases(self.factory.get("/enrolment_api/ilr-reference/releases/"))
        self.assertEqual([row["year"] for row in json.loads(releases.content)["releases"]], ["2026-27"])
        request = self.factory.get("/enrolment_api/ilr-reference/options/", {
            "field": "financial_code", "year": "2026-27", "financial_type": "PMR",
        })
        response = reference_options(request)
        self.assertEqual(response.status_code, 200)
        self.assertEqual({x["code"] for x in json.loads(response.content)["options"]}, {"1", "2", "3"})
        search = self.factory.get("/enrolment_api/ilr-reference/learning-aims/", {
            "q": "ZPROG001", "year": "2026-27", "funding_model": "36",
            "start_date": "2026-09-01",
        })
        response = learning_aim_search(search)
        self.assertEqual(response.status_code, 200)
        self.assertIn("ZPROG001", {x["code"] for x in json.loads(response.content)["options"]})

    @patch("enrolment_api.auth.auth_required", return_value=False)
    def test_standard_aim_search_uses_programme_type_and_supports_older_clients(self, _auth):
        for extra, expected in [({}, True), ({"programme_type": "25"}, True),
                                ({"programme_type": "24"}, False), ({"standard_code": "99999999"}, False)]:
            request = self.factory.get("/enrolment_api/ilr-reference/learning-aims/", {
                "q": "Z0002040", "funding_model": "36", "start_date": "2026-09-10",
                "standard_code": "651", **extra,
            })
            response = learning_aim_search(request)
            self.assertEqual(response.status_code, 200)
            self.assertEqual("Z0002040" in {row["code"] for row in json.loads(response.content)["options"]}, expected)

    @patch("enrolment_api.auth.auth_required", return_value=False)
    def test_aim_editor_context_reaches_official_option_filters(self, _auth):
        def available(field, **context):
            request = self.factory.get("/enrolment_api/ilr-reference/options/", {
                "field": field, "year": "2026-27", "funding_model": "36",
                "programme_type": "25", "aim_type": "1", **context,
            })
            response = reference_options(request)
            self.assertEqual(response.status_code, 200)
            return {row["code"]: row["label"] for row in json.loads(response.content)["options"]}

        self.assertEqual(set(available("aim_type")), {"1", "3"})
        self.assertEqual(available("outcome", completion_status="1"), {})
        self.assertEqual(set(available("outcome", completion_status="2")), {"1", "3", "8"})
        self.assertEqual(set(available("outcome_grade", completion_status="3", outcome="3")),
                         {"FL", "U", "N", "X", "Y"})
        self.assertNotIn("48", available("withdrawal_reason", completion_status="3",
                                          learn_aim_ref="ZPROG001"))

    @patch("enrolment_api.auth.auth_required", return_value=False)
    def test_validation_is_pure_and_rejects_bad_shape(self, _auth):
        request = self.factory.post("/enrolment_api/ilr-reference/validate-aim/",
                                    data=json.dumps({"record": programme(), "stage": "submission"}),
                                    content_type="application/json")
        request._dont_enforce_csrf_checks = True
        response = validate_aim_record(request)
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content)
        self.assertTrue(result["phase_2a_preflight_passed"])
        self.assertFalse(result["submission_ready"])
        request = self.factory.post("/enrolment_api/ilr-reference/validate-aim/",
                                    data=json.dumps({"record": {"fam_records": [None]}}),
                                    content_type="application/json")
        request._dont_enforce_csrf_checks = True
        self.assertEqual(validate_aim_record(request).status_code, 400)

    def test_unauthenticated_request_is_rejected_without_database_access(self):
        request = self.factory.get("/enrolment_api/ilr-reference/options/?field=aim_type")
        with patch("enrolment_api.auth.auth_required", return_value=True):
            response = reference_options(request)
        self.assertEqual(response.status_code, 401)

    @patch("enrolment_api.auth.auth_required", return_value=False)
    def test_template_preflight_and_standard_search_are_staff_only(self, _auth):
        request = self.factory.post("/enrolment_api/programme-structure/catalog/ilr-template/preflight/",
                                    data=json.dumps({"template": synthetic_template(), "stage": "publish"}),
                                    content_type="application/json")
        request._dont_enforce_csrf_checks = True
        request.login_account = SimpleNamespace(role="learner")
        self.assertEqual(template_preflight(request).status_code, 403)
        request.login_account = SimpleNamespace(role="staff")
        response = template_preflight(request)
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content)
        self.assertTrue(result["publishable"])
        self.assertEqual(len(result["snapshot_sha256"]), 64)
        search = self.factory.get("/enrolment_api/ilr-reference/standards/", {
            "year": "2026-27", "q": "Network Engineer", "start_date": "2026-09-01",
        })
        search.login_account = SimpleNamespace(role="staff")
        self.assertIn("1", {x["code"] for x in json.loads(apprenticeship_standard_search(search).content)["options"]})
