"""Isolated PCP browser verification: real feature services, in-memory data only."""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from threading import RLock
from contextlib import ExitStack
from socketserver import ThreadingMixIn
from wsgiref.simple_server import make_server, WSGIServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
os.environ['DJANGO_SETTINGS_MODULE'] = 'programme_suitability.programme_change_test_settings'
os.environ['CURRICULUM_WARM'] = '0'
import django
django.setup()
from unittest.mock import patch
from django.core import signing
from django.core.handlers.wsgi import WSGIRequest
from django.db import connections
from django.http import JsonResponse
from django.urls import resolve
from django.utils import timezone
from programme_suitability.programme_change_test_runner import ProgrammeChangeRunner
from programme_suitability.test_pathways import PathwayTests, use_name_matching
from programme_suitability.pathway_catalogue import pcp, whole_pathway_configuration, freeze
from programme_suitability.models import Assessment
from programme_suitability.your_modules import capture_catalogue, KEY
from enrolment_api.skills_radar.catalogue import current_catalogues
from enrolment_api.models import ExtendedIlr
from enrolment_api.extended_ilr import _payload
from programme_delivery_sessions.models import DeliverySession, ProgrammeScheduleSync

ProgrammeChangeRunner(verbosity=0).setup_databases()
if '--cohort-pathways' in sys.argv:
    from programme_suitability.test_cohort_pathways import CohortPathwayTests
    case = CohortPathwayTests('test_legacy_learner_pin_is_not_silently_upgraded')
    case.setUp()
    case.publish()
else:
    case = PathwayTests('test_three_pathways_keep_six_credit_mandatory_rules')
    case.setUp()
    use_name_matching(case)
if '--whole-pathway' in sys.argv:
    whole = whole_pathway_configuration(case.config)
    from programme_suitability.modules_rules import available_modules
    for path in pcp(whole)['pathways']:
        for item in available_modules(path['modules']):
            item['title'] = case.modules[item['id']][0].name
    freeze(whole)
    case.config.clear(); case.config.update(whole)
case.row.modules_configuration = case.config
case.row.modules_configuration_version = 91
case.row.save()
case.draft.wizard_draft['skillsRadar'] = {'standardId': '', 'assessments': {}}
case.draft.wizard_draft['personalDetails']['currentPostcode'] = 'SW1A 1AA'
case.draft.wizard_draft['personalDetails']['country'] = 'United Kingdom'
case.draft.save()
for module, revision, delivery in case.modules.values():
    # Clearly isolated sessions, persisted in the production scheduling model.
    revision.source_curriculum = {'weeks': [{'id': 'week', 'components': [{'id': 'live', 'type': 'live_session', 'status': 'active'}]}]}
    revision.save()
    DeliverySession.objects.create(programme=case.programme, cohort=case.cohort, group=case.group, delivery=delivery,
        curriculum_revision=revision, source_key=str(delivery.pk), source_module_id=module.external_id,
        week_id='week', component_id='live', week_number=1, delivery_date='2027-02-09', title=module.name,
        status='active', date_basis='week_delivery', match_basis='component')
ProgrammeScheduleSync.objects.create(programme=case.programme, last_success_at=timezone.now())
layout = {'schemaVersion': 1, 'steps': [
    {'slug': 'programme-suitability', 'label': 'Programme Suitability', 'builtin': True, 'hidden': False, 'items': []},
    {'slug': 'skills-radar', 'label': 'Skills Radar', 'builtin': True, 'hidden': False, 'items': [{'key': 'block.skillsRadar', 'builtin': True, 'hidden': False, 'required': True}]},
    {'slug': 'your-modules', 'label': 'Your Modules', 'builtin': True, 'hidden': False, 'items': [{'key': 'block.yourModules', 'builtin': True, 'hidden': False}]},
    *[{'slug': slug, 'label': slug, 'builtin': True, 'hidden': True, 'items': []} for slug in (
        'introduction', 'before-you-begin', 'personal-details', 'ilr-details', 'ilr', 'cv-job', 'plr', 'inclusion', 'policies', 'contract-of-services', 'initial-assessments', 'next-steps')],
], 'programmeSuitability': case.row.configuration, 'programmeModules': case.config, KEY: capture_catalogue()}
layout['skillsRadarCatalogues'] = current_catalogues(layout)
for alias in ('default', 'enrolment'):
    with connections[alias].cursor() as cursor:
        cursor.execute('INSERT INTO enrolment.Wizard_Form_Layouts (id,"Layout","Scope") VALUES (%s,%s,%s)', [91, json.dumps(layout), 'default'])
        for field in ('Pinned_at', 'Submitted_at', 'Updated_at'):
            cursor.execute(f'ALTER TABLE enrolment.Wizard_Layout_Assignments ADD COLUMN "{field}" TEXT')
    connections[alias].connection.create_function('now', 0, lambda: timezone.now().isoformat())
account = SimpleNamespace(id=1, pk=1, is_active=True, role='learner', subject_type='learner', subject_id=case.source.pk, email=case.source.email)


def response(path, request):
    source = type(case.source).all_learners.get(pk=case.source.pk)
    if path == '/login_api/me/':
        return JsonResponse({'user': {'id': 1, 'role': 'learner', 'subjectType': 'learner', 'subjectId': source.pk,
            'email': source.email, 'displayName': 'Isolated PCP verification', 'learnerType': 'apprenticeship', 'hasPassword': True,
            'permissions': [], 'accessHome': '/learner/onboarding/programme-suitability', 'programmeStatus': 'Onboarding'}})
    if 'wizard-bootstrap' in path:
        board = {'user': {'id': str(source.pk), 'name': 'Isolated PCP verification', 'initials': 'QA'},
            'contact': {'email': source.email, 'dob': '', 'phone': '', 'address': ''},
            'programme': {'name': source.programme, 'cohort': source.cohort, 'status': 'Onboarding', 'onboardingStatus': 'Not started'},
            'reviews': [], 'documents': [], 'activity': []}
        return JsonResponse({'board': board, 'ilr': _payload(ExtendedIlr.objects.get(learner_id=source.pk)), 'ksbProfile': {'results': []}})
    if 'wizard-layout' in path:
        return JsonResponse({'layout': layout, 'version': 91, 'layoutToken': signing.dumps({'kind': 'apprenticeship', 'learnerId': source.pk, 'version': 91}, salt='enrolment.wizard-layout.learner-version')})
    if path.endswith('/enrollment-csrf/'):
        return JsonResponse({'csrfToken': 'isolated-preview-security-token-only'})
    if 'pending-signatures' in path:
        return JsonResponse({'results': [], 'count': 0})
    if path.endswith('/inclusion/'):
        return JsonResponse({'applicable': False, 'completed': False})
    if 'extended-ilr' in path and request.method == 'GET':
        return JsonResponse(_payload(ExtendedIlr.objects.get(learner_id=source.pk)))
    if path == '/__fixture__/complete-radar/':
        draft = ExtendedIlr.objects.get(learner_id=source.pk)
        draft.wizard_draft['skillsRadar']['assessments'] = {k['id']: {'ksbId': k['id'], 'level': 'never'} for k in pcp(case.config)['catalogueSnapshot']['records']}
        draft.save()
        return JsonResponse({'isolatedFixtureOnly': True})
    match = resolve(path)
    return match.func(request, *match.args, **match.kwargs)


database_refs = {alias: connections[alias] for alias in ('default', 'enrolment')}
for db in database_refs.values(): db.inc_thread_sharing()
lock = RLock()


def trace_database(execute, sql, params, many, context):
    # PostgreSQL's typed NULL is equivalent to NULL for this isolated reader.
    # Keep the real layout lookup and persistence; adapt only SQLite syntax.
    if 'Wizard_Form_Layouts' in sql:
        sql = sql.replace('NULL::text', 'NULL')
    try:
        return execute(sql, params, many, context)
    except Exception:
        if '::' in sql: print('SQLite dialect SQL:', sql, flush=True)
        import traceback
        traceback.print_exc()
        raise


def application(environ, start_response):
    request = WSGIRequest(environ)
    request.login_account, request.user, request._dont_enforce_csrf_checks = account, SimpleNamespace(is_authenticated=False), True
    with lock:
        for alias, db in database_refs.items(): connections[alias] = db
        try:
            with ExitStack() as stack:
                for db in database_refs.values(): stack.enter_context(db.execute_wrapper(trace_database))
                stack.enter_context(patch('programme_suitability.your_modules.published_layout', return_value=(91, layout)))
                stack.enter_context(patch('enrolment_api.wizard_progress.effective_layout', return_value=(91, layout)))
                result = response(request.path, request)
        except Exception as error:
            import traceback
            traceback.print_exc()
            result = JsonResponse({'error': str(error)}, status=500)
    start_response(f'{result.status_code} {result.reason_phrase}', list(result.items()))
    return [result.content]


class PreviewServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True
    request_queue_size = 64


port = 8043 if '--cohort-pathways' in sys.argv else 8042
print(f'Isolated PCP API ready on 127.0.0.1:{port}; no live connections.', flush=True)
with make_server('127.0.0.1', port, application, server_class=PreviewServer) as server:
    server.serve_forever()
