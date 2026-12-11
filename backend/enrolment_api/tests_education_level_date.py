import json
import os
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import RequestFactory, SimpleTestCase

from .education_level_date import education_level_date
from .ilr_effective_dates import EDUCATION_KEY


class EducationLevelDateEndpointTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.learner = SimpleNamespace(pk=17, username="Test Learner")
        self.model = MagicMock()
        self.model.objects.filter.return_value.first.return_value = self.learner
        self.model.objects.select_for_update.return_value.get.return_value = self.learner
        self.admin = SimpleNamespace(role="admin", subject_type="staff", is_active=True,
                                     subject_id=7, email="admin@example.test")

    def call(self, method="get", payload=None, account=None):
        request = getattr(self.factory, method)("/enrolment_api/education-level-date/apprenticeship/17/",
            data=json.dumps(payload) if payload is not None else None, content_type="application/json")
        request.login_account = account or self.admin
        request._dont_enforce_csrf_checks = True
        return education_level_date(request, "apprenticeship", 17)

    @patch.dict(os.environ, {"ENROLMENT_API_REQUIRE_AUTH": "0"})
    def test_only_active_admin_can_access_dates(self):
        staff = SimpleNamespace(role="staff", subject_type="staff", is_active=True)
        self.assertEqual(self.call(account=staff).status_code, 403)
        self.assertEqual(self.call("patch", {"dateLevelAppliesFrom": "2026-09-01"}, staff).status_code, 403)

    @patch.dict(os.environ, {"ENROLMENT_API_REQUIRE_AUTH": "0"})
    @patch("enrolment_api.education_level_date.transaction.atomic", return_value=nullcontext())
    @patch("enrolment_api.education_level_date.read_ilr_details", return_value={"highestQualification": "Full level 3"})
    @patch("enrolment_api.education_level_date.ExtendedIlr")
    @patch("enrolment_api.education_level_date.KINDS")
    def test_admin_correction_persists_and_audits_without_changing_answers(self, kinds, extended, _details, _atomic):
        kinds.get.return_value = self.model
        row = SimpleNamespace(wizard_draft={
            "ilrDetails": {"highestQualification": "Full level 3"},
            EDUCATION_KEY: {"firstSavedAt": "2026-09-01T10:00:00+00:00",
                            "appliesFrom": "2026-09-01", "audit": []},
        }, answers={"signed": True}, save=MagicMock())
        extended.objects.select_for_update.return_value.filter.return_value.first.return_value = row
        response = self.call("patch", {"dateLevelAppliesFrom": "2026-08-20"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)["dateLevelAppliesFrom"], "2026-08-20")
        self.assertEqual(row.wizard_draft[EDUCATION_KEY]["audit"][0]["actorId"], 7)
        self.assertEqual(row.wizard_draft[EDUCATION_KEY]["audit"][0]["previousValues"]["appliesFrom"], "2026-09-01")
        self.assertEqual(row.wizard_draft["ilrDetails"]["highestQualification"], "Full level 3")
        self.assertEqual(row.answers, {"signed": True})
        row.save.assert_called_once()

    @patch.dict(os.environ, {"ENROLMENT_API_REQUIRE_AUTH": "0"})
    @patch("enrolment_api.education_level_date.read_ilr_details", return_value={"highestQualification": ""})
    @patch("enrolment_api.education_level_date.KINDS")
    def test_cannot_set_date_before_education_level(self, kinds, _details):
        kinds.get.return_value = self.model
        self.assertEqual(self.call("patch", {"dateLevelAppliesFrom": "2026-08-20"}).status_code, 400)
