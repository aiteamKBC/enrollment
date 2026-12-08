"""Explicitly refresh our own actual-session mirror, never LMS records."""
from django.core.management.base import BaseCommand, CommandError
from programme_suitability.catalog_models import CatalogProgramme
from personal_calendar.sessions import sync
from personal_calendar.views import ready


class Command(BaseCommand):
    help = 'Read local Programme Structure sessions into the optional Enrolment calendar audit snapshot. Never connects to LMS.'

    def add_arguments(self, parser):
        parser.add_argument('--programme', help='Local programme UUID; omit to refresh LMS-linked programmes.')

    def handle(self, *args, **options):
        if not ready():
            raise CommandError('Personal calendar storage migration is awaiting separate approval.')
        programmes = CatalogProgramme.objects.filter(source_system='lms', archived_at__isnull=True)
        if options['programme']:
            programmes = programmes.filter(pk=options['programme'])
        failures = 0
        for programme in programmes:
            try:
                result = sync(programme)
                self.stdout.write(f'{programme.code}: {result["count"]} actual sessions mirrored.')
            except ValueError as error:
                failures += 1
                self.stderr.write(f'{programme.code}: {getattr(error, "code", "session_source_unavailable")}; previous snapshot retained.')
        if failures:
            raise CommandError(f'{failures} programme session mirrors could not be refreshed.')
