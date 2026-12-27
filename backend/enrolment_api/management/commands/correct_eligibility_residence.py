"""One controlled, audited correction of the linked Eligibility source answers.

The default is read-only. --apply is deliberately limited to the two answers
and expected old values in this approved Ayman case. It never opens or updates
an Extended ILR row, signed snapshot, document, or screening decision.
"""
import json

from django.core.management.base import BaseCommand, CommandError
from django.db import connections, transaction

from enrolment_api.eligibility_layout import detailed_education_question, read_published_version


AUDIT_TABLE = 'enrolment.eligibility_answer_corrections'
Q4 = 'resident_prev_3_years'
DETAIL = 'custom_over_the_last_three_years_have_you_lived'


class Command(BaseCommand):
    help = 'Inspect or apply the specifically approved, audited residence correction for learner 1638.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--actor', help='Named operator responsible for the approved correction.')

    def handle(self, *args, **options):
        actor = (options.get('actor') or '').strip()
        if options['apply'] and not actor:
            raise CommandError('--actor is required when applying a correction.')
        with transaction.atomic(using='enrolment'), connections['enrolment'].cursor() as cursor:
            cursor.execute('''SELECT a.id, a.layout_version, a.answers
                FROM enrolment.eligibility_learner_links l
                JOIN enrolment.eligibility_form a ON a.id=l.application_id
                WHERE l.learner_id=%s AND l.accepted_at IS NOT NULL
                FOR UPDATE OF a''', [1638])
            record = cursor.fetchone()
            if record is None or record[0] != 17:
                raise CommandError('The approved learner/application link has changed; no correction applied.')
            application_id, version, raw_answers = record
            answers = json.loads(raw_answers) if isinstance(raw_answers, str) else raw_answers
            publication = read_published_version(cursor, version)
            detailed = detailed_education_question((publication or {}).get('layout'))
            if not detailed or detailed.get('column') != DETAIL:
                raise CommandError('The authoritative detailed question does not match the approved field.')
            before = {Q4: answers.get(Q4), DETAIL: answers.get(DETAIL)}
            if before != {Q4: False, DETAIL: None}:
                raise CommandError(f'Answers changed or conflict with the approved baseline: {before!r}.')
            self.stdout.write(f'Learner 1638, application {application_id}, layout {version}: {before!r}')
            if not options['apply']:
                self.stdout.write('Read-only inspection. Add --apply and --actor to record the approved correction.')
                return
            cursor.execute(f'''CREATE TABLE IF NOT EXISTS {AUDIT_TABLE} (
                id bigserial PRIMARY KEY,
                application_id bigint NOT NULL,
                learner_id bigint NOT NULL,
                actor text NOT NULL,
                reason text NOT NULL,
                before_values jsonb NOT NULL,
                after_values jsonb NOT NULL,
                created_at timestamptz NOT NULL DEFAULT now()
            )''')
            after = {Q4: True, DETAIL: False}
            cursor.execute(f'''INSERT INTO {AUDIT_TABLE}
                (application_id, learner_id, actor, reason, before_values, after_values)
                VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb) RETURNING id''',
                [application_id, 1638, actor,
                 'User-approved correction: ordinary residence Yes; detailed full-time-education residence No.',
                 json.dumps(before), json.dumps(after)])
            audit_id = cursor.fetchone()[0]
            cursor.execute('''UPDATE enrolment.eligibility_form
                SET answers=jsonb_set(jsonb_set(answers, '{resident_prev_3_years}',
                    'true'::jsonb, true), '{custom_over_the_last_three_years_have_you_lived}',
                    'false'::jsonb, true)
                WHERE id=%s AND answers->'resident_prev_3_years'='false'::jsonb
                    AND (NOT answers ? %s OR answers->%s='null'::jsonb)
                RETURNING answers->'resident_prev_3_years',
                    answers->'custom_over_the_last_three_years_have_you_lived' ''',
                [application_id, DETAIL, DETAIL])
            changed = cursor.fetchone()
            if changed is None:
                raise CommandError('The source answers changed concurrently; correction rolled back.')
            self.stdout.write(f'Applied correction with audit event {audit_id}: Q4 Yes, detailed residence No.')
