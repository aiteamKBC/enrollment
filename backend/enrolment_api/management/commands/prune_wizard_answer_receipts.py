"""Bounded, opt-in cleanup for expired wizard mutation receipts."""
from django.core.management.base import BaseCommand, CommandError
from django.db import connections

from ...answer_revisions import RECEIPT_RETENTION_DAYS


class Command(BaseCommand):
    help = 'Report or delete one bounded batch of expired wizard mutation receipts.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Persist the deletion.')
        parser.add_argument('--batch-size', type=int, default=500)

    def handle(self, *args, **options):
        size = options['batch_size']
        if not 1 <= size <= 5000:
            raise CommandError('Batch size must be between 1 and 5000.')

        with connections['enrolment'].cursor() as cursor:
            if options['apply']:
                cursor.execute('''WITH expired AS (
                    SELECT learner_kind, learner_id, actor, mutation_id
                    FROM enrolment."Wizard_Answer_Mutations"
                    WHERE accepted_at < statement_timestamp() - make_interval(days => %s)
                    ORDER BY accepted_at LIMIT %s FOR UPDATE SKIP LOCKED
                ) DELETE FROM enrolment."Wizard_Answer_Mutations" m USING expired e
                  WHERE (m.learner_kind,m.learner_id,m.actor,m.mutation_id) =
                        (e.learner_kind,e.learner_id,e.actor,e.mutation_id)''', [RECEIPT_RETENTION_DAYS, size])
                count = cursor.rowcount
                self.stdout.write(f'Removed {count} expired receipts in this batch.')
            else:
                cursor.execute('''SELECT count(*) FROM (
                    SELECT 1 FROM enrolment."Wizard_Answer_Mutations"
                    WHERE accepted_at < statement_timestamp() - make_interval(days => %s)
                    ORDER BY accepted_at LIMIT %s
                ) expired''', [RECEIPT_RETENTION_DAYS, size])
                self.stdout.write(f'{cursor.fetchone()[0]} expired receipts eligible in a batch of up to {size}.')
