"""Generate explicitly synthetic, development-only calendar review scenarios.

No database connections, learner mutation, external calendar or LMS calls.
"""
import json
import os
import sys
from copy import deepcopy
from datetime import datetime
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'backend'))
os.environ['DJANGO_SETTINGS_MODULE'] = 'personal_calendar.test_settings'
os.environ['CURRICULUM_WARM'] = '0'
os.environ['ENGLAND_HOLIDAY_AUTO_SYNC'] = '0'
import django
django.setup()

from personal_calendar.policy import UK, local_interval, policy
from personal_calendar.requirements import requirements
from personal_calendar.scheduling import options, monthly_options
from personal_calendar.recurring import rules, recurring_options

now = datetime(2027, 1, 1, 8, tzinfo=UK)
modules = [
    {'id': 'delivery-planning', 'academicModuleId': 'planning', 'name': 'Marketing Impact and Planning', 'start': '2027-02-01', 'end': '2027-06-20'},
    {'id': 'delivery-social', 'academicModuleId': 'social', 'name': 'Social Media', 'start': '2027-06-21', 'end': '2027-09-20'},
    {'id': 'delivery-martech', 'academicModuleId': 'martech', 'name': 'Marketing Technology', 'start': '2027-09-21', 'end': '2028-01-15'},
]
home = {'id': 'home', 'name': 'February 2027', 'start': '2027-02-01', 'end': '2028-01-31'}
scenarios = {}
for index, (key, title, assigned) in enumerate([
    ('provisional', 'Proposed schedule · Potential Prior Learning', [modules[0], modules[2]]),
    ('standard', 'No relevant prior learning · existing workflow applied', modules),
    ('reduced', 'Relevant prior learning · approved full exemption', [modules[0], modules[2]]),
    ('rescheduling', 'Applied amended decision · preferences need attention', modules),
]):
    academic = {'status': 'provisional' if index == 0 else 'approved', 'programmeId': 'synthetic-programme', 'confirmedProgrammeId': 'ME_L4',
        'programmeName': 'Marketing Executive Level 4 — synthetic learner', 'period': {'start': home['start'], 'end': home['end']},
        'homeCohort': home, 'deliveries': assigned, 'contingentDeliveries': [modules[1]] if index == 0 else [],
        'coach': {'name': 'Synthetic Skills Coach', 'email': 'coach@example.invalid'},
        'templates': {'coaching': {'id': 'synthetic-coaching', 'name': 'Monthly Coaching Meeting'}, 'progress': {'id': 'synthetic-progress', 'name': 'Progress Review'}},
        'issues': [], 'report': None if index == 0 else {'id': 1 if index < 3 else 2, 'version': 1 if index < 3 else 2, 'decision': 'standard' if index == 1 else 'adjusted'},
        'reductions': [{'moduleId': 'social', 'moduleTitle': 'Social Media', 'reducedHours': '120'}] if index == 2 else []}
    events = []
    for module in assigned:
        # Synthetic source occurrences: isolated preview only, never a normal fallback.
        for ordinal, day in enumerate([module['start'], module['start'][:8] + '20']):
            events.append({'id': f'{module["id"]}-{ordinal}', 'title': module['name'], 'moduleName': module['name'],
                'type': 'teaching', 'status': academic['status'], 'moduleId': module['academicModuleId'], 'deliveryId': module['id'],
                'start': f'{day}T09:00:00+00:00', 'end': f'{day}T11:30:00+00:00', 'cohortName': home['name'], 'groupName': 'G1',
                'organiser': {'name': 'Synthetic Tutor', 'email': 'tutor@example.invalid'}})
    required, contingent, issues = requirements(academic, now.date())
    availability = {r['id']: options(r, events, [], {}, now=now) for r in required}
    preferences = {}
    if key == 'rescheduling':
        start, end = local_interval('2027-02-20', '10:00', policy()['meeting_minutes'])
        preference = {'date': '2027-02-20', 'time': '10:00', 'start': start.isoformat(), 'end': end.isoformat(), 'status': 'needs_rescheduling'}
        preferences['coaching:2027-02'] = preference
        events.append({'id': 'coaching:2027-02', 'title': 'Monthly Coaching Meeting — needs rescheduling', 'type': 'coaching',
                       **preference, 'organiser': academic['coach'], 'booked': False})
    scenarios[key] = {'status': 'ready', 'revision': index + 1, 'contextKey': key, 'academic': academic, 'events': events,
        'schedulingRules': rules(academic), 'recurringPreferences': {}, 'recurringOptions': recurring_options(required, availability, preferences, 'marketing'),
        'requirements': [{**r, 'options': availability[r['id']]} for r in required], 'contingentRequirements': contingent,
        'preferences': preferences, 'monthlyDays': monthly_options(required, availability), 'monthlyDay': 20 if preferences else None,
        'monthlyTime': '10:00' if preferences else '', 'pendingRequirementIds': [r['id'] for r in required],
        'preferencesComplete': False, 'reconciliationRequired': False, 'scheduleUpdated': key in ('standard', 'rescheduling'),
        'sessionCoverageComplete': True, 'issues': issues,
        'changeSummary': {'restoredModules': ['social'] if index in (1, 3) else [], 'changedDeliveries': [], 'preserved': [], 'affected': list(preferences), 'added': [], 'superseded': []}}
path = root / 'frontend/src/features/personal-calendar/__preview__/scenarios.json'
path.parent.mkdir(exist_ok=True)
path.write_text(json.dumps(scenarios, ensure_ascii=False), encoding='utf-8')
print('Generated four explicitly synthetic development scenarios; no databases accessed.')
