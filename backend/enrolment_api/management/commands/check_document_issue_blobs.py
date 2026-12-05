"""Inspect old issued-document blobs for missing database references."""
from datetime import timedelta
import re

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections
from django.utils import timezone

from learner_api.evidence_storage import _service_client, azure_configured

ISSUE_BLOB = re.compile(r'issued-v1/[0-9a-f-]{36}/(?:unsigned|[0-9a-f-]{36})\.pdf\Z')


class Command(BaseCommand):
    help = 'Count aged, unreferenced issued PDF blobs. This check is read-only.'

    def add_arguments(self, parser):
        parser.add_argument('--min-age-hours', type=int, required=True)
        parser.add_argument('--limit', type=int, default=1000)
        parser.add_argument('--continuation-token', help='Resume a previous scan.')

    def handle(self, *args, **options):
        limit, age = options['limit'], options['min_age_hours']
        if not 1 <= limit <= 5000 or not 1 <= age <= 24 * 366 * 10:
            raise CommandError('Provide a limit of 1–5000 and a positive age in hours of up to ten years.')
        if not azure_configured():
            raise CommandError('Issued-document storage is unavailable.')
        container = settings.AZURE_ENROLMENT_DOCS_CONTAINER
        cutoff = timezone.now() - timedelta(hours=age)
        blobs = _service_client().get_container_client(container).list_blobs(name_starts_with='issued-v1/', results_per_page=limit)
        pages = blobs.by_page(continuation_token=options.get('continuation_token'))
        scan = list(next(pages, ()))
        aged = [blob.name for blob in scan if ISSUE_BLOB.fullmatch(blob.name) and blob.last_modified < cutoff]
        with connections['enrolment'].cursor() as cursor:
            cursor.execute('''SELECT count(*) FROM (SELECT unsigned_blob AS blob FROM enrolment."Document_Issues"
                WHERE container=%s AND unsigned_blob=ANY(%s)
                UNION SELECT e.derivative_blob FROM enrolment."Document_Issue_Events" e
                JOIN enrolment."Document_Issues" i ON i.id=e.issue_id WHERE i.container=%s AND e.derivative_blob=ANY(%s)
            ) referenced''', [container, aged, container, aged])
            referenced = cursor.fetchone()[0]
        self.stdout.write(f'Scanned {len(scan)} blobs. Aged issued PDFs: {len(aged)}. Unreferenced candidates: {len(aged) - referenced}.')
        if pages.continuation_token:
            self.stdout.write(f'Continuation token: {pages.continuation_token}')
