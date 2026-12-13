"""Offline proof of the actual requests.PreparedRequest dispatch boundary."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock,patch
import json
import unittest

from controlled_graph_guard import BASE, ROOT, SafetyViolation
from controlled_graph_live_transport import ControlledTransport, ADMIN_EVIDENCE, network_boundary


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('Offline only')))
        self.enterContext(patch('socket.socket.connect_ex',side_effect=AssertionError('Offline only')))
        self.path=Path(self.enterContext(TemporaryDirectory()))/'ledger.json'
        self.session=Mock();self.client=SimpleNamespace(token=Mock(return_value='SYNTHETIC-NOT-A-TOKEN'))
        self.transport=ControlledTransport(self.path,self.client,evidence=ADMIN_EVIDENCE,
            confirmation_reader=lambda op:None,session=self.session)

    def test_actual_prepared_http_and_every_subrequest_are_guarded(self):
        request=self.transport.guard.request('calendar')
        self.session.send.return_value=SimpleNamespace(status_code=200,headers={},json=lambda:{'responses':[
            {'id':'0','status':200,'body':{}}]})
        self.transport.post(BASE+'/$batch',json={'requests':[{'id':'0',**request}]},allow_redirects=False)
        prepared=self.session.send.call_args.args[0]
        self.assertEqual(prepared.url,BASE+'/$batch')
        self.assertEqual(json.loads(prepared.body)['requests'][0]['url'],request['url'])
        self.assertEqual(self.session.send.call_args.kwargs,{'timeout':(3,10),'allow_redirects':False})
        self.assertFalse(self.session.trust_env)
        self.assertNotIn('SYNTHETIC-NOT-A-TOKEN',self.path.read_text())
        bad=deepcopy(request);bad['url']=bad['url'].replace(ROOT,'/users/unapproved%40example.invalid')
        with self.assertRaises(SafetyViolation):
            self.transport.post(BASE+'/$batch',json={'requests':[{'id':'0',**request},{'id':'1',**bad}]},allow_redirects=False)
        self.assertEqual(self.session.send.call_count,1)
        self.assertEqual(self.client.token.call_count,1)

    def test_admin_evidence_required_before_authentication_or_http(self):
        self.transport.guard.evidence={}
        with self.assertRaises(SafetyViolation):self.transport.send(self.transport.guard.request('calendar'))
        self.client.token.assert_not_called();self.session.send.assert_not_called()

    def test_diagnostics_keep_error_code_and_request_id_without_raw_message(self):
        identity='12345678-1234-1234-1234-123456789abc'
        self.session.send.return_value=SimpleNamespace(status_code=400,headers={'request-id':identity},
            json=lambda:{'error':{'code':'BadRequest','message':'PRIVATE subject Bearer SYNTHETIC-SECRET'}})
        self.transport.send(self.transport.guard.request('calendar'))
        record=json.loads(self.transport.diagnostics.read_text())
        self.assertEqual(record['status'],400)
        self.assertEqual(record['identifiers']['request-id'],identity)
        self.assertEqual(record['error']['code'],'BadRequest')
        self.assertEqual(len(record['error']['messageDigest']),64)
        self.assertNotIn('PRIVATE',self.transport.diagnostics.read_text())
        self.assertNotIn('SYNTHETIC-SECRET',self.transport.diagnostics.read_text())

    def test_redirect_is_not_followed_and_no_unknown_resource_bypasses_guard(self):
        self.session.send.return_value=SimpleNamespace(status_code=302,headers={'Location':'https://evil.invalid'},json=lambda:{})
        with self.assertRaises(SafetyViolation):self.transport.send(self.transport.guard.request('calendar'))
        self.assertEqual(self.session.send.call_count,1)
        for suffix in ('/messages','/mailboxSettings','/onlineMeetings'):
            with self.assertRaises(SafetyViolation):self.transport.send({'method':'GET','url':ROOT+suffix})
        self.assertEqual(self.session.send.call_count,1)

    def test_global_boundary_rejects_unrouted_http_before_socket_or_auth(self):
        import requests
        with network_boundary():
            with self.assertRaises(SafetyViolation):requests.get(BASE+'/users/other/calendar',timeout=1)
        self.client.token.assert_not_called();self.session.send.assert_not_called()

    def test_real_requests_session_uses_guarded_scope_before_adapter(self):
        import requests
        class Adapter(requests.adapters.BaseAdapter):
            def __init__(self):self.calls=[]
            def send(adapter,request,**kwargs):
                adapter.calls.append(request)
                response=requests.Response();response.status_code=200;response._content=b'{}'
                response.request=request;return response
            def close(self):pass
        session=requests.Session();adapter=Adapter();session.mount('https://',adapter)
        transport=ControlledTransport(self.path,self.client,evidence=ADMIN_EVIDENCE,
            confirmation_reader=lambda op:None,session=session)
        with network_boundary():
            transport.send(transport.guard.request('calendar'))
            with self.assertRaises(SafetyViolation):session.get(BASE+ROOT+'/calendar',allow_redirects=False)
        self.assertEqual(len(adapter.calls),1)
        self.assertTrue(adapter.calls[0].url.startswith(BASE+ROOT+'/calendar?'))


if __name__=='__main__':unittest.main(verbosity=2)
