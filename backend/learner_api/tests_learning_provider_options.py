"""Database-free coverage for the bounded provider picker response modes."""
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import RequestFactory, SimpleTestCase

from .employers import organisations


class LearningProviderOptionTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.staff = patch("login.permissions.authenticate_request", return_value=SimpleNamespace(role="staff"))
        self.staff.start()
        self.addCleanup(self.staff.stop)

    def test_default_lookup_returns_only_the_selected_provider(self):
        providers = MagicMock()
        providers.filter.return_value.values.return_value.first.return_value = {
            "id": 12, "name": "Kent Business College", "ukprn": "12345678", "is_default": True,
        }
        with patch("learner_api.learning_providers.eligible_providers", return_value=providers):
            response = organisations(self.factory.get("/learner_api/organisations/", {"providerView": "default"}))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content), {"provider": {
            "id": "12", "name": "Kent Business College", "ukprn": "12345678", "isDefault": True,
        }})
        providers.filter.assert_called_once_with(is_default=True)
        providers.filter.return_value.values.assert_called_once_with("id", "name", "ukprn", "is_default")

    def test_eligible_lookup_searches_orders_and_slices_before_reading_rows(self):
        providers = MagicMock()
        filtered = providers.filter.return_value
        ordered = filtered.order_by.return_value
        ordered.count.return_value = 23
        ordered.values.return_value.__getitem__.return_value = [{
            "id": 13, "name": "Example Provider", "ukprn": None, "is_default": False,
        }]
        with patch("learner_api.learning_providers.eligible_providers", return_value=providers):
            response = organisations(self.factory.get("/learner_api/organisations/", {
                "providerView": "eligible", "search": " Example ", "page": "2",
            }))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content), {
            "count": 23, "page": 2, "pageSize": 10,
            "results": [{"id": "13", "name": "Example Provider", "ukprn": "", "isDefault": False}],
        })
        providers.filter.assert_called_once_with(name__icontains="Example")
        filtered.order_by.assert_called_once_with("name", "pk")
        ordered.values.return_value.__getitem__.assert_called_once_with(slice(10, 20))

    def test_provider_options_keep_the_staff_permission_gate(self):
        with patch("login.permissions.authenticate_request", return_value=SimpleNamespace(role="learner")):
            response = organisations(self.factory.get("/learner_api/organisations/", {"providerView": "eligible"}))
        self.assertEqual(response.status_code, 403)
