"""Focused isolated reproductions of diagnostic loss, not a live-root-cause claim."""
from copy import deepcopy
from datetime import timedelta
import json
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.test import SimpleTestCase,TransactionTestCase,override_settings
from django.db import connection

from . import holds,invitations,graph_holds
from . import test_invitations as fixtures
from .test_occurrences import NOW
from .models import ProgressReview,MonthlyCoachingMeeting


@override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True,PERSONAL_CALENDAR_OUTLOOK_HOLDS_ENABLED=True,
    PERSONAL_CALENDAR_MANAGER_REVIEW_ENABLED=True,PERSONAL_CALENDAR_OUTLOOK_FINALISATION_ENABLED=True,
    PERSONAL_CALENDAR_OUTLOOK_INVITATIONS_ENABLED=True,DATABASE_ROUTERS=['learner_api.routers.EnrolmentRouter'])
class DiagnosticPersistenceTests(TransactionTestCase):
    databases={'default','enrolment'}
    person=fixtures.InvitationTests.person
    context=fixtures.InvitationTests.context
    build=fixtures.InvitationTests.build
    body=fixtures.InvitationTests.body
    reserve=fixtures.InvitationTests.reserve
    document=fixtures.InvitationTests.document
    authority=fixtures.InvitationTests.authority
    proposal=fixtures.InvitationTests.proposal
    stage=fixtures.InvitationTests.stage
    row=fixtures.InvitationTests.row
    ready_to_sign=fixtures.InvitationTests.ready_to_sign
    confirm=fixtures.InvitationTests.confirm
    sign=fixtures.InvitationTests.sign
    finish=fixtures.InvitationTests.finish
    setUp=fixtures.InvitationTests.setUp
    _fixture_teardown=fixtures.InvitationTests._fixture_teardown

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict['HOST']!='127.0.0.1' or not connection.settings_dict['NAME'].startswith('occurrence_suite_'):
            raise RuntimeError('Disposable PostgreSQL required.')
        from learner_api.models import OrganisationContact
        with connection.cursor() as cursor:
            cursor.execute('SELECT to_regclass(%s)',[connection.ops.quote_name(OrganisationContact._meta.db_table)])
            exists=cursor.fetchone()[0]
        if not exists:
            with connection.schema_editor() as editor:editor.create_model(OrganisationContact)

    def snapshot(self):
        # Exercise the real acceptance snapshot's independent ORM column read,
        # without connecting Graph or writing the historical acceptance ledger.
        from controlled_graph_live_case import ControlledAcceptance
        self.report={};self.save_report=lambda:None
        ControlledAcceptance.capture_worker_state(self)
        return self.report

    def test_pr_200_validation_failure_preserves_url_and_actionable_reason(self):
        row=self.ready_to_sign();self.confirm(row)
        target=next(op['identity'] for op in row.hold_operations if op.get('meetingType')=='progress')
        original=self.graph.batch;request_id=str(uuid4());deadline=row.expires_at;document_hash=row.document_hash
        def changed_etag(jobs):
            responses=original(jobs)
            for (op,stage),response in zip(jobs,responses):
                if op['identity']==target and stage=='teams_invite_conflicts':
                    for event in response['body']['value']:
                        if event.get('id')==op['eventId']:
                            event['@odata.etag']='"independently-updated"'
                            event['subject']='Unexpected externally changed subject'
                    response['headers']={'Request-Id':request_id,'Authorization':'Bearer PRIVATE-TEST-TOKEN'}
            return responses
        self.graph.batch=changed_etag
        initial_ids=set(self.graph.events);self.finish();row.refresh_from_db()
        failed=next(op for op in row.hold_operations if op['identity']==target)
        self.assertEqual(failed['stage'],'failed')
        detail=failed['lastFailure']
        self.assertEqual((detail['stage'],detail['httpStatus'],detail['reason']),
            ('teams_invite_conflicts',200,'event_identity_review'))
        self.assertEqual(detail['requestId'],request_id);self.assertFalse(detail['retryable'])
        self.assertFalse(detail['validationContext']['etagMatches'])
        self.assertIsNone(detail['graphErrorCode'])
        self.assertNotIn(failed['eventId'],{eid for eid,_ in self.graph.invitations})
        self.assertTrue(any(op['stage']=='attendees_synced' for op in row.hold_operations if op.get('meetingType')=='coaching'))
        stored=ProgressReview.objects.get(pk=failed['occurrenceId'])
        self.assertEqual(stored.teams_url,self.graph.events[failed['eventId']]['onlineMeeting']['joinUrl'])
        self.assertEqual(stored.sync_status,'attention_required')
        self.assertEqual(set(self.graph.events),initial_ids)
        self.assertEqual((row.status,row.expires_at,row.document_hash),('confirmed_internally',deadline,document_hash))
        snapshot=self.snapshot()
        current=next(v for v in snapshot['persistedMeetings'] if v['occurrenceId']==failed['occurrenceId'])
        self.assertTrue(current['hasDatabaseTeamsUrl']);self.assertTrue(current['databaseUrlMatchesOperation'])
        serialized=json.dumps(snapshot)
        self.assertNotIn('PRIVATE-TEST-TOKEN',serialized);self.assertNotIn('Synthetic Outlook Teams meeting blob',serialized)

    def test_retryable_pr_failure_survives_restart_and_recovers_without_duplicates(self):
        row=self.ready_to_sign();self.confirm(row)
        target=next(op['identity'] for op in row.hold_operations if op.get('meetingType')=='progress')
        request_id=str(uuid4());original=self.graph.batch;injected=False
        def throttle_one(jobs):
            nonlocal injected
            results=[]
            for op,stage in jobs:
                if op['identity']==target and stage=='teams_invite' and not injected:
                    injected=True;results.append({'status':429,'headers':{'Retry-After':'1','request-id':request_id},
                        'body':{'error':{'code':'TooManyRequests','message':'PRIVATE CONTENT MUST NOT BE STORED'}}})
                else:results.append(original([(op,stage)])[0])
            return results
        self.graph.batch=throttle_one
        ids=set(self.graph.events);deadline=row.expires_at;self.finish();row.refresh_from_db()
        op=next(v for v in row.hold_operations if v['identity']==target)
        detail=deepcopy(op['lastFailure'])
        self.assertEqual((detail['stage'],detail['httpStatus'],detail['graphErrorCode']),('teams_invite',429,'TooManyRequests'))
        self.assertTrue(detail['retryable']);self.assertFalse(detail['terminal'])
        self.assertEqual(detail['requestId'],request_id)
        self.assertNotIn('PRIVATE CONTENT',json.dumps(row.hold_operations))
        self.graph.batch=original
        # Existing retry path does a fresh exact read; successful MCMs/PRs are
        # never submitted again, and the previous failure remains durable.
        with patch('django.utils.timezone.now',return_value=NOW+timedelta(seconds=2)):self.finish()
        row.refresh_from_db();op=next(v for v in row.hold_operations if v['identity']==target)
        self.assertEqual(op['lastFailure'],detail)
        self.assertEqual(op['lastAttempt']['resultingStage'],'attendees_synced')
        self.assertEqual(invitations.diagnostic(row)['state'],'attendees_synced')
        self.assertEqual(set(self.graph.events),ids);self.assertEqual(row.expires_at,deadline)
        counts={eid:sum(v[0]==eid for v in self.graph.invitations) for eid in ids}
        self.assertTrue(all(value==1 for value in counts.values()))
        saved=ProgressReview.objects.get(pk=op['occurrenceId'])
        self.assertEqual(saved.teams_url,op['teamsUrl'])

    def test_pending_join_url_distinguishes_http_200_from_local_retry_status(self):
        row=self.ready_to_sign();self.confirm(row);self.graph.join_pending=True
        self.finish();row.refresh_from_db()
        pending=next(op for op in row.hold_operations if op.get('meetingType')=='progress')
        detail=pending['lastFailure']
        self.assertEqual((detail['httpStatus'],detail['effectiveStatus'],detail['reason']),
            (200,503,'teams_join_url_pending'))
        self.assertTrue(detail['retryable']);self.assertFalse(self.graph.invitations)
        self.assertFalse(any(ProgressReview.objects.values_list('teams_url',flat=True)))
        for op in row.hold_operations:
            self.graph.events[op['eventId']]['onlineMeeting']={'joinUrl':'https://teams.microsoft.com/l/meetup-join/'+op['identity']}
        with patch('django.utils.timezone.now',return_value=NOW+timedelta(seconds=61)):self.finish()
        row.refresh_from_db();self.assertEqual(invitations.diagnostic(row)['state'],'attendees_synced')
        self.assertEqual(len({eid for eid,_ in self.graph.invitations}),len(self.graph.events))
        self.assertTrue(all(v['databaseUrlMatchesOperation'] for v in self.snapshot()['persistedMeetings']))


@override_settings(PERSONAL_CALENDAR_OUTLOOK_WRITES_ENABLED=True)
class DiagnosticTransportTests(SimpleTestCase):
    def test_missing_etags_are_not_reported_as_matching(self):
        from .integration_diagnostics import record_failure
        op={'eventId':'own','stage':'failed','nextAttemptAt':NOW.isoformat()}
        record_failure(op,'teams_invite_conflicts',{'status':200,'body':{'value':[{'id':'own'}]}},
            NOW,'event_identity_review',False,effective_status=200)
        self.assertIsNone(op['lastFailure']['validationContext']['etagMatches'])

    def test_subrequest_request_id_precedence_and_outer_fallback(self):
        outer,inner=str(uuid4()),str(uuid4())
        def transport(url,**kwargs):
            return SimpleNamespace(status_code=200,headers={'Request-Id':outer},json=lambda:{'responses':[
                {'id':'0','status':429,'headers':{'request-id':inner},'body':{'error':{'code':'TooManyRequests','message':'PRIVATE'}}},
                {'id':'1','status':200,'body':{}}]})
        client=SimpleNamespace(config={'base':'https://graph.microsoft.com/v1.0'},token=lambda:'synthetic')
        op={'mailbox':'synthetic@example.invalid','eventId':'own','start':NOW.isoformat(),'end':(NOW+timedelta(minutes=50)).isoformat()}
        values=graph_holds.HoldClient(client=client,transport=transport).batch([(op,'own_availability')]*2)
        self.assertEqual(values[0]['graphDiagnostics']['requestId'],inner)
        self.assertEqual(values[1]['graphDiagnostics']['requestId'],outer)
        self.assertEqual(values[0]['graphDiagnostics']['graphErrorCode'],'TooManyRequests')
        self.assertNotIn('PRIVATE',json.dumps([v['graphDiagnostics'] for v in values]))

    def test_outer_rejection_retains_safe_graph_error_without_raw_message(self):
        identity=str(uuid4())
        def transport(url,**kwargs):
            return SimpleNamespace(status_code=403,headers={'request-id':identity},json=lambda:{
                'error':{'code':'ErrorAccessDenied','message':'PRIVATE Bearer SECRET','innerError':{'request-id':identity}}})
        client=SimpleNamespace(config={'base':'https://graph.microsoft.com/v1.0'},token=lambda:'synthetic')
        op={'mailbox':'synthetic@example.invalid','eventId':'own','start':NOW.isoformat(),'end':(NOW+timedelta(minutes=50)).isoformat()}
        result=graph_holds.HoldClient(client=client,transport=transport).batch([(op,'own_availability')])[0]
        self.assertEqual(result['status'],403)
        self.assertEqual(result['graphDiagnostics']['graphErrorCode'],'ErrorAccessDenied')
        self.assertEqual(result['graphDiagnostics']['requestId'],identity)
        self.assertNotIn('SECRET',json.dumps(result))
