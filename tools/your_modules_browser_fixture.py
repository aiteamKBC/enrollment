"""Loopback-only UI fixture using the disposable PG runner and real GET/validator.

Not an application endpoint. No credentials, Graph, LMS or shared-database writes.
The calendar panel is deliberately unavailable in this Step 9-only rehearsal.
"""
import inspect
import json
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


def serve():
    from django.test import RequestFactory
    from django.db import connections
    from enrolment_api.models import ExtendedIlr
    from enrolment_api.skills_radar.test_cohort_coverage import weight
    from programme_suitability.test_your_modules_integration import YourModulesIntegrationTests
    from programme_suitability.catalog_models import CatalogCohort, CatalogGroup, CatalogDelivery
    from programme_suitability.your_modules import your_modules, learner_data
    from programme_suitability.your_modules_proposal import context, validate
    case = YourModulesIntegrationTests()
    case.setUp()
    soft = {'K1': weight(0, 1), 'B1': weight(0, 1)}
    fixed, _ = case.delivery('FIXED', 'Foundations', ('K1', 'B1'), weights=soft)
    omitted, _ = case.delivery('OMITTED', 'Prior-learning module')
    analysis, ar = case.delivery('ANALYSIS', 'Analysis', ('K1', 'B1'), weights=soft)
    practice, pr = case.delivery('PRACTICE', 'Applied practice', ('K1', 'B1'), weights=soft)
    for module, start, end in ((fixed, '2027-02-03', '2027-06-09'), (omitted, '2027-06-16', '2027-10-12'),
            (analysis, '2027-10-13', '2028-01-26'), (practice, '2028-02-02', '2028-05-30')):
        CatalogDelivery.objects.filter(module=module).update(start_date=start, end_date_override=end)
    case.cohort.training_end_date = date(2028, 6, 30)
    case.cohort.save(update_fields=['training_end_date'])
    others = []
    for name, start in (('Other intake', date(2026, 9, 1)), ('Later intake', date(2027, 4, 1))):
        cohort = CatalogCohort.objects.create(programme=case.programme, name=name, start_date=start,
            training_end_date=date(2028, 6, 30), epa_period=0, epa_unit='months')
        others.append(CatalogGroup.objects.create(cohort=cohort, name=name, weekday=2, start_time='09:00', end_time='10:00'))
    ids = {}
    for key, module, revision, group, start, end in (
        ('analysis', analysis, ar, others[0], '2027-06-15', '2027-10-04'),
        ('duplicate', analysis, ar, others[0], '2027-06-16', '2027-10-05'),
        ('practice', practice, pr, others[1], '2027-09-27', '2028-01-23'),
        ('gap', analysis, ar, others[0], '2027-10-20', '2028-01-30'),
        ('outside', analysis, ar, others[0], '2027-06-15', '2029-01-01')):
        group = CatalogGroup.objects.create(cohort=group.cohort, name=f'{key} delivery group',
            weekday=2, start_time='09:00', end_time='10:00')
        ids[key] = str(CatalogDelivery.objects.create(group=group, module=module, module_revision=revision,
            start_date=start, end_date_override=end).pk)
    draft = case.draft.copy()
    draft['skillsRadar']['assessments']['st0612-v1-0-K2'] = {'level': 'mastery'}
    ExtendedIlr.objects.filter(learner_id=case.user.pk).update(wizard_draft=draft)
    case.atomic.__exit__(None, None, None)
    case._cleanups.clear()
    layout = {'steps': [{'items': [{'key': 'block.yourModules'}]}]}
    stopped = False
    counts = {'reads': 0, 'saves': 0}
    actual = Path('private/your-modules-step9/actual-catalogue-response.json')

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, data, status=200):
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

        def do_GET(self):
            if self.path == '/fixture/state':
                row = ExtendedIlr.objects.get(learner_id=case.user.pk)
                return self.reply(dict(learnerId=case.user.pk, draft=row.wizard_draft, ids=ids, counts=counts))
            if '/your-modules/' in self.path:
                counts['reads'] += 1
                if '/1631/' in self.path and actual.exists():
                    return self.reply(json.loads(actual.read_text()))
                request = RequestFactory().get(self.path)
                with patch('programme_suitability.views.learner_record', return_value=case.user), \
                        patch('programme_suitability.your_modules.published_layout', return_value=(7, layout)):
                    response = inspect.unwrap(your_modules)(request, 'apprenticeship', case.user.pk)
                return self.reply(json.loads(response.content), response.status_code)
            if '/cohort-curriculum-review/' in self.path:
                return self.reply({'status': 'none'})
            return self.reply({'status': 'unavailable', 'message': 'Calendar is outside this isolated Step 9 UI verification.'})

        def do_PUT(self):
            if self.path != '/fixture/save':
                return self.reply({'error': 'Not permitted'}, 405)
            payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            data = learner_data('apprenticeship', case.user.pk, require_layout=False)
            state = context('apprenticeship', case.user.pk, data)
            proposal = validate(data, state, payload['draft']['yourModulesProposal'])
            row = ExtendedIlr.objects.get(learner_id=case.user.pk)
            row.wizard_draft = {**row.wizard_draft, **payload['draft'], 'yourModulesProposal': proposal}
            row.save(update_fields=['wizard_draft'])
            counts['saves'] += 1
            return self.reply({'draft': row.wizard_draft})

        def do_POST(self):
            nonlocal stopped
            if self.path == '/fixture/stop':
                stopped = True
                return self.reply({'stopped': True})
            return self.reply({'error': 'Not permitted'}, 405)

    server = HTTPServer(('127.0.0.1', 8881), Handler)
    print('ISOLATED_YOUR_MODULES_UI_READY 127.0.0.1:8881', flush=True)
    try:
        while not stopped:
            server.handle_request()
    finally:
        server.server_close()
        connections.close_all()
