"""Explicit isolated acceptance runner. Default is fixture-only, zero Graph.

--execute uses the administrator's limited approval and the shared durable ledger.
No dotenv, production settings, production migrations or background scheduler.
"""
from pathlib import Path
import os
import socket
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
os.environ['DJANGO_SETTINGS_MODULE']='personal_calendar.postgres_test_settings'
if '--execute' in sys.argv or '--fresh-execute' in sys.argv or '--complete-execute' in sys.argv:os.environ['CONTROLLED_GRAPH_EXECUTE']='approved'
else:os.environ.pop('CONTROLLED_GRAPH_EXECUTE',None)
if '--fresh-execute' in sys.argv or '--complete-execute' in sys.argv:os.environ['CONTROLLED_GRAPH_FRESH']='approved'
else:os.environ.pop('CONTROLLED_GRAPH_FRESH',None)
if '--complete-execute' in sys.argv:os.environ['CONTROLLED_GRAPH_COMPLETE']='approved'
else:os.environ.pop('CONTROLLED_GRAPH_COMPLETE',None)
if '--offline' in sys.argv:os.environ['CONTROLLED_GRAPH_OFFLINE']='1'
else:os.environ.pop('CONTROLLED_GRAPH_OFFLINE',None)

if '--manual-execute' in sys.argv:
    os.environ['CONTROLLED_GRAPH_EXECUTE']='approved'
    os.environ['CONTROLLED_GRAPH_FRESH']='approved'
if '--manual-execute' in sys.argv or '--manual-offline' in sys.argv:
    os.environ['CONTROLLED_GRAPH_MANUAL']='approved'
if '--manual-offline' in sys.argv:os.environ['CONTROLLED_GRAPH_OFFLINE']='1'

from controlled_live_probe import production_disabled,FOLDER
production_disabled()
import django
django.setup()
from django.conf import settings
from django.db import connections
from controlled_graph_guard import require
require(set(settings.DATABASES)=={'default','enrolment'},'Unexpected database aliases.')
for config in settings.DATABASES.values():
    require(config['HOST']=='127.0.0.1' and str(config['PORT'])=='55439'
        and config['NAME']=='occurrence_isolated','Non-isolated database configuration.')
from django.core.management import call_command
from controlled_graph_live_transport import network_boundary
with network_boundary():
    call_command('test','controlled_graph_live_case.ControlledAcceptance.test_controlled_live',verbosity=2,interactive=False)
