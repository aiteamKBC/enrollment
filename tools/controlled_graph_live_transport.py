"""Explicit acceptance transport. Importing this module never authenticates.

Only Guard.send/post are exposed to test clients. The private HTTP sender owns
authentication and cannot follow redirects, use environment proxies or retry.
No production module imports this file.
"""
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256
import socket
import json
import re
from datetime import datetime,timezone
from uuid import uuid4

import requests

from controlled_graph_guard import Guard, BASE, ORGANIZER, LEARNER, MANAGER, require

CLIENT_ID='23b7eea0-d23a-4501-9ff8-e688d0feff87'
_http_scope=ContextVar('controlled_acceptance_http',default=None)


def _fingerprint(prepared):
    body=prepared.body or b''
    if isinstance(body,str):body=body.encode()
    return prepared.method,prepared.url,sha256(body).digest()


def _scoped_send(session,prepared):
    ticket=_http_scope.set(_fingerprint(prepared))
    try:return session.send(prepared,timeout=(3,10),allow_redirects=False)
    finally:_http_scope.reset(ticket)


@contextmanager
def network_boundary():
    """Standalone runner only: deny HTTP bypasses and non-scoped sockets."""
    original_send=requests.Session.send
    original_connect=socket.socket.connect
    original_connect_ex=socket.socket.connect_ex
    def send(session,prepared,**kwargs):
        require(_http_scope.get()==_fingerprint(prepared)
            and kwargs.get('allow_redirects') is False,'HTTP bypass outside guarded acceptance transport.')
        return original_send(session,prepared,**kwargs)
    def connect(sock,address):
        local=isinstance(address,tuple) and address[0] in ('127.0.0.1','::1') and address[1]==55439
        require(local or _http_scope.get() is not None,'Socket bypass outside guarded acceptance transport.')
        return original_connect(sock,address)
    def connect_ex(sock,address):
        require(_http_scope.get() is not None,'Socket bypass outside guarded acceptance transport.')
        return original_connect_ex(sock,address)
    requests.Session.send=send;socket.socket.connect=connect;socket.socket.connect_ex=connect_ex
    try:yield
    finally:
        requests.Session.send=original_send
        socket.socket.connect=original_connect;socket.socket.connect_ex=original_connect_ex


def existing_configuration(root):
    values={};section={};inside=False
    for raw in (Path(root)/'backend/.env').read_text(encoding='utf-8-sig').splitlines():
        line=raw.strip()
        if 'PR' in line.upper() and 'MCM' in line.upper() and '=' not in line:inside=True
        if line and not line.startswith(('#','//')) and '=' in line:
            key,value=line.split('=',1);key=key.strip();value=value.strip().strip('"').strip("'")
            values.setdefault(key,value)
            if inside and key.startswith('MICROSOFT_'):section.setdefault(key,value)
    config={key:values.get(name,'') for key,name in (
        ('tenant','MICROSOFT_TENANT_ID'),('client','MICROSOFT_CLIENT_ID'),
        ('secret','MICROSOFT_CLIENT_SECRET'),('scope','MICROSOFT_GRAPH_SCOPE'),('base','MICROSOFT_GRAPH_BASE_URL'))}
    require(all(config.values()) and config['client']==CLIENT_ID and config['base'].rstrip('/')==BASE
        and config['scope']=='https://graph.microsoft.com/.default','Existing PR & MCM configuration mismatch.')
    for key,name in (('tenant','MICROSOFT_TENANT_ID'),('client','MICROSOFT_CLIENT_ID'),('secret','MICROSOFT_CLIENT_SECRET')):
        require(config[key]==section.get(name),'Runtime credentials differ from the PR & MCM section.')
    UUID(config['tenant'])
    return config


class ControlledTransport:
    def __init__(self,ledger,client,*,evidence,confirmation_reader,session=None,stop_on_error=False):
        self.client=client
        self.stop_on_error=stop_on_error
        self.__session=session or requests.Session()
        self.__session.trust_env=False
        self.counts={'http':0,'batchSubrequests':0,'statuses':{},'subresponseStatuses':{},'errorCodes':{}}
        self.guard=Guard(ledger,wire=self.__http,live=True,administrative_evidence=evidence,
            confirmation_reader=confirmation_reader)
        self.diagnostics=self.guard.path.parent/('http-diagnostics-'+str(uuid4())+'.jsonl')

    def _diagnostic(self,status,headers,body,method,client_request_id):
        def identifiers(values):
            return {str(k).lower():v for k,v in values.items() if str(k).lower() in ('request-id','client-request-id')
                and isinstance(v,str) and re.fullmatch(r'[0-9a-fA-F-]{36}',v)}
        def error(value):
            if not isinstance(value,dict):return {}
            value=value.get('error')
            if not isinstance(value,dict):return {}
            code=value.get('code','')
            message=str(value.get('message',''))
            return {'code':code if isinstance(code,str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,120}',code) else 'redacted',
                'messageDigest':sha256(message.encode()).hexdigest(),
                'messageCategory':next((word for word in ('content-type','invalid json','permission','access denied',
                    'invalid property','not found','etag','change key','time zone') if word in message.casefold()),'other_redacted'),
                'identifiers':identifiers(value.get('innerError') or {})}
        record={'at':datetime.now(timezone.utc).isoformat(),'method':method,'status':status,
            'clientRequestId':client_request_id,'identifiers':identifiers(headers),'error':error(body)}
        if isinstance(body,dict) and isinstance(body.get('responses'),list):
            record['subresponses']=[{'id':str(v.get('id'))[:20],'status':v.get('status'),
                'identifiers':identifiers(v.get('headers') or {}),'error':error(v.get('body'))}
                for v in body['responses'] if isinstance(v,dict)]
        with self.diagnostics.open('a',encoding='utf-8') as handle:
            handle.write(json.dumps(record)+'\n');handle.flush()

    def __http(self,method,url,**kwargs):
        require(kwargs.get('allow_redirects') is False and url.startswith(BASE+'/'),
            'Only guarded Graph HTTP without redirects is permitted.')
        # The guard is the ONLY caller of this private sender. Check the actual
        # prepared wire message too; no redirect adapter or auth URL substitution.
        client_request_id=str(uuid4())
        headers={**kwargs.get('headers',{}),'Authorization':'Bearer '+self.client.token(),
            'client-request-id':client_request_id,'return-client-request-id':'true'}
        prepared=requests.Request(method,url,headers=headers,json=kwargs.get('json')).prepare()
        require(prepared.method==method and prepared.url==requests.utils.requote_uri(url)
            and urlsplit(prepared.url).netloc=='graph.microsoft.com','Prepared HTTP request changed target.')
        if kwargs.get('json') is not None:
            require(json.loads(prepared.body)==kwargs['json'],'Prepared HTTP body changed.')
        self.counts['http']+=1
        if url==BASE+'/$batch':self.counts['batchSubrequests']+=len(kwargs['json']['requests'])
        response=_scoped_send(self.__session,prepared)
        code=str(response.status_code)
        self.counts['statuses'][code]=self.counts['statuses'].get(code,0)+1
        body={} if response.status_code==204 else response.json()
        self._diagnostic(response.status_code,response.headers,body,method,client_request_id)
        results=body.get('responses',[]) if url==BASE+'/$batch' and isinstance(body,dict) else []
        for result in results:
            code=str(result.get('status'))
            self.counts['subresponseStatuses'][code]=self.counts['subresponseStatuses'].get(code,0)+1
            error=(result.get('body') or {}).get('error',{})
            if isinstance(error,dict) and isinstance(error.get('code'),str):
                code=error['code'];self.counts['errorCodes'][code]=self.counts['errorCodes'].get(code,0)+1
        # No raw response logging. The guard checks identity before returning it.
        return {'status':response.status_code,'headers':{
            k:v for k,v in response.headers.items() if k.lower() in ('etag','retry-after','request-id','client-request-id')},'body':body}

    @staticmethod
    def _check_result(status,body):
        missing=status==404 and isinstance(body,dict) and (body.get('error') or {}).get('code')=='ErrorItemNotFound'
        require(200<=status<300 or missing,'Unexpected Graph HTTP response; stop without retrying writes.')
        if isinstance(body,dict) and isinstance(body.get('responses'),list):
            for response in body['responses']:
                ControlledTransport._check_result(response['status'],response.get('body'))

    def send(self,request):
        result=self.guard.send(request)
        if self.stop_on_error:self._check_result(result['status'],result.get('body'))
        return result

    def post(self,url,**kwargs):
        result=self.guard.post(url,**kwargs)
        if self.stop_on_error:self._check_result(result.status_code,result.json())
        return result


ADMIN_EVIDENCE={
    'scope_verified':True,'organizer':ORGANIZER,'verified_recipients':[LEARNER,MANAGER],
    'scope_evidence_ref':'Administrator statement in this conversation, 11 December 2026; potentially organization-wide',
    'recipient_evidence_ref':'Administrator Get-EXORecipient verification: both approved recipients UserMailbox, 11 December 2026',
    'reviewed_by':'Authorizing company administrator (user)',
}
