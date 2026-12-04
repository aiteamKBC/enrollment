"""Review one legacy plan; apply requires an administrator and preview hash."""
import json
from django.core.management.base import BaseCommand, CommandError
from programme_suitability.models import SuitabilityRplReport
from programme_suitability.approved_plan import reconciliation_preview, reconcile_finalised_plan, PlanApplicationError


class Command(BaseCommand):
    help = 'Preview reconciliation of one finalised report. Read-only unless --apply is explicitly supplied.'

    def add_arguments(self, parser):
        parser.add_argument('--report-id', type=int, required=True)
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--actor-id', type=int)
        parser.add_argument('--expected-hash', default='')
        parser.add_argument('--reason', default='')

    def handle(self, *args, **options):
        try:
            if options['apply']:
                result = reconcile_finalised_plan(options['report_id'], actor=options['actor_id'],
                    expected_hash=options['expected_hash'], reason=options['reason'])
            else:
                result = reconciliation_preview(SuitabilityRplReport.objects.get(pk=options['report_id']))
            self.stdout.write(json.dumps(result, default=str, indent=2))
        except (SuitabilityRplReport.DoesNotExist, PlanApplicationError) as exc:
            raise CommandError(str(exc)) from exc
