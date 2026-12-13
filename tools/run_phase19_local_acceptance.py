"""Run the scoped acceptance suite without dotenv or non-local networking."""
from pathlib import Path
import os
import socket
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
os.environ['DJANGO_SETTINGS_MODULE'] = 'personal_calendar.postgres_test_settings'
_connect = socket.socket.connect


def isolated_connect(sock, address):
    if not isinstance(address, tuple) or address[0] not in ('127.0.0.1', '::1') or address[1] != 55439:
        raise AssertionError('Acceptance permits only isolated loopback PostgreSQL networking.')
    return _connect(sock, address)


socket.socket.connect = isolated_connect
import django
django.setup()
from django.core.management import call_command
call_command('test', *(sys.argv[1:] or ['personal_calendar.test_integrated_acceptance']), verbosity=2, interactive=False)
