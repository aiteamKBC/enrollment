"""Loopback-only synthetic browser verification, isolated in-memory test storage.

Real personal_calendar build/preview/save are used. Only the read-only academic
and teaching source boundaries use fixtures. External connections are forbidden.
"""
import os
import sys
import json
from copy import deepcopy
from pathlib import Path
from http.server import HTTPServer, BaseHTTPRequestHandler
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
os.environ['DJANGO_SETTINGS_MODULE'] = 'personal_calendar.test_settings'
os.environ['CURRICULUM_WARM'] = '0'
os.environ['ENGLAND_HOLIDAY_AUTO_SYNC'] = '0'
import django
django.setup()
from personal_calendar.test_runner import CalendarRunner
from personal_calendar.test_recurring import fixture, NOW
from personal_calendar import service

CalendarRunner(verbosity=0).setup_databases()
PROGRAMMES = ['ME_L4', 'MM_L6', 'PCP_L6', 'APM_L4']


def context(programme):
    value = fixture(programme)
    value['programmeName'] = {'ME_L4':'Marketing Executive Level 4', 'MM_L6':'Marketing Manager Level 6',
                              'PCP_L6':'Project Controls Professional Level 6', 'APM_L4':'Associate Project Manager Level 4'}[programme]
    value['deliveries'][0]['name'] = 'Synthetic selected module'
    teaching = [{'id': 'source-session', 'type':'teaching', 'title':'Synthetic teaching session', 'moduleName':'Synthetic selected module',
                 'start':'2027-03-02T10:30:00+00:00', 'end':'2027-03-02T12:30:00+00:00', 'status':'provisional', 'timeVerified':True}]
    return value, teaching


def execute(programme, action=None, body=None):
    if programme not in PROGRAMMES:
        raise ValueError('Unknown synthetic programme')
    academic, teaching = context(programme)
    with patch('personal_calendar.academic.resolve', side_effect=lambda *a, **k: deepcopy(academic)), \
         patch('personal_calendar.sessions.project', return_value=(teaching, [], [], 'fixture-teaching')), \
         patch('personal_calendar.service.timezone.now', return_value=NOW):
        current = service.build('apprenticeship', PROGRAMMES.index(programme)+1)
        if action == 'preview':
            if body['revision'] != current['revision'] or body['contextKey'] != current['contextKey']:
                raise ValueError('Stale preview')
            return service.preview(current, body['recurring'])
        if action == 'save':
            return service.save('apprenticeship', PROGRAMMES.index(programme)+1,
                {'action':'save_recurring', **body}, 'synthetic-browser-learner')
        return current


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, status, data):
        payload=json.dumps(data).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        try:
            self.respond(200, {p:execute(p) for p in PROGRAMMES})
        except Exception as error:
            self.respond(400, {'error':str(error)})

    def do_POST(self):
        try:
            action, programme=self.path.strip('/').split('/')
            if action not in ('save','preview'):
                raise ValueError('Unsupported diagnostic operation')
            body=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0'))))
            self.respond(200,execute(programme,action,body))
        except Exception as error:
            self.respond(400,{'error':str(error)})


if __name__ == '__main__':
    print('Synthetic recurring-calendar server on 127.0.0.1:8769; in-memory storage; no external connections.',flush=True)
    HTTPServer(('127.0.0.1',8769),Handler).serve_forever()
