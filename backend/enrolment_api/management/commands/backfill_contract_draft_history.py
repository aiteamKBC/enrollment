"""Guarded one-time snapshot of the existing Contract Builder revision 1."""
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import connections, transaction

from enrolment_api.contracts import template_management
from enrolment_api.document_templates.models import TemplateDraft
from enrolment_api.document_templates.registry import digest


class Command(BaseCommand):
    help = 'Verify and optionally capture the exact existing contract draft revision 1.'

    def add_arguments(self, parser):
        parser.add_argument('--expected-sha256', required=True)
        parser.add_argument('--apply', action='store_true',
                            help='Insert the immutable baseline and link the active row.')

    def handle(self, *args, **options):
        expected = options['expected_sha256']
        if not re.fullmatch(r'[0-9a-f]{64}', expected):
            raise CommandError('Expected SHA-256 must contain 64 lowercase hex characters.')
        db = connections[template_management.DB]
        if db.vendor != 'postgresql':
            raise CommandError('Contract history backfill requires PostgreSQL.')
        if options['apply'] and '-pooler' in str(db.settings_dict.get('HOST', '')):
            raise CommandError('Use a reviewed direct PostgreSQL connection for backfill.')
        if options['apply']:
            try:
                result = template_management.capture_baseline(expected_hash=expected)
            except Exception as exc:
                raise CommandError('Baseline capture failed; no revision was advanced.') from exc
            self.stdout.write(f"Baseline recorded: revision {result['revision']} hash {result['contentHash']}")
            return
        with transaction.atomic(using=template_management.DB):
            with db.cursor() as cursor:
                cursor.execute('SET TRANSACTION READ ONLY')
            draft = TemplateDraft.objects.using(template_management.DB).get(pk=template_management.KEY)
            actual = digest(draft.content)
            if draft.revision != 1 or draft.base_version != 'new' or actual != expected:
                raise CommandError('The current draft does not match the approved revision 1 baseline.')
            self.stdout.write(f'Revision 1 verified: {actual}. No database changes made.')
