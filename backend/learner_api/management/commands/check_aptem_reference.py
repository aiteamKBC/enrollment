"""Report reference coverage and staleness without exposing learner identifiers."""
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import connections
from django.utils import timezone

from learner_api.aptem_status import LOOKUP_ID_SQL


class Command(BaseCommand):
    help = 'Report missing and stale Aptem reference statuses. Performs a single read-only query.'

    def add_arguments(self, parser):
        parser.add_argument('--max-age-hours', type=int, required=True)

    def handle(self, **options):
        hours = options['max_age_hours']
        if not 1 <= hours <= 8760:
            raise CommandError('Provide a freshness window of 1 to 8760 hours.')
        cutoff = timezone.now() - timedelta(hours=hours)
        with connections['enrolment'].cursor() as cursor:
            cursor.execute(f'''WITH linked AS (
                SELECT DISTINCT {LOOKUP_ID_SQL} AS aptem_id FROM enrolment."Created_users"
            )
            SELECT count(*) AS linked,
                   count(*) FILTER (WHERE a."ID" IS NULL) AS missing,
                   count(*) FILTER (WHERE a.refreshed_at < %s) AS stale,
                   min(a.refreshed_at), max(a.refreshed_at)
            FROM linked
            LEFT JOIN enrollment_reference.aptem_status a ON a."ID" = linked.aptem_id
            WHERE linked.aptem_id IS NOT NULL''', [cutoff])
            linked, missing, stale, oldest, latest = cursor.fetchone()
        self.stdout.write(f'Linked IDs: {linked}, missing: {missing}, stale: {stale} (window: {hours} hours).')
        self.stdout.write(f'Oldest refresh: {oldest or "none"}, most recent refresh: {latest or "none"}.')
