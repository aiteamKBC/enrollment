"""Own a disposable PostgreSQL 18 sandbox; never load application dotenv files.

Provision with --provision. Credentials and identity stay under ignored private/.
The runtime guard pins every psycopg connection before any application import.
"""
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import time

import psycopg
from psycopg.conninfo import conninfo_to_dict

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / 'private' / 'performance-reliability'
CONFIG = PRIVATE / 'postgres.json'
NAME = 'enrollment-performance-isolated'
DATABASE = 'enrollment_performance_isolated'
USER = 'enrollment_performance_owner'
PORT = 55439
LABEL = 'enrollment.performance.sandbox'


def docker(*args):
    result = subprocess.run(['docker', *args], capture_output=True, text=True, check=True,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return result.stdout.strip()


def provision():
    clear_libpq_defaults()
    PRIVATE.mkdir(parents=True, exist_ok=True)
    if CONFIG.exists():
        config = json.loads(CONFIG.read_text())
        container = json.loads(docker('inspect', NAME))[0]
        if container['Id'] != config['container_id'] or container['Config']['Labels'].get(LABEL) != config['marker']:
            raise RuntimeError('Sandbox container identity mismatch; refusing reuse.')
        if not container['State']['Running']:
            raise RuntimeError('Sandbox is stopped. Inspect it before explicitly restarting it.')
        with verified_connection(config):
            pass
        print('Existing isolated PostgreSQL identity verified.')
        return
    # A conflicting name/port is an error, never permission to remove another server.
    marker = secrets.token_hex(24)
    password = secrets.token_urlsafe(32)
    envfile = PRIVATE / 'postgres.env'
    envfile.write_text(f'POSTGRES_USER={USER}\nPOSTGRES_PASSWORD={password}\nPOSTGRES_DB={DATABASE}\n')
    image_id = docker('image', 'inspect', 'postgres:18', '--format', '{{.Id}}')
    container_id = docker('run', '-d', '--name', NAME, '--label', f'{LABEL}={marker}',
                          '--env-file', str(envfile), '--publish', f'127.0.0.1:{PORT}:5432',
                          '--tmpfs', '/var/lib/postgresql:rw,size=1073741824',
                          '--memory', '1g', '--cpus', '2', image_id)
    config = {'container_id': container_id, 'image_id': image_id, 'marker': marker,
              'connection': {'host': '127.0.0.1', 'port': PORT, 'dbname': DATABASE,
                             'user': USER, 'password': password, 'connect_timeout': 3}}
    for _ in range(30):
        try:
            with psycopg.connect(**config['connection']) as connection:
                system_id, directory = connection.execute(
                    'SELECT system_identifier::text, current_setting(\'data_directory\') FROM pg_control_system()'
                ).fetchone()
                if directory != '/var/lib/postgresql/18/docker':
                    raise RuntimeError('Unexpected PostgreSQL data directory.')
                connection.execute('CREATE TABLE public.performance_sandbox_identity (marker text PRIMARY KEY)')
                connection.execute('INSERT INTO public.performance_sandbox_identity VALUES (%s)', [marker])
                config.update(system_id=system_id, data_directory=directory)
            CONFIG.write_text(json.dumps(config, indent=2))
            print('New PostgreSQL 18 sandbox provisioned: loopback only, disposable tmpfs, synthetic data only.')
            return
        except psycopg.OperationalError:
            time.sleep(1)
    raise RuntimeError('Sandbox did not become ready; inspect the owned container. No application settings were loaded.')


def checked_parameters(config):
    parameters = config['connection']
    if (parameters.get('host'), int(parameters.get('port', 0)), parameters.get('dbname'), parameters.get('user')) != (
        '127.0.0.1', PORT, DATABASE, USER
    ):
        raise RuntimeError('Only the dedicated loopback sandbox is permitted.')
    return parameters


def destroy():
    """Remove only the container whose immutable ID and label we recorded."""
    config = json.loads(CONFIG.read_text())
    container = json.loads(docker('inspect', NAME))[0]
    if container['Id'] != config['container_id'] or container['Config']['Labels'].get(LABEL) != config['marker']:
        raise RuntimeError('Container identity mismatch; refusing removal.')
    # No volumes or other containers are touched. PostgreSQL uses disposable tmpfs.
    docker('rm', '--force', config['container_id'])
    CONFIG.unlink()
    (PRIVATE / 'postgres.env').unlink(missing_ok=True)
    print('Owned synthetic container removed; measurements retained.')


def verified_connection(config=None):
    config = config or json.loads(CONFIG.read_text())
    connection = psycopg.connect(**checked_parameters(config))
    try:
        identity = connection.execute(
            'SELECT current_database(), current_user, system_identifier::text, '
            "current_setting('data_directory') FROM pg_control_system()"
        ).fetchone()
        if identity != (DATABASE, USER, config['system_id'], config['data_directory']):
            raise RuntimeError('PostgreSQL identity mismatch.')
        if connection.execute('SELECT marker FROM public.performance_sandbox_identity').fetchall() != [(config['marker'],)]:
            raise RuntimeError('Synthetic sandbox marker mismatch.')
        connection.rollback()
        return connection
    except BaseException:
        connection.close()
        raise


def clear_libpq_defaults():
    for key in list(os.environ):
        if key.upper().startswith('PG'):
            os.environ.pop(key, None)


def install_guards():
    """No dotenv, external socket, alternative libpq DSN, or database alias."""
    # libpq service files and environment defaults must not influence even the
    # initial identity probe. All connection parameters come from this sandbox.
    clear_libpq_defaults()
    config = json.loads(CONFIG.read_text())
    with verified_connection(config):
        pass
    expected = checked_parameters(config)
    original_connect = psycopg.Connection.connect.__func__

    def guarded_connect(cls, conninfo='', **kwargs):
        libpq = {key: value for key, value in kwargs.items()
                 if key not in {'autocommit', 'prepare_threshold', 'context', 'row_factory', 'cursor_factory'} }
        parsed = conninfo_to_dict(conninfo, **libpq)
        if (parsed.get('host'), str(parsed.get('port')), parsed.get('dbname'), parsed.get('user'), parsed.get('password')) != (
            expected['host'], str(PORT), DATABASE, USER, expected['password']
        ) or parsed.get('hostaddr', '127.0.0.1') != '127.0.0.1' or parsed.get('service'):
            raise AssertionError('Non-sandbox PostgreSQL connection blocked.')
        return original_connect(cls, conninfo, **kwargs)

    psycopg.Connection.connect = classmethod(guarded_connect)
    psycopg.connect = psycopg.Connection.connect

    def refused(*args, **kwargs):
        raise AssertionError('Network access blocked: external services must be mocked.')

    psycopg.AsyncConnection.connect = refused
    socket.create_connection = refused
    socket.socket.connect = refused
    socket.socket.connect_ex = refused
    # No real service credentials are inherited by this process or its children.
    for key in list(os.environ):
        if any(word in key.upper() for word in ('DATABASE', 'AZURE', 'MICROSOFT', 'OPENAI', 'BKSB', 'LMS_', 'REDIS', 'CACHE_URL', 'SUPPORT_TICKETS')):
            os.environ.pop(key, None)
    os.environ.update(DJANGO_SETTINGS_MODULE='enrollment_service.settings_test', ENROLMENT_SKIP_LOCAL_ENV='1', AZURE_MAIL_ENABLED='false',
                      CURRICULUM_WARM='0', ENGLAND_HOLIDAY_AUTO_SYNC='0', API_REQUIRE_AUTH='1',
                      ENROLMENT_API_REQUIRE_AUTH='1', LEARNER_API_REQUIRE_AUTH='1')
    return config


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--provision', action='store_true')
    action.add_argument('--destroy', action='store_true')
    args = parser.parse_args()
    provision() if args.provision else destroy()
