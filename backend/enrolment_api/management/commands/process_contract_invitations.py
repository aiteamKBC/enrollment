"""Dedicated opt-in mail worker; durable ledger plus PostgreSQL notifications."""
import time

from django.core.management.base import BaseCommand, CommandError
from django.db import connections, OperationalError

from enrolment_api.contracts import delivery_jobs as jobs
from enrolment_api.contracts.domain import ContractConflict


class Command(BaseCommand):
    help = 'Process explicitly queued Contract of Services invitations. No calendar/scheduler work.'

    def add_arguments(self, parser):
        parser.add_argument('--watch', action='store_true', help='LISTEN for work; recover queued jobs on startup.')
        parser.add_argument('--check', action='store_true', help='Read-only configuration/queue check. Never sends mail.')
        parser.add_argument('--job-id', type=int, help='Restrict one-shot processing to one persisted request.')
        parser.add_argument('--limit', type=int, default=20)

    def handle(self, *args, **options):
        from enrolment_api.contracts import http_api, prerequisite
        from login import email_azure
        if options['limit'] < 1 or options['limit'] > 100:
            raise CommandError('Use a limit between 1 and 100.')
        if not jobs.enabled() or not http_api.runtime_database() or not prerequisite.enabled():
            raise CommandError('Contract runtime and asynchronous delivery must be explicitly enabled.')
        if not email_azure.is_configured():
            raise CommandError('Azure email configuration is unavailable.')
        import os
        if os.environ.get('CONTRACT_EMAIL_DELIVERY_ENABLED') != '1':
            raise CommandError('Contract email delivery is disabled.')
        if options['check']:
            self.stdout.write(f'Configuration ready; pending requests: {jobs.pending(job_id=options["job_id"]).count()}. No email submitted.')
            return
        if not options['watch']:
            try:
                count = jobs.drain(job_id=options['job_id'], limit=options['limit'])
                self.stdout.write(f'Inspected {count} queued requests.')
            except ContractConflict as exc:
                raise CommandError(str(exc)) from exc
            return
        if options['job_id']:
            raise CommandError('--job-id is for one-shot processing, not --watch.')
        # Session LISTEN requires a direct connection, never the transaction pool.
        config = connections[jobs.DB].settings_dict
        host = config['HOST']
        if host.endswith('.neon.tech'):
            host = host.replace('-pooler.', '.')
        elif '-pooler' in host:
            raise CommandError('A verified direct Enrolment connection is required for LISTEN.')
        import psycopg
        attempts = 0
        while True:
            try:
                with psycopg.connect(host=host, port=config.get('PORT') or 5432, dbname=config['NAME'],
                        user=config['USER'], password=config['PASSWORD'], autocommit=True,
                        connect_timeout=10, application_name='contract_invitation_worker',
                        **{k: v for k, v in config.get('OPTIONS', {}).items()
                           if k in {'sslmode','sslrootcert','sslcert','sslkey','channel_binding','options'}}) as listener:
                    listener.execute('LISTEN ' + jobs.CHANNEL)
                    self.stdout.write('Contract invitation worker listening. Ctrl+C stops it; queued work remains durable.')
                    attempts = 0
                    while True:
                        # LISTEN is installed BEFORE scanning, so no enqueue can
                        # be lost between startup recovery and the first wait.
                        count = jobs.drain(limit=options['limit'])
                        if count >= options['limit']:
                            # A bounded next batch, never a full history payload.
                            continue
                        # A running lease needs recovery after its deadline. With
                        # no pending work, notification timeouts perform no SQL.
                        outstanding = jobs.pending().exists()
                        while True:
                            noticed = next(listener.notifies(timeout=60, stop_after=1), None)
                            if noticed or outstanding:
                                break
            except KeyboardInterrupt:
                self.stdout.write('Stopped. Unfinished delivery requests remain in the ledger.')
                return
            except (psycopg.OperationalError, OperationalError):
                # A reconnect scans durable work again. Never print DSNs,
                # connection exception messages, credentials or provider bodies.
                connections.close_all()
                attempts += 1
                self.stderr.write('Database connection interrupted; reconnecting safely.')
                time.sleep(min(2 ** min(attempts, 5), 30))
