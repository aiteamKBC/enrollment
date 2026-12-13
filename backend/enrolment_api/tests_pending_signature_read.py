"""Read-only report notification regression; no database or live services."""
from types import SimpleNamespace
from unittest.mock import patch
from django.test import SimpleTestCase
from enrolment_api import pending_signatures as api


class ReportNotificationReadTests(SimpleTestCase):
    def test_issued_report_loads_its_artifact_without_name_error(self):
        issue = SimpleNamespace(pk='synthetic-report', issued_at=None)
        status = {'signingEnabled': True, 'signatures': {'learner': {'signed': False}},
                  'reportRevision': 1, 'reportVersion': 1}
        with patch.object(api, 'current_sources', return_value={}), \
             patch.object(api.revisions, 'ready', return_value=False), \
             patch.object(api.service, 'ready', return_value=False), \
             patch.object(api.IssuedTemplate.objects, 'filter') as issues, \
             patch.object(api.RenderHistory.objects, 'filter') as artifacts, \
             patch('programme_suitability.rpl_report._signature_status', return_value=status):
            issues.return_value.order_by.return_value = [issue]
            artifact = artifacts.return_value.first.return_value
            result = api.pending_for(41)
        artifacts.assert_called_once_with(issue=issue, payload__kind='suitability-rpl-issued-pdf-v1')
        self.assertIsNotNone(artifact)
        self.assertEqual(result['count'], 1)
        self.assertEqual(result['results'][0]['documentId'], 'synthetic-report')
