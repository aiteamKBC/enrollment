"""Database-free contract and permission checks; persistence stays disabled."""
import json
import os
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'ilr_reporting.test_settings')

import django  # noqa: E402

django.setup()

from django.test import RequestFactory, override_settings  # noqa: E402

from .template_views import capability, programme_template, programme_template_publish  # noqa: E402


class TemplateContractTests(unittest.TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.programme_id = uuid.uuid4()

    def test_distinct_view_edit_publish_permissions(self):
        request = self.factory.get('/')
        request.login_account = SimpleNamespace(role='staff', pk=1)
        self.assertTrue(capability(request, 'view'))
        self.assertTrue(capability(request, 'edit'))
        self.assertFalse(capability(request, 'publish'))
        request.login_account = SimpleNamespace(role='admin', pk=2)
        self.assertTrue(capability(request, 'publish'))
        request.login_account = SimpleNamespace(role='learner', pk=3)
        self.assertFalse(capability(request, 'view'))

    @patch('enrolment_api.auth.auth_required', return_value=False)
    @patch('ilr_reporting.template_views.load_template')
    @override_settings(ILR_TEMPLATE_PERSISTENCE_ENABLED=False)
    def test_default_gate_never_queries_a_database(self, load, _auth):
        request = self.factory.get('/?year=2026-27')
        request.login_account = SimpleNamespace(role='staff', pk=1)
        response = programme_template(request, self.programme_id)
        self.assertEqual(response.status_code, 503)
        load.assert_not_called()

    @patch('enrolment_api.auth.auth_required', return_value=False)
    @patch('ilr_reporting.template_views.publish_template')
    @override_settings(ILR_TEMPLATE_PERSISTENCE_ENABLED=True)
    def test_staff_cannot_publish_even_if_route_enabled(self, publish, _auth):
        request = self.factory.post('/?year=2026-27', data=json.dumps({}), content_type='application/json')
        request._dont_enforce_csrf_checks = True
        request.login_account = SimpleNamespace(role='staff', pk=1)
        self.assertEqual(programme_template_publish(request, self.programme_id).status_code, 403)
        publish.assert_not_called()
