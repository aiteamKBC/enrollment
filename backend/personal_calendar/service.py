from copy import deepcopy
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from programme_suitability.rpl_review import digest
from . import academic
from . import sessions
from .models import LearningCalendar, LearningCalendarRevision
from .policy import UK, local_interval, policy, draft_times
from .requirements import requirements, coaching_period
from .scheduling import reconcile, options, monthly_options
from .notifications import schedule_notification


class CalendarConflict(ValueError):
    pass


def build(kind, learner_id, *, now=None, provider=None):
    now = now or timezone.now().astimezone(UK)
    resolved = academic.resolve(kind, learner_id, today=now.date())
    if resolved['status'] == 'unavailable':
        return {'status': 'unavailable', 'academic': resolved, 'events': [], 'requirements': []}
    teaching, original, session_issues, session_fingerprint = sessions.project(resolved)
    if any(issue.get('code') in {'proposal_pending', 'proposal_incomplete', 'delivery_changed'} for issue in resolved.get('issues', [])):
        session_issues.append({'code': 'academic_schedule_incomplete', 'message': 'Some proposed module delivery choices are pending. Teaching conflict checks are incomplete until the existing selections are resolved.'})
    scope = coaching_period(resolved)
    snapshot = {**resolved, 'sessionFingerprint': session_fingerprint, 'teaching': teaching, 'coachingPeriod': scope}
    academic_key = digest(snapshot)
    saved = LearningCalendar.objects.filter(learner_kind=kind, learner_id=learner_id).first()
    required, contingent, issues = requirements(resolved, now.date())
    preferences, summary = reconcile(saved.preferences if saved else {}, required, teaching, now=now, provider=provider, coaching_scope=scope or {})
    availability = {item['id']: options(item, teaching, original if resolved['status'] != 'approved' else [], preferences, now=now, provider=provider) for item in required}
    needed = []
    for item in required:
        preference = preferences.get(item['id']) or {}
        if not preference or preference.get('status') in ('needs_rescheduling', 'superseded'):
            needed.append(item['id'])
        if not item.get('organiser', {}).get('email'):
            issues.append({'code': 'organiser_missing', 'requirementId': item['id'], 'message': 'The assigned Skills Coach is not available. These are unverified preferences for staff review.'})
        if not item.get('template'):
            issues.append({'code': 'review_template_unavailable', 'requirementId': item['id'], 'message': 'The applicable programme review template is not uniquely available. Staff review is required.'})
    by_id = {item['id']: item for item in required}
    support_events = []
    for key, value in preferences.items():
        if value.get('status') == 'superseded' or not value.get('start'):
            continue
        requirement = by_id.get(key) or value.get('requirement') or {}
        support_events.append({'id': key, 'title': requirement.get('title', key), 'type': requirement.get('type', 'progress'),
            'start': value['start'], 'end': value['end'], 'status': value['status'], 'organiser': requirement.get('organiser'),
            'moduleId': requirement.get('moduleId'), 'deliveryId': requirement.get('deliveryId'), 'provisional': True, 'booked': False})
    previous_modules = {item['academicModuleId'] for item in (saved.academic_snapshot.get('deliveries', []) if saved else [])}
    current_modules = {item['academicModuleId'] for item in resolved['deliveries']}
    old_deliveries = {item['academicModuleId']: item['id'] for item in (saved.academic_snapshot.get('deliveries', []) if saved else [])}
    summary.update(restoredModules=sorted(current_modules - previous_modules) if saved else [],
                   changedDeliveries=[item['academicModuleId'] for item in resolved['deliveries'] if item['academicModuleId'] in old_deliveries and old_deliveries[item['academicModuleId']] != item['id']],
                   approvedReductions=resolved.get('reductions', []))
    changed = bool(saved and saved.academic_fingerprint != academic_key)
    summary['academicChanged'] = changed
    notification = schedule_notification(saved, snapshot, required, summary, now.date())
    snapshot['_scheduleNotification'] = notification
    # Unknown actual teaching coverage cannot establish conflict-free preferences.
    if session_issues:
        for choices in availability.values():
            for slots in choices.values():
                for slot in slots:
                    slot['verified'] = False
                    slot['compatibleWithOriginal'] = False
    return {'status': 'ready', 'revision': saved.revision if saved else 0,
            'contextKey': digest({'academic': academic_key, 'policy': policy(), 'date': now.date().isoformat()}),
            'academicFingerprint': academic_key, 'academic': resolved, 'snapshot': snapshot, 'coachingPeriod': scope,
            'integration': 'not_connected', 'availability': 'unverified', 'timezone': 'Europe/London', 'policy': policy(),
            'events': teaching + support_events, 'requirements': [{**item, 'options': availability[item['id']]} for item in required],
            'contingentRequirements': contingent, 'monthlyDays': monthly_options(required, availability),
            'preferences': preferences, 'monthlyDay': saved.monthly_day if saved else None, 'monthlyTime': saved.monthly_time if saved else '',
            'issues': issues + session_issues, 'sessionCoverageComplete': not session_issues,
            'pendingRequirementIds': needed, 'preferencesComplete': not needed,
            'calendarRevealed': bool(saved and saved.revealed_at) or not needed,
            'reconciliationRequired': not saved or bool(saved.academic_fingerprint != academic_key or saved.preferences != preferences
                or saved.academic_snapshot.get('_scheduleNotification') != notification),
            'changeSummary': summary, 'scheduleNotification': notification,
            'scheduleUpdated': bool(notification and not notification.get('acknowledged'))}


def save(kind, learner_id, body, actor):
    if not isinstance(body, dict) or set(body) - {'revision', 'contextKey', 'action', 'preferences', 'monthlyDay', 'monthlyTime'}:
        raise ValueError('Provide only calendar preference fields.')
    if type(body.get('revision')) is not int or body.get('action') not in ('save', 'reconcile', 'acknowledge_update'):
        raise ValueError('Reload the learning calendar before saving.')
    with transaction.atomic():
        stored = LearningCalendar.objects.select_for_update().filter(learner_kind=kind, learner_id=learner_id).first()
        current = build(kind, learner_id)
        if current['status'] != 'ready' or body.get('contextKey') != current['contextKey']:
            raise CalendarConflict('The academic schedule changed. Reload the calendar before saving preferences.')
        if body['revision'] != current['revision']:
            if body['action'] == 'reconcile' and not current['reconciliationRequired']:
                return current
            raise CalendarConflict('Another preference change was saved. Reload before trying again.')
        preferences = deepcopy(current['preferences'])
        if body['action'] == 'acknowledge_update' and current['snapshot'].get('_scheduleNotification'):
            current['snapshot']['_scheduleNotification']['acknowledged'] = True
        day, clock = current['monthlyDay'], current['monthlyTime']
        if body['action'] == 'save':
            raw = body.get('preferences')
            required = {item['id']: item for item in current['requirements']}
            if not isinstance(raw, dict) or set(raw) - set(required):
                raise ValueError('Choose preferences for the current support meeting requirements only.')
            day, clock = body.get('monthlyDay'), body.get('monthlyTime', '')
            if day is not None and (type(day) is not int or not 20 <= day <= 31):
                raise ValueError('The recurring day must be between 20 and 31.')
            if clock and (not isinstance(clock, str) or clock not in draft_times()):
                raise ValueError('Enter a valid preferred UK time.')
            for key, value in raw.items():
                requirement = required[key]
                if not isinstance(value, dict) or set(value) != {'date', 'time'}:
                    raise ValueError('Each preference needs an explicit date and time.')
                if not all(isinstance(value[field], str) for field in ('date', 'time')):
                    raise ValueError('Each preference needs an explicit date and time.')
                if requirement['type'] == 'coaching' and (day is None or value['date'][-2:] != str(day)):
                    raise ValueError('Monthly preferences must use the explicitly selected recurring day.')
                # Validate against teaching independently of OLD preferences;
                # check the whole newly submitted set together below.
                allowed = options(requirement, current['snapshot']['teaching'], [], {})
                if not any(slot['time'] == value['time'] for slot in allowed.get(value['date'], [])):
                    raise ValueError('A selected appointment is outside its window, in the past, or conflicts with a known activity.')
                start, end = local_interval(value['date'], value['time'], requirement['minutes'])
                preferences[key] = {**value, 'start': start.isoformat(), 'end': end.isoformat(), 'status': 'unverified_preference',
                                    'requirement': {k: v for k, v in requirement.items() if k != 'options'}, 'externalEventId': None}
            for key in required.keys() - raw.keys():
                if key in preferences:
                    preferences[key]['status'] = 'needs_rescheduling'
            # Validate the full newly submitted set, rather than allowing two new
            # preferences to pass by checking only their old database values.
            from .availability import overlaps
            active = [(key, pref) for key, pref in preferences.items() if key in required and pref.get('status') == 'unverified_preference']
            for i, (key, pref) in enumerate(active):
                start, end = datetime.fromisoformat(pref['start']), datetime.fromisoformat(pref['end'])
                if overlaps(start, end, [value for _, value in active[i + 1:]]):
                    raise ValueError('Support preferences overlap. Choose a different time for the affected appointment.')
        notice = current['snapshot'].get('_scheduleNotification')
        if notice:
            notice['rescheduling'] = [item for item in notice['rescheduling'] if preferences.get(item['id'], {}).get('status') == 'needs_rescheduling']
        if stored and stored.academic_fingerprint == current['academicFingerprint'] and stored.preferences == preferences and stored.monthly_day == day and stored.monthly_time == clock and stored.academic_snapshot.get('_scheduleNotification') == current['snapshot'].get('_scheduleNotification'):
            return current
        if stored is None:
            stored = LearningCalendar(learner_kind=kind, learner_id=learner_id)
        else:
            stored.revision += 1
        stored.academic_snapshot, stored.academic_fingerprint = current['snapshot'], current['academicFingerprint']
        stored.preferences, stored.monthly_day, stored.monthly_time = preferences, day, clock
        if stored.revealed_at is None and all(key in preferences and preferences[key].get('status') == 'unverified_preference' for key in (item['id'] for item in current['requirements'])):
            stored.revealed_at = timezone.now()
        stored.save()
        LearningCalendarRevision.objects.create(calendar=stored, number=stored.revision, academic_snapshot=current['snapshot'],
                                               preferences=preferences, summary=current['changeSummary'], actor=actor)
        # Detect an academic change concurrent with this calendar-only write.
        if academic.resolve(kind, learner_id).get('fingerprint') != current['academic'].get('fingerprint'):
            raise CalendarConflict('The authoritative academic decision changed during this save. Reload and retry.')
    return build(kind, learner_id)
