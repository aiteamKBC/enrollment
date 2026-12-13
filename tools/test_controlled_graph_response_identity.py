"""Focused response-contract correction: 201 candidate, then strict filtered GET."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
import unittest

from controlled_graph_guard import Guard,OfflineWire,SafetyViolation,ORGANIZER,PROPERTY_EXPAND,BASE


class ResponseIdentityTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('Offline only')))
        self.folder=self.enterContext(TemporaryDirectory());self.now=datetime(2030,1,1,tzinfo=timezone.utc)
        self.wire=OfflineWire();self.guard=Guard(Path(self.folder)/'ledger.json',wire=self.wire,now=lambda:self.now)

    def operation(self,offset=0):
        start=self.now+timedelta(days=5,hours=offset)
        return self.guard.register(str(uuid4()),'MCM',start.isoformat(),(start+timedelta(minutes=50)).isoformat())

    def event(self,op):
        value=deepcopy(self.guard.request('create',op)['body'])
        value.update(id='candidate-'+op,organizer={'emailAddress':{'address':ORGANIZER}},
            isCancelled=False,isAllDay=False,recurrence=None,type='singleInstance',onlineMeeting=None)
        value['@odata.etag']='"exact"';return value

    def send(self,request,status,body):
        self.wire.responses.append({'status':status,'body':deepcopy(body)})
        return self.guard.send(request)

    def test_201_without_extended_properties_requires_filtered_full_get_before_delete(self):
        op=self.operation();event=self.event(op);ack=deepcopy(event);ack.pop('singleValueExtendedProperties')
        self.send(self.guard.request('create',op),201,ack)
        state=self.guard.snapshot();self.assertFalse(state['events'][event['id']]['identityVerified'])
        self.assertEqual(state['operations'][op]['creationState'],'acknowledged_unverified')
        before=len(self.wire.calls)
        with self.assertRaises(SafetyViolation):self.guard.send(self.guard.request('delete',op,event['id']))
        self.assertEqual(len(self.wire.calls),before)
        request=self.guard.request('verify',op,event['id'])
        from urllib.parse import parse_qs,urlsplit
        self.assertEqual(parse_qs(urlsplit(request['url']).query)['$expand'],[PROPERTY_EXPAND])
        self.send(request,200,event)
        self.assertTrue(self.guard.snapshot()['events'][event['id']]['identityVerified'])
        self.send(self.guard.request('delete',op,event['id']),204,{})
        self.send(self.guard.request('verify',op,event['id']),404,{'error':{'code':'ErrorItemNotFound'}})
        self.guard.begin_cleanup();self.assertTrue(self.guard.cleanup_verified())

    def test_full_read_rejects_wrong_marker_owner_interval_id_and_missing_etag(self):
        for offset,field in enumerate(('marker','owner','interval','id','etag')):
            with self.subTest(field=field):
                # Each malformed response has a separate guard, so a prior halt
                # cannot hide a missing validation in the next case.
                path=Path(self.folder)/(field+'.json')
                self.guard=Guard(path,wire=self.wire,now=lambda:self.now)
                op=self.operation(offset);event=self.event(op)
                self.send(self.guard.request('create',op),201,{'id':event['id']})
                bad=deepcopy(event)
                if field=='marker':bad['singleValueExtendedProperties'][0]['value']=str(uuid4())
                if field=='owner':bad['organizer']['emailAddress']['address']='other@example.invalid'
                if field=='interval':bad['end']['dateTime']=(self.now+timedelta(days=6)).isoformat()
                if field=='id':bad['id']='unrelated'
                if field=='etag':bad.pop('@odata.etag')
                with self.assertRaises(SafetyViolation):self.send(self.guard.request('verify',op,event['id']),200,bad)
                self.assertFalse(self.guard.snapshot()['events'][event['id']]['identityVerified'])
                with self.assertRaises(SafetyViolation):self.guard.send(self.guard.request('delete',op,event['id']))

    def test_duplicate_post_candidate_id_is_not_adopted(self):
        a,b=self.operation(),self.operation(1)
        self.send(self.guard.request('create',a),201,{'id':'same'})
        with self.assertRaises(SafetyViolation):self.send(self.guard.request('create',b),201,{'id':'same'})
        self.assertEqual(self.guard.snapshot()['events']['same']['operation'],a)

    def test_new_seven_attempt_approval_preserves_prior_runs_and_global_uncertainty(self):
        for i in range(2):
            op=self.operation(i);self.wire.responses.append(TimeoutError('original uncertain'))
            with self.assertRaises(TimeoutError):self.guard.send(self.guard.request('create',op))
        self.guard.begin_cleanup();original=deepcopy(self.guard.snapshot()['operations'])
        self.guard.authorize_fresh_retry('previous explicit 5-attempt approval')
        for i in range(2):
            op=self.operation(i+3);event=self.event(op)
            for action,status,body in (('create',201,{'id':event['id']}),('verify',200,event),
                    ('delete',204,{}),('verify',404,{'error':{'code':'ErrorItemNotFound'}})):
                self.send(self.guard.request(action,op,None if action=='create' else event['id']),status,body)
        self.guard.begin_cleanup();before=self.guard.snapshot()
        retry=self.guard.authorize_completion_retry('new explicit maximum seven approval')
        self.assertEqual(self.guard.snapshot()['createAttempts'],4)
        self.assertEqual(self.guard.snapshot()['operations'],before['operations'])
        self.assertEqual(self.guard.snapshot()['retryHistory'][0],before['activeRetry'])
        for i in range(3):
            op=self.operation(i+6);event=self.event(op)
            self.send(self.guard.request('create',op),201,{'id':event['id']})
        self.assertEqual(self.guard.snapshot()['createAttempts'],7)
        with self.assertRaises(SafetyViolation):self.operation(10)
        self.assertEqual({k:self.guard.snapshot()['operations'][k] for k in original},original)
        self.assertEqual(self.guard.snapshot()['invitationEvents'],{})


if __name__=='__main__':unittest.main(verbosity=2)
