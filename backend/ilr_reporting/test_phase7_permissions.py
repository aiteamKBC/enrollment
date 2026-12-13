"""Server-side Phase 7 capability and activation gates."""
from types import SimpleNamespace
from unittest.mock import patch

import django
from django.test import RequestFactory, SimpleTestCase, override_settings

django.setup()

from .phase7_views import _gate


class Phase7PermissionTests(SimpleTestCase):
    def request(self, *, admin=False, permission=None):
        request = RequestFactory().get('/enrolment_api/ilr/management/')
        request.user = SimpleNamespace(is_superuser=False, is_authenticated=True,
            has_perm=lambda name: name == permission)
        request.login_account = SimpleNamespace(role='admin' if admin else 'staff')
        return request

    def test_disabled_normal_application_rejects_every_action(self):
        for action in ('view', 'generate', 'download'):
            self.assertEqual(_gate(self.request(admin=True), action).status_code, 503)

    @override_settings(ILR_PHASE7_BATCH_ENABLED=True, ILR_PHASE4B_PERSISTENCE_ENABLED=True)
    def test_batch_generation_and_download_require_distinct_server_permission(self):
        request = self.request()
        self.assertEqual(_gate(request, 'generate').status_code, 403)
        self.assertEqual(_gate(request, 'download').status_code, 403)
        generate_only = self.request(permission='programme_suitability.generate_ilr_batch')
        download_only = self.request(permission='programme_suitability.download_ilr_batch')
        self.assertIsNone(_gate(generate_only, 'generate'))
        self.assertEqual(_gate(generate_only, 'download').status_code, 403)
        self.assertIsNone(_gate(download_only, 'download'))
        self.assertEqual(_gate(download_only, 'generate').status_code, 403)
        self.assertIsNone(_gate(self.request(admin=True), 'generate'))
        with patch('ilr_reporting.phase7_views._capability', return_value=False):
            self.assertEqual(_gate(request, 'view').status_code, 403)
