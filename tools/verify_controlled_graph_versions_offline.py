"""Actual isolated workflow/guard/serializer with synthetic async version changes.

This is not an exact replay of missing historical Graph response bodies.
No credentials, live Graph transport or historical ledger are used.
"""
from pathlib import Path
from urllib.parse import urlsplit
from unittest.mock import patch
import runpy
import sys

from controlled_graph_fake_http import FakeSession


class VersionChangingSession(FakeSession):
    def __init__(self):
        super().__init__();self.changed=set()

    def operation(self,request):
        if urlsplit(request['url']).path.endswith('/calendarView'):
            for eid,event in self.events.items():
                if event.get('isOnlineMeeting') and not event['attendees'] and eid not in self.changed:
                    event['@odata.etag']='"synthetic-later-Teams-version-'+eid+'"'
                    self.changed.add(eid)
        return super().operation(request)


if __name__=='__main__':
    target=Path(__file__).with_name('run_controlled_graph_acceptance.py')
    sys.argv=[str(target),'--manual-offline']
    with patch('controlled_graph_fake_http.FakeSession',VersionChangingSession):
        runpy.run_path(str(target),run_name='__main__')
