"""Default is a read-only inventory; never runs during migration/startup."""
import json

from django.core.management.base import BaseCommand, CommandError
from django.db import connections

from enrolment_api.personal_retirement import archive_and_retire, inspect


class Command(BaseCommand):
    help = 'Inspect, or explicitly archive and retire, Wizard_Personal_Details.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--drop', action='store_true')
        parser.add_argument('--expected-host')
        parser.add_argument('--expected-database')

    def handle(self, *args, **options):
        connection = connections['enrolment']
        if options['drop'] and not options['apply']:
            raise CommandError('--drop requires --apply and separate approval for the reviewed target.')
        if options['apply']:
            target = connection.settings_dict
            host = str(target.get('HOST') or '')
            database = str(target.get('NAME') or '')
            verified_neon = (host.replace('-pooler', '') == 'ep-delicate-lab-aqejxa89.c-8.us-east-1.aws.neon.tech'
                             and database == 'neondb')
            isolated = (host == '127.0.0.1' and str(target.get('PORT')) == '55439'
                        and database.startswith(('identity_retirement_', 'personal_restore_')))
            if not (verified_neon or isolated):
                raise CommandError('Only the verified Enrolment target or its isolated rehearsal is permitted.')
            if (not options['expected_host'] or not options['expected_database']
                    or options['expected_host'] != str(target.get('HOST') or '')
                    or options['expected_database'] != str(target.get('NAME') or '')):
                raise CommandError('Explicit expected host/database must match the connection before any write.')
            result = archive_and_retire(drop=options['drop'])
        else:
            with connection.cursor() as cursor:
                cursor.execute('BEGIN READ ONLY')
                try:
                    result = inspect()
                finally:
                    cursor.execute('ROLLBACK')
        self.stdout.write(json.dumps(result, sort_keys=True))
