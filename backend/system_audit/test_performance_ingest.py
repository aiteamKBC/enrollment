import json
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from django.test import RequestFactory, SimpleTestCase, override_settings
from django.http import JsonResponse
from django.urls import resolve

from .performance import performance_record


class PerformanceIngestTests(SimpleTestCase):
    def test_request_metrics_keep_correlation_without_row_or_account_identifiers(self):
        from config.observability import RequestObservabilityMiddleware, request_id_context

        request = RequestFactory().get('/enrolment_api/extended-ilr/apprenticeship/41/', HTTP_X_REQUEST_ID='caller@example.invalid')
        request.resolver_match = resolve(request.path)
        request.login_account = SimpleNamespace(id=71, subject_type='staff')
        request.coach_staff = SimpleNamespace(id=72)
        with patch('config.observability.metric_event') as record:
            response = RequestObservabilityMiddleware(lambda _: JsonResponse({}))(request)
        self.assertEqual(str(uuid.UUID(response['X-Request-ID'])), response['X-Request-ID'])
        self.assertEqual(request_id_context.get(), '')
        fields = record.call_args.kwargs
        self.assertEqual(fields['path'], request.resolver_match.route)
        self.assertNotIn('/41/', fields['path'])
        self.assertNotIn('account_id', fields)
        self.assertNotIn('coach_id', fields)

    @override_settings(PERFORMANCE_DIAGNOSTICS=True, PERFORMANCE_DIAGNOSTIC_ACCOUNT_IDS={'1'})
    def test_enrolment_route_rejects_unapproved_accounts_and_large_samples(self):
        path = '/curriculum_api/performance/record/'
        self.assertIs(resolve(path).func, performance_record)
        request = RequestFactory().post(path, data='{}', content_type='application/json')
        request.login_account = SimpleNamespace(pk=2, is_active=True)
        self.assertEqual(performance_record(request).status_code, 403)
        request = RequestFactory().post(path, data=' ' * 65_537, content_type='application/json')
        request.login_account = SimpleNamespace(pk=1, is_active=True)
        self.assertEqual(performance_record(request).status_code, 413)

    @override_settings(PERFORMANCE_DIAGNOSTICS=True, PERFORMANCE_DIAGNOSTIC_ACCOUNT_IDS={'1'})
    def test_ingest_stores_route_patterns_and_generated_ids_only(self):
        path = '/curriculum_api/performance/record/'
        route = '/enrolment_api/extended-ilr/<str:kind>/<int:learner_id>/'
        payload = {'path': '/known', 'pageReadyMs': 42, 'runId': 'synthetic@example.invalid',
                   'requests': [{'path': '/enrolment_api/extended-ilr/apprenticeship/41/?private=yes',
                                 'requestId': 'synthetic@example.invalid', 'status': 200, 'durationMs': 8}]}
        request = RequestFactory().post(path, json.dumps(payload), content_type='application/json')
        request.login_account = SimpleNamespace(pk=1, role='staff', subject_type='staff', is_active=True)
        page = {'known': True, 'workspace': 'enrolment', 'routePattern': '/known', 'pageKey': 'known', 'pageLabel': 'Known'}
        with (
            patch('system_audit.performance.pages.resolve', return_value=page),
            patch('system_audit.performance.PerformanceSample.objects.create') as create,
            patch('system_audit.performance.purge_expired_performance_samples'),
        ):
            self.assertEqual(performance_record(request).status_code, 200)
        self.assertEqual(create.call_args.kwargs['run_id'], '')
        self.assertEqual(create.call_args.kwargs['request_details'],
                         [{'method': 'GET', 'path': route, 'status': 200, 'durationMs': 8}])
