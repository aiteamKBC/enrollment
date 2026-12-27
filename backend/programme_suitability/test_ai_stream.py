"""The streamed text comes from provider chunks; incomplete output stays unsaved."""
from types import SimpleNamespace
from unittest.mock import patch
import inspect
import json

from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings

from .ai_stream import collect, field_prefix
from .models import SuitabilityRplReport
from . import rpl_report


class FakeStream:
    def __init__(self, pieces, finish='stop'):
        self.pieces = pieces
        self.finish = finish
        self.closed = False

    def __iter__(self):
        for index, text in enumerate(self.pieces):
            yield SimpleNamespace(choices=[SimpleNamespace(
                delta=SimpleNamespace(content=text),
                finish_reason=self.finish if index == len(self.pieces) - 1 else None)], usage=None)

    def close(self):
        self.closed = True


class StreamParsingTests(SimpleTestCase):
    def test_rpl_stream_accepts_authoritatively_mapped_code(self):
        report = SimpleNamespace(relevant_prior_learning=False, reduction_justified=False)
        payload = {'cvEvidence': {'preliminary': False}, 'trainingPlan': {'modules': [
            {'title': 'Planning', 'authoritativeKsbMappings': [{'code': 'K1'}]},
        ]}}
        content = json.dumps({'justification': 'The available evidence does not establish K1 for the planning module. The full plan remains appropriate.'})
        result = rpl_report._stream_result(report, 'rpl', payload, 'synthetic-model', content, 'stop', None)
        self.assertIn('K1', result['justification'])

    @override_settings(SUITABILITY_RPL_AI_ENABLED=True, SUITABILITY_RPL_AI_API_KEY='synthetic-test-key',
                       OPENAI_MODEL='gpt-6.2-sol')
    def test_all_three_operations_request_provider_streaming(self):
        report = SimpleNamespace(relevant_prior_learning=False, reduction_justified=False)
        with patch('openai.OpenAI') as client, \
             patch.object(rpl_report, '_ai_input', return_value={}), \
             patch.object(rpl_report, '_rpl_analysis_payload', return_value={}):
            for operation in ('suitability', 'rpl', 'rpl-analysis'):
                with self.subTest(operation=operation):
                    if operation == 'rpl-analysis':
                        rpl_report.generate_rpl_evidence_analysis(report, stream=True)
                    else:
                        rpl_report.generate_ai_justification(report, operation, stream=True)
                    self.assertTrue(client.return_value.chat.completions.create.call_args.kwargs['stream'])
                    self.assertEqual(client.return_value.chat.completions.create.call_args.kwargs['stream_options'],
                                     {'include_usage': True})
                    self.assertEqual(client.return_value.chat.completions.create.call_args.kwargs['model'], 'gpt-6.2-sol')
                    self.assertEqual(client.return_value.chat.completions.create.call_args.kwargs['max_completion_tokens'], 4096)

    def test_field_prefix_decodes_split_json_escapes(self):
        self.assertEqual(field_prefix('{"justification":"First\\nsec', 'justification'), ('First\nsec', False))
        self.assertEqual(field_prefix('{"justification":"First\\u20', 'justification'), ('First', False))

    def test_actual_provider_chunks_arrive_before_completion(self):
        provider = FakeStream(['{"justification":"First ', 'sentence. Second ', 'sentence."}'])
        reader = collect(provider, 'justification')
        self.assertEqual(next(reader), 'First ')
        self.assertEqual(next(reader), 'sentence. Second ')
        self.assertEqual(next(reader), 'sentence.')
        with self.assertRaises(StopIteration) as done:
            next(reader)
        self.assertEqual(done.exception.value[1], 'stop')
        self.assertTrue(provider.closed)

    def test_cancel_closes_provider_and_private_cv_is_not_streamed(self):
        provider = FakeStream(['{"reasoning":"A verified sentence. ', 'Another sentence."}'])
        reader = collect(provider, 'reasoning')
        self.assertEqual(next(reader), 'A verified sentence. ')
        reader.close()
        self.assertTrue(provider.closed)
        private = FakeStream(['{"reasoning":"Copied confidential sentence. ', 'Other conclusion."}'])
        self.assertEqual(list(collect(private, 'reasoning', private_text='Copied confidential sentence.')), [])

    def test_long_provider_output_is_bounded_and_closed(self):
        provider = FakeStream(['{"justification":"' + 'x' * 100_001 + '"}'])
        with self.assertRaisesRegex(ValueError, 'safe streaming limit'):
            list(collect(provider, 'justification'))
        self.assertTrue(provider.closed)

    def test_provider_timeout_closes_stream(self):
        provider = FakeStream(['{"justification":"Delayed."}'])
        with patch('programme_suitability.ai_stream.time.monotonic', side_effect=[0, 121]):
            with self.assertRaisesRegex(TimeoutError, 'two-minute'):
                list(collect(provider, 'justification'))
        self.assertTrue(provider.closed)


class StreamEndpointTests(TestCase):
    def setUp(self):
        self.report = SuitabilityRplReport.objects.create(
            learner_kind='commercial', learner_id=7701, context_key='x' * 64,
            report_reference='RPL-7701-TEST', revision=2,
            suitability_outcome='suitable', suitability_justification='Previously approved narrative.',
            source_snapshot={'trainingPlan': {'plannedHours': '100', 'modules': []}},
            source_versions={}, source_snapshot_hash='snapshot-test')
        self.request = RequestFactory().post('/ai/stream/suitability/', data='{}', content_type='application/json')
        self.request.login_account = SimpleNamespace(id=9, display_name='Synthetic Assessor')

    def response(self, provider, draft_type='suitability', payload=None):
        with patch.object(rpl_report, '_learner', return_value=SimpleNamespace(pk=7701)), \
             patch.object(rpl_report, '_programme_assessment', return_value=None), \
             patch.object(rpl_report, '_context', return_value={'key': 'x' * 64}), \
             patch.object(rpl_report, '_reports_for_context', return_value=SuitabilityRplReport.objects.filter(pk=self.report.pk)), \
             patch.object(rpl_report, 'generate_ai_justification', return_value=(provider, payload or {}, 'synthetic-model')):
            return inspect.unwrap(rpl_report.suitability_rpl_ai_stream)(
                self.request, 'commercial', 7701, draft_type)

    def test_rpl_stream_accepts_occupational_terms_but_rejects_internal_commentary(self):
        self.report.relevant_prior_learning = False
        self.report.reduction_justified = False
        self.report.save(update_fields=['relevant_prior_learning', 'reduction_justified'])
        payload = {'cvEvidence': {'preliminary': False}, 'trainingPlan': {'modules': []}}

        rejected = FakeStream(['{"justification":"The reductions array confirms the decision."}'])
        rejected_events = b''.join(self.response(rejected, 'rpl', payload).streaming_content).decode()
        self.assertIn('event: error', rejected_events)
        self.assertNotIn('event: complete', rejected_events)
        self.report.refresh_from_db()
        self.assertEqual(self.report.revision, 2)
        self.assertFalse(self.report.rpl_justification)

        narrative = ('The learner used AI to improve the marketing workflow. '
                     'The available evidence does not substantiate a module-specific training reduction.')
        accepted = FakeStream([json.dumps({'justification': narrative})])
        accepted_events = b''.join(self.response(accepted, 'rpl', payload).streaming_content).decode()
        self.assertIn('event: complete', accepted_events)
        self.assertNotIn('event: error', accepted_events)
        self.report.refresh_from_db()
        self.assertEqual(self.report.rpl_justification, narrative)
        self.assertEqual(self.report.revision, 3)

    def test_http_stream_commits_only_after_complete_validated_provider_response(self):
        provider = FakeStream(['{"justification":"The learner has relevant ',
                               'experience for this programme."}'])
        response = self.response(provider)
        self.assertEqual(response['Content-Type'].split(';')[0], 'text/event-stream')
        events = b''.join(response.streaming_content).decode()
        self.assertIn('event: delta', events)
        self.assertIn('event: complete', events)
        self.assertLess(events.index('event: delta'), events.index('event: complete'))
        self.report.refresh_from_db()
        self.assertEqual(self.report.suitability_justification, 'The learner has relevant experience for this programme.')
        self.assertEqual(self.report.suitability_outcome, 'not_assessed')
        self.assertIsNone(self.report.suitability_reviewed_at)
        self.assertTrue(provider.closed)

    def test_large_frozen_evidence_does_not_fill_completion_event(self):
        self.report.source_snapshot = {'trainingPlan': {'plannedHours': '100', 'modules': []},
                                       'evidence': 'x' * 490_000}
        self.report.save(update_fields=['source_snapshot'])
        provider = FakeStream(['{"justification":"Concise evidence-based conclusion."}'])
        events = b''.join(self.response(provider).streaming_content).decode()
        complete = events.split('event: complete\ndata: ', 1)[1].split('\n\n', 1)[0]
        patch = json.loads(complete)['reportPatch']
        self.assertLess(len(complete), 10_000)
        self.assertNotIn('sourceSnapshot', patch)
        self.assertEqual(patch['revision'], 3)
        self.assertEqual(patch['suitabilityJustification'], 'Concise evidence-based conclusion.')
        self.report.refresh_from_db()
        self.assertEqual(len(self.report.source_snapshot['evidence']), 490_000)

    def test_partial_or_cancelled_http_stream_never_updates_report(self):
        incomplete = FakeStream(['{"justification":"Partial draft'], finish='length')
        events = b''.join(self.response(incomplete).streaming_content).decode()
        self.assertIn('event: error', events)
        self.assertNotIn('event: complete', events)
        self.report.refresh_from_db()
        self.assertEqual(self.report.revision, 2)
        self.assertEqual(self.report.suitability_outcome, 'suitable')
        self.assertEqual(self.report.suitability_justification, 'Previously approved narrative.')
