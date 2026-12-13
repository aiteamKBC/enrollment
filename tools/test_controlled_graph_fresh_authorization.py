"""Only the new explicit approval/accounting path; no old suite rerun."""
from datetime import datetime,timedelta,timezone
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
import unittest

from controlled_graph_guard import Guard,OfflineWire,SafetyViolation,ORGANIZER,RUN_PROPERTY,OP_PROPERTY,FINAL_PROPERTY,PROPERTY_EXPAND
from controlled_graph_live_transport import ControlledTransport


class FreshApprovalTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('Offline only')))
        self.enterContext(patch('socket.socket.connect_ex',side_effect=AssertionError('Offline only')))
        self.folder=self.enterContext(TemporaryDirectory());self.now=datetime(2030,1,1,tzinfo=timezone.utc)
        self.wire=OfflineWire();self.guard=Guard(Path(self.folder)/'ledger.json',wire=self.wire,now=lambda:self.now)
        for i in range(2):
            op=self.register(i)
            self.wire.responses.append(TimeoutError('synthetic historical lost POST'))
            with self.assertRaises(TimeoutError):self.guard.send(self.guard.request('create',op))
        self.guard.begin_cleanup();self.before=self.guard.snapshot()

    def register(self,offset):
        start=self.now+timedelta(days=5,hours=offset)
        return self.guard.register(str(uuid4()),'MCM',start.isoformat(),(start+timedelta(minutes=50)).isoformat())

    def test_five_cumulative_three_additional_without_reset_or_old_replay(self):
        retry=self.guard.authorize_fresh_retry('explicit user residual-risk acceptance')
        self.assertEqual(self.guard.snapshot()['operations'],self.before['operations'])
        self.assertEqual(self.guard.snapshot()['createAttempts'],2)
        for old in self.before['operations']:
            with self.assertRaises(SafetyViolation):self.guard.send(self.guard.request('create',old))
        for i in range(3):
            op=self.register(i+4);body=self.guard.request('create',op)['body']
            self.assertEqual(next(p['value'] for p in body['singleValueExtendedProperties'] if p['id']==RUN_PROPERTY),retry['uuid'])
            self.wire.responses.append(TimeoutError('synthetic new uncertain POST'))
            with self.assertRaises(TimeoutError):self.guard.send(self.guard.request('create',op))
        self.assertEqual(self.guard.snapshot()['createAttempts'],5)
        restarted=Guard(self.guard.path,wire=self.wire,now=lambda:self.now)
        self.assertEqual(restarted.snapshot()['createAttempts'],5)
        with self.assertRaises(SafetyViolation):self.register(9)
        with self.assertRaises(SafetyViolation):self.guard.authorize_fresh_retry('cannot renew')
        self.assertEqual(self.guard.snapshot()['operations'][next(iter(self.before['operations']))],next(iter(self.before['operations'].values())))

    def test_new_cleanup_can_be_verified_without_certifying_old_uncertainty(self):
        self.guard.authorize_fresh_retry('explicit user residual-risk acceptance');op=self.register(4)
        event=deepcopy(self.guard.request('create',op)['body']);event.update(id='new-test-only',
            organizer={'emailAddress':{'address':ORGANIZER}},isCancelled=False,isAllDay=False,
            recurrence=None,type='singleInstance',onlineMeeting=None)
        event['@odata.etag']='"fresh"'
        for action,status,body in (('create',201,event),('verify',200,event),('delete',204,{}),
                ('verify',404,{'error':{'code':'ErrorItemNotFound'}})):
            self.wire.responses.append({'status':status,'body':body})
            self.guard.send(self.guard.request(action,op,None if action=='create' else event['id']))
        self.guard.begin_cleanup()
        self.assertTrue(self.guard.retry_cleanup_verified());self.assertFalse(self.guard.cleanup_verified())
        self.assertEqual(self.guard.snapshot()['createAttempts'],3)
        self.assertEqual({k:v for k,v in self.guard.snapshot()['operations'].items() if k in self.before['operations']},self.before['operations'])

    def test_strict_error_boundary_accepts_only_verified_missing_event_404(self):
        ControlledTransport._check_result(404,{'error':{'code':'ErrorItemNotFound'}})
        for status,body in ((400,{}),(429,{}),(404,{}),(200,{'responses':[{'status':403,'body':{}}]})):
            with self.subTest(status=status),self.assertRaises(SafetyViolation):ControlledTransport._check_result(status,body)

    def test_cleanup_discovery_expands_only_the_three_exact_identity_properties(self):
        from urllib.parse import urlsplit,parse_qs
        self.guard.authorize_fresh_retry('explicit user residual-risk acceptance');op=self.register(4)
        query=parse_qs(urlsplit(self.guard.request('discover',op)['url']).query)
        self.assertEqual(query['$expand'],[PROPERTY_EXPAND])
        for key in (RUN_PROPERTY,OP_PROPERTY,FINAL_PROPERTY):self.assertIn("id eq '"+key+"'",PROPERTY_EXPAND)
        self.assertIn(self.guard.snapshot()['activeRetry']['uuid'],query['$filter'][0])

    def test_filtered_read_does_not_relax_marker_validation(self):
        self.guard.authorize_fresh_retry('explicit user residual-risk acceptance');op=self.register(4)
        event=deepcopy(self.guard.request('create',op)['body']);event.update(id='unverified')
        event.pop('singleValueExtendedProperties')
        with self.assertRaisesRegex(SafetyViolation,'markers are missing'):
            self.guard._check_event(self.guard.snapshot(),op,event)


if __name__=='__main__':unittest.main(verbosity=2)
