"""Inspect bytes serialized by requests from the real production batch builder."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4,uuid5,UUID
import json

import requests
from django.test import SimpleTestCase,override_settings

from . import graph_holds


class CaptureAdapter(requests.adapters.BaseAdapter):
    def __init__(self):self.payloads=[];self.outer_status=200;self.inner_status=200;self.http_statuses=[]

    def send(self,request,**kwargs):
        self.payloads.append(json.loads(request.body))
        self.http_statuses.append(self.outer_status)
        response=requests.Response();response.status_code=self.outer_status;response.request=request
        body=({'error':{'code':'SyntheticMalformedBatch'}} if self.outer_status!=200 else
            {'responses':[{'id':r['id'],'status':self.inner_status} for r in reversed(self.payloads[-1]['requests'])]})
        response._content=json.dumps(body).encode()
        return response

    def close(self):pass


@override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True,
    PERSONAL_CALENDAR_OUTLOOK_HOLDS_ENABLED=True,PERSONAL_CALENDAR_OUTLOOK_WRITES_ENABLED=True,
    PERSONAL_CALENDAR_OUTLOOK_FINALISATION_ENABLED=True,PERSONAL_CALENDAR_OUTLOOK_INVITATIONS_ENABLED=True)
class ProductionBatchPayloadTests(SimpleTestCase):
    def setUp(self):
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('Offline batch payload test')))
        self.enterContext(patch('socket.socket.connect_ex',side_effect=AssertionError('Offline batch payload test')))
        session=requests.Session();session.trust_env=False
        self.addCleanup(session.close)
        self.adapter=CaptureAdapter();session.mount('https://',self.adapter)
        client=SimpleNamespace(config={'base':'https://graph.microsoft.com/v1.0'},token=lambda:'synthetic')
        self.writer=graph_holds.HoldClient(client=client,transport=session.post)
        identity=str(uuid4())
        self.op={'identity':identity,'meetingType':'coaching','mailbox':'organizer@example.invalid','eventId':'exact+/immutable=id',
            'start':'2030-02-01T11:00:00+00:00','end':'2030-02-01T11:50:00+00:00',
            'etag':'W/"exact-etag"','finalSubject':'Synthetic signed meeting',
            'finalStamp':'a'*64,'finalTransactionId':str(uuid5(UUID(identity),'final:'+'a'*64)),
            'attendees':['learner@example.invalid','manager@example.invalid']}

    def test_serialized_temporary_subjects_use_actual_meeting_type_for_every_programme(self):
        subjects={'coaching':'Temporary — Monthly Coaching Meeting','progress':'Temporary — Progress Review'}
        for programme in ('ME_L4','MM_L6','APM_L4','PCP_L6'):
            for meeting_type,subject in subjects.items():
                with self.subTest(programme=programme,meeting_type=meeting_type):
                    op={**self.op,'programmeId':programme,'meetingType':meeting_type,'learnerName':'Private synthetic name'}
                    before=deepcopy(op)
                    self.writer.batch([(op,'create')])
                    sent=self.adapter.payloads[-1]['requests'][0]
                    self.assertEqual(sent['body'],{
                        'subject':subject,'showAs':'busy','attendees':[],
                        'isOnlineMeeting':False,'isReminderOn':False,
                        'transactionId':op['identity'],
                        'singleValueExtendedProperties':[{'id':graph_holds.PROPERTY,'value':op['identity']}],
                        'start':{'dateTime':op['start'],'timeZone':'UTC'},
                        'end':{'dateTime':op['end'],'timeZone':'UTC'},
                    })
                    self.assertEqual(sent['headers']['Content-Type'],'application/json')
                    self.assertEqual(sent['headers']['Prefer'],'IdType="ImmutableId"')
                    self.assertEqual(op,before)

    def test_final_subjects_still_replace_temporary_titles_on_the_same_event(self):
        for meeting_type,title in (('coaching','Monthly Coaching Meeting'),('progress','Progress Review')):
            op={**self.op,'meetingType':meeting_type,'finalSubject':title+' | Learner 5001'}
            self.writer.batch([(op,'final_promote'),(op,'final_create')])
            promoted,recreated=self.adapter.payloads[-1]['requests']
            self.assertEqual(promoted['headers']['If-Match'],op['etag'])
            self.assertEqual(promoted['url'],graph_holds.path(op)+'/exact%2B%2Fimmutable%3Did')
            for sent in (promoted,recreated):
                self.assertEqual(sent['body']['subject'],op['finalSubject'])
                self.assertNotIn('Temporary',sent['body']['subject'])
                self.assertEqual(sent['body']['showAs'],'busy')

    def test_unknown_meeting_type_is_never_guessed_or_transmitted(self):
        for meeting_type in ('',None,'unrelated'):
            with self.subTest(meeting_type=meeting_type),self.assertRaises(KeyError):
                self.writer.batch([({**self.op,'meetingType':meeting_type},'create')])
        self.assertEqual(self.adapter.payloads,[])

    def test_all_production_stages_preserve_requests_in_serialized_batch(self):
        stages=('discover','create','verify','delete_verify','delete','own_availability',
            'final_verify','final_discover','final_conflicts','final_create','final_promote',
            'teams_calendar','teams_verify','teams_conflicts','teams_invite_conflicts','teams_enable','teams_invite')
        original=deepcopy(self.op)
        expected=[graph_holds.request(self.op,stage) for stage in stages]
        results=self.writer.batch([(self.op,stage) for stage in stages])
        self.assertEqual([v['status'] for v in results],[200]*len(stages))
        serialized=self.adapter.payloads[0]['requests']
        self.assertEqual(len(serialized),len(stages))
        for index,(stage,wire,built) in enumerate(zip(stages,serialized,expected)):
            with self.subTest(stage=stage):
                self.assertEqual(wire['id'],str(index))
                self.assertEqual(wire['headers']['Prefer'],'IdType="ImmutableId"')
                if 'body' in built:
                    self.assertEqual(wire['headers']['Content-Type'],'application/json')
                else:self.assertNotIn('Content-Type',wire['headers'])
                self.assertEqual({key:value for key,value in wire['headers'].items() if key!='Content-Type'},built['headers'])
                self.assertEqual({key:value for key,value in wire.items() if key not in ('id','headers')},
                    {key:value for key,value in built.items() if key!='headers'})
                if built['method'] in ('PATCH','DELETE'):self.assertEqual(wire['headers']['If-Match'],self.op['etag'])
        self.assertEqual(self.op,original)

    def test_empty_json_body_still_gets_content_type_and_preserves_extra_headers(self):
        built={'method':'POST','url':'/users/synthetic/events','headers':{
            'Prefer':'IdType="ImmutableId"','If-Match':self.op['etag'],'X-Synthetic':'retained'},'body':{}}
        before=deepcopy(built)
        with patch.object(graph_holds,'request',return_value=built):self.writer.batch([(self.op,'create')])
        sent=self.adapter.payloads[0]['requests'][0]
        self.assertEqual(sent['body'],{})
        self.assertEqual(sent['headers'],{**before['headers'],'Content-Type':'application/json'})
        self.assertEqual(built,before)

    def test_outer_malformed_batch_and_inner_failures_are_distinct_http_responses(self):
        self.adapter.outer_status=400
        self.assertEqual(self.writer.batch([(self.op,'create')])[0]['status'],400)
        self.adapter.outer_status=200;self.adapter.inner_status=400
        self.assertEqual(self.writer.batch([(self.op,'create')])[0]['status'],400)
        # Both are reported to the saga as failures; the Graph HTTP envelope,
        # not the per-job fallback status, establishes which layer rejected it.
        self.assertEqual(len(self.adapter.payloads),2)
        self.assertEqual(self.adapter.http_statuses,[400,200])

    def test_production_acknowledgements_use_followup_property_filtered_gets(self):
        from datetime import datetime,timezone
        from urllib.parse import parse_qs,urlsplit
        from . import holds,finalisation
        now=datetime(2030,1,1,tzinfo=timezone.utc)
        for stage in ('create','final_create'):
            with self.subTest(stage=stage):
                op={**deepcopy(self.op),'stage':stage,'attempts':0}
                response={'status':201,'body':{'id':'returned-immutable-id'}}
                if stage=='create':holds.apply(op,response,False,now)
                else:finalisation.apply(op,response,now)
                self.assertEqual(op['eventId'],'returned-immutable-id')
                self.assertEqual(op['stage'],'verify' if stage=='create' else 'final_verify')
                query=parse_qs(urlsplit(graph_holds.request(op,op['stage'])['url']).query)
                self.assertIn("$filter=id eq '",query['$expand'][0])
                self.assertIn(graph_holds.PROPERTY,query['$expand'][0])
