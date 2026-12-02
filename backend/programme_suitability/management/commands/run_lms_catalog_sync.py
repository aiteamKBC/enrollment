"""Poll due LMS-linked programmes from a dedicated server-side process."""
import logging
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from programme_suitability.catalog_sync import due


logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Run persistent LMS catalogue synchronisation scheduling.'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true')
        parser.add_argument('--poll-seconds', type=int, default=60)

    def handle(self, *args, **options):
        poll_seconds = options['poll_seconds']
        if poll_seconds < 15:
            raise ValueError('Polling must be at least 15 seconds.')
        while True:
            close_old_connections()
            try:
                due()
            except Exception:
                logger.exception('LMS catalogue sync scheduler pass failed')
                if options['once']:
                    raise
            finally:
                close_old_connections()
            if options['once']:
                return
            time.sleep(poll_seconds)
