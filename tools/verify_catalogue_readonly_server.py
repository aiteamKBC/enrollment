"""Loopback-only diagnostic: actual Enrolment views in read-only transactions.

No login/session is created. Synthetic diagnostic superuser is process-local;
HTTP and SQL writes are refused. Never use as a deployment.
"""
import sys,json
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'tools'))
from activate_meeting_occurrences import connect
from django.db import connections,transaction
from django.urls import resolve
from django.test import RequestFactory
connect()
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_POST(self):self.send_error(405,'Read-only diagnostic')
    do_PATCH=do_POST
    do_DELETE=do_POST
    def do_GET(self):
        path=self.path.split('?',1)[0]
        pathway=path.startswith('/enrolment_api/programme-suitability/pathways/') and path.endswith('/draft/')
        if not path.startswith('/enrolment_api/programme-structure/') and not pathway:
            self.send_error(404);return
        try:
            # Existing pricing/pathway/intake GETs can take row locks. Permit
            # these SELECTs while rejecting DML/DDL and rolling back every request.
            def read_sql(execute,sql,params,many,context):
                if sql.lstrip().split(None,1)[0].upper() not in {'SELECT','SHOW','SET','SAVEPOINT','RELEASE','ROLLBACK'}:
                    raise RuntimeError('Read-only diagnostic refused a write operation')
                return execute(sql,params,many,context)
            with transaction.atomic(),transaction.atomic(using='enrolment'),ExitStack() as guards:
                for alias in ('default','enrolment'):
                    with connections[alias].cursor() as cursor:
                        cursor.execute("SET LOCAL statement_timeout='60s'")
                    guards.enter_context(connections[alias].execute_wrapper(read_sql))
                request=RequestFactory().get(self.path)
                request.user=SimpleNamespace(is_authenticated=True,is_staff=True,is_superuser=True,pk=0)
                request._dont_enforce_csrf_checks=True
                match=resolve(path)
                response=match.func(request,*match.args,**match.kwargs)
                for alias in ('default','enrolment'):transaction.set_rollback(True,using=alias)
            self.send_response(response.status_code);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(response.content)
        finally:connections.close_all()
class Server(ThreadingHTTPServer):
    request_queue_size=128
print('Read-only Enrolment catalogue diagnostic ready on 127.0.0.1:8773',flush=True)
Server(('127.0.0.1',8773),Handler).serve_forever()
