"""Queue activation never makes an absent ledger mandatory for exports."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.db import DatabaseError
from django.test import RequestFactory, SimpleTestCase, override_settings

from background_jobs.views import queue_organisations_export


class ExportFeatureGateTests(SimpleTestCase):
    def setUp(self):
        self.account = SimpleNamespace(role="staff", pk=17)
        self.request = RequestFactory().post("/learner_api/jobs/organisations-export/?status=Active")
        self.request._dont_enforce_csrf_checks = True
        self.request.login_account = self.account

    def call(self):
        with patch("login.permissions.authenticate_request", return_value=self.account):
            return queue_organisations_export(self.request)

    @override_settings(BACKGROUND_ORGANISATION_EXPORTS_ENABLED=False)
    def test_disabled_does_not_touch_job_ledger(self):
        with patch("background_jobs.views.enqueue") as enqueue, patch("background_jobs.views.connections") as connections:
            response = self.call()
        self.assertEqual(response.status_code, 409)
        self.assertJSONEqual(response.content, {"code": "background_exports_disabled", "fallbackAllowed": True})
        enqueue.assert_not_called()
        connections.__getitem__.assert_not_called()

    @override_settings(BACKGROUND_ORGANISATION_EXPORTS_ENABLED=True)
    def test_missing_ledger_is_explicit_pre_acceptance_fallback(self):
        cursor = MagicMock()
        cursor.fetchone.return_value = (None,)
        connection = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        with patch("background_jobs.views.connections") as connections, \
                patch("background_jobs.views.enqueue") as enqueue:
            connections.__getitem__.return_value = connection
            response = self.call()
        self.assertEqual(response.status_code, 503)
        self.assertJSONEqual(response.content, {"code": "job_ledger_missing", "fallbackAllowed": True})
        enqueue.assert_not_called()

    @override_settings(BACKGROUND_ORGANISATION_EXPORTS_ENABLED=True)
    def test_acceptance_and_ambiguous_failure_do_not_offer_fallback(self):
        cursor = MagicMock()
        cursor.fetchone.return_value = ("background_jobs_backgroundjob",)
        connection = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        with patch("background_jobs.views.connections") as connections, \
                patch("background_jobs.views.enqueue", return_value=SimpleNamespace(pk="accepted", status="queued")):
            connections.__getitem__.return_value = connection
            accepted = self.call()
        self.assertEqual(accepted.status_code, 202)
        self.assertJSONEqual(accepted.content, {"id": "accepted", "status": "queued"})
        with patch("background_jobs.views.connections") as connections, \
                patch("background_jobs.views.enqueue", side_effect=DatabaseError("unavailable")):
            connections.__getitem__.return_value = connection
            uncertain = self.call()
        self.assertEqual(uncertain.status_code, 503)
        self.assertJSONEqual(uncertain.content, {"code": "job_acceptance_uncertain"})
