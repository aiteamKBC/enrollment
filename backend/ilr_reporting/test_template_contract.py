"""Database-free template permission checks."""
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

from .template_views import _gate, capability  # noqa: E402


class TemplateContractTests(unittest.TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.programme_id = uuid.uuid4()

    def test_administrator_template_access_does_not_expand_to_staff(self):
        request = self.factory.get('/')
        request.login_account = SimpleNamespace(role='staff', pk=1, is_active=True)
        self.assertFalse(capability(request, 'view'))
        self.assertFalse(capability(request, 'edit'))
        self.assertFalse(capability(request, 'publish'))
        request.login_account = SimpleNamespace(role='admin', pk=2, is_active=True)
        self.assertTrue(capability(request, 'view'))
        self.assertTrue(capability(request, 'edit'))
        self.assertTrue(capability(request, 'publish'))
        request.login_account = SimpleNamespace(role='learner', pk=3, is_active=True)
        self.assertFalse(capability(request, 'view'))

    @override_settings(ILR_TEMPLATE_PERSISTENCE_ENABLED=False)
    def test_authorized_template_view_ignores_retired_rollout_setting(self):
        request = self.factory.get('/?year=2026-27')
        request.login_account = SimpleNamespace(role='admin', pk=1, is_active=True)
        self.assertIsNone(_gate(request, 'view'))

    def test_staff_cannot_publish(self):
        request = self.factory.post('/?year=2026-27', data=json.dumps({}), content_type='application/json')
        request.login_account = SimpleNamespace(role='staff', pk=1, is_active=True)
        self.assertEqual(_gate(request, 'publish').status_code, 403)
