"""Administrator-only ILR management and batch capabilities."""
from types import SimpleNamespace

import django
from django.test import RequestFactory, SimpleTestCase, override_settings

django.setup()

from .phase7_views import _gate


class Phase7PermissionTests(SimpleTestCase):
    def request(self, *, admin=False, permission=None):
        request = RequestFactory().get('/enrolment_api/ilr/management/')
        request.user = SimpleNamespace(is_superuser=False, is_authenticated=True, is_active=True,
            has_perm=lambda name: name == permission)
        request.login_account = SimpleNamespace(role='admin' if admin else 'staff', is_active=True)
        return request

    @override_settings(ILR_PHASE7_BATCH_ENABLED=False, ILR_PHASE4B_PERSISTENCE_ENABLED=False)
    def test_administrator_view_does_not_depend_on_batch_rollout_settings(self):
        self.assertIsNone(_gate(self.request(admin=True), 'view'))

    def test_non_administrator_permissions_do_not_expand_ilr_access(self):
        request = self.request()
        self.assertEqual(_gate(request, 'view').status_code, 403)
        self.assertEqual(_gate(request, 'generate').status_code, 403)
        self.assertEqual(_gate(request, 'download').status_code, 403)
        generate_only = self.request(permission='programme_suitability.generate_ilr_batch')
        download_only = self.request(permission='programme_suitability.download_ilr_batch')
        self.assertEqual(_gate(generate_only, 'generate').status_code, 403)
        self.assertEqual(_gate(download_only, 'download').status_code, 403)
        self.assertIsNone(_gate(self.request(admin=True), 'generate'))
        self.assertIsNone(_gate(self.request(admin=True), 'download'))
