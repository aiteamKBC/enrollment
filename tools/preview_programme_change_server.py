"""Offline, in-memory feature verification. Never loads .env or a live DB.

Existing production feature views run against isolated test learners/catalogue.
Only authentication/bootstrap/unrelated service envelopes are fixture adapters.
No academic workflow, programme-change or scheduling response is mocked.
"""
import io
import json
import os
import sys
from datetime import datetime, timezone as utc
from pathlib import Path
from types import SimpleNamespace
from wsgiref.simple_server import make_server, WSGIServer
from socketserver import ThreadingMixIn
from threading import RLock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
os.environ['DJANGO_SETTINGS_MODULE'] = 'programme_suitability.programme_change_test_settings'
os.environ['CURRICULUM_WARM'] = '0'
import django
django.setup()
from unittest.mock import patch
from django.core import signing
from django.db import connections
from django.http import JsonResponse
from django.core.handlers.wsgi import WSGIRequest
from django.urls import resolve
from django.core.serializers.json import DjangoJSONEncoder
from programme_suitability.programme_change_test_runner import ProgrammeChangeRunner
from programme_suitability.test_programme_change import ProgrammeChangeTests
from programme_suitability.catalog_models import CatalogModule, CatalogModuleRevision, CatalogGroup, CatalogDelivery, CatalogKsb, CatalogSourceLink
from programme_suitability.models import Assessment
from programme_suitability.modules_configuration import defaults as module_defaults
from programme_suitability.configuration import defaults
from programme_suitability.your_modules import capture_catalogue, KEY
from enrolment_api.skills_radar.module_impact import _leaves
from enrolment_api.skills_radar.catalogue import initial
from enrolment_api.models import ExtendedIlr
from enrolment_api.extended_ilr import _payload
from programme_delivery_sessions.models import DeliverySession, ProgrammeScheduleSync
from enrollment_service.lms_catalogue_source import SOURCE_BRANCH_ID, SOURCE_PROJECT_ID

ProgrammeChangeRunner(verbosity=0).setup_databases()
case = ProgrammeChangeTests('test_get_cancel_and_same_programme_are_read_only')
case.setUp()
config = module_defaults()
for code in ('ME_L4', 'MM_L6'):
    programme, cohort = case.programmes[code], case.cohorts[code]
    programme.source_system, programme.external_id = 'lms', programme.code
    programme.save()
    group = CatalogGroup.objects.create(cohort=cohort, name='Isolated Group 1', weekday=2, start_time='09:00', end_time='11:30')
    definitions = initial(code)['records'][:2]
    ksbs = [CatalogKsb.objects.create(programme=programme, code=k['code'], kind=k['kind'], description=k['description'],
        standard=k['id'].split('-v')[0].upper(), standard_version=k['id'].split('-v')[1].rsplit('-', 1)[0].replace('-', '.')) for k in definitions]
    for index, academic in enumerate(_leaves(next(p for p in config['programmes'] if p['id'] == code)['modules'])):
        module = CatalogModule.objects.create(programme=programme, name=academic['title'], weeks=20,
            source_system='lms', external_id=f'isolated-{code}-{index}')
        CatalogSourceLink.objects.create(source_system='lms', source_project_id=SOURCE_PROJECT_ID, source_branch_id=SOURCE_BRANCH_ID,
            source_entity_type='module_template', source_entity_id=module.external_id, local_entity_type='module_template', local_record_id=module.pk,
            accepted_fingerprint='isolated', last_synced_at=datetime.now(utc.utc))
        revision = CatalogModuleRevision.objects.create(module=module, number=1, name=module.name, weeks=20,
            ksbs=[{'id': str(k.pk), 'description': k.description, 'mapping_weight': {'hard_count': 1, 'mapping_count': 1, 'hard_weight': '10', 'total_weight': '10'}} for k in ksbs],
            source_curriculum={'weeks': [{'id': f'{index}-week', 'components': [{'id': f'{index}-live', 'type': 'live_session', 'status': 'active'}]}]})
        delivery = CatalogDelivery.objects.create(group=group, module=module, module_revision=revision, start_date=f'2027-0{2 + index}-01')
        DeliverySession.objects.create(programme=programme, cohort=cohort, group=group, delivery=delivery, curriculum_revision=revision,
            source_module_id=module.external_id, week_id=f'{index}-week', component_id=f'{index}-live', week_number=1,
            source_key=f'{code}-{index}', delivery_date=f'2027-0{2 + index}-09', title=f'{module.name} — isolated teaching',
            status='active', date_basis='week_delivery', match_basis='component')
    ProgrammeScheduleSync.objects.create(programme=programme, source_branch_id=SOURCE_BRANCH_ID, last_success_at=datetime.now(utc.utc))
layout = {'schemaVersion': 1, 'steps': [
    {'slug': 'programme-suitability', 'label': 'Programme Suitability', 'builtin': True, 'hidden': False, 'items': []},
    {'slug': 'skills-radar', 'label': 'Skills Radar', 'builtin': True, 'hidden': False, 'items': [{'key': 'block.skillsRadar', 'builtin': True, 'hidden': False, 'required': True}]},
    {'slug': 'your-modules', 'label': 'Your Modules', 'builtin': True, 'hidden': False, 'items': [{'key': 'block.yourModules', 'builtin': True, 'hidden': False}]},
    *[{'slug': slug, 'label': slug, 'builtin': True, 'hidden': True, 'items': []} for slug in (
        'introduction', 'before-you-begin', 'personal-details', 'ilr-details', 'ilr', 'cv-job', 'plr',
        'inclusion', 'policies', 'contract-of-services', 'initial-assessments', 'next-steps')],
], 'programmeSuitability': defaults(), 'programmeModules': config,
    'skillsRadarCatalogues': {code: initial(code) for code in ('ME_L4', 'MM_L6', 'APM_L4', 'PCP_L6')}, KEY: capture_catalogue()}
for alias in ('default', 'enrolment'):
    with connections[alias].cursor() as cursor:
        cursor.execute('INSERT INTO enrolment.Wizard_Form_Layouts (id,"Layout","Scope") VALUES (%s,%s,%s)', [91, json.dumps(layout), 'default'])
case.row.modules_configuration, case.row.modules_configuration_version = config, 91
case.row.save()
account = SimpleNamespace(id=1, pk=1, is_active=True, role='learner', subject_type='learner', subject_id=case.source.pk, email=case.source.email)


def response(path, request):
    source = type(case.source).all_learners.get(pk=case.source.pk)
    if path == '/login_api/me/':
        return JsonResponse({'user': {'id': 1, 'role': 'learner', 'subjectType': 'learner', 'subjectId': source.pk,
            'email': source.email, 'displayName': source.username, 'learnerType': 'apprenticeship', 'hasPassword': True,
            'permissions': [], 'accessHome': '/learner/onboarding/programme-suitability', 'programmeStatus': 'Onboarding'}})
    if 'wizard-bootstrap' in path:
        board = {'user': {'id': str(source.pk), 'name': source.username, 'initials': 'QA'},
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
    if path == '/__fixture__/complete-new-radar/':
        row = Assessment.objects.get(learner_id=source.pk)
        draft = ExtendedIlr.objects.get(learner_id=source.pk)
        draft.wizard_draft['skillsRadar']['assessments'] = {k['id']: {'ksbId': k['id'], 'level': 'never'} for k in initial(row.selected_programme)['records']}
        draft.save()
        from programme_suitability.allocation_service import acknowledge_cohort_review
        acknowledge_cohort_review(source.pk, 'skillsRadar', row.review['cohortReview']['current']['cohortId'])
        return JsonResponse({'isolatedFixtureOnly': True})
    match = resolve(path)
    return match.func(request, *match.args, **match.kwargs)


database_refs = {alias: connections[alias] for alias in ('default', 'enrolment')}
for db in database_refs.values():
    db.inc_thread_sharing()
database_lock = RLock()


def application(environ, start_response):
    request = WSGIRequest(environ)
    request.login_account, request.user, request._dont_enforce_csrf_checks = account, SimpleNamespace(is_authenticated=False), True
    with database_lock:
        for alias, db in database_refs.items():
            connections[alias] = db
        try:
            # The standard helper uses PostgreSQL JSON projection syntax; keep
            # the same immutable fixture publication in this SQLite adapter.
            with patch('programme_suitability.your_modules.published_layout', return_value=(91, layout)):
                result = response(request.path, request)
        except Exception as error:
            import traceback
            traceback.print_exc()
            result = JsonResponse({'error': str(error)}, status=500)
    start_response(f'{result.status_code} {result.reason_phrase}', list(result.items()))
    return [result.content]


(ROOT / 'private/programme-change-preview-ready.json').write_text(json.dumps({'isolated': True, 'port': 8041, 'learnerId': case.source.pk}))
print('Isolated in-memory programme-change API ready on 127.0.0.1:8041; no live connections.', flush=True)
class PreviewServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True
    # The real page hydrates many independent resources at once. Keep the local
    # fixture listener from dropping connections at WSGIServer's default backlog.
    request_queue_size = 64


with make_server('127.0.0.1', 8041, application, server_class=PreviewServer) as server:
    server.serve_forever()
