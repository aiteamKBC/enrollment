from copy import deepcopy
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from programme_suitability.rpl_review import digest
from . import academic
from . import sessions
from .models import LearningCalendar, LearningCalendarRevision
from .policy import UK, local_interval, policy, draft_times
from .requirements import requirements
from .learning_period import resolve as support_periods
from .scheduling import reconcile, options, monthly_options
from .notifications import schedule_notification
from . import recurring
from . import occurrences
from . import ownership


class CalendarConflict(ValueError):
    pass


_RESERVATION_UNSET = object()


def build(kind, learner_id, *, now=None, provider=None, reservation=_RESERVATION_UNSET, validation_only=False, resolved=None, resolved_ownership=None):
    now = now or timezone.now().astimezone(UK)
    request_reads = {}
    resolved = resolved if resolved is not None else academic.resolve(kind, learner_id, today=now.date(), request_reads=request_reads)
    if resolved['status'] == 'unavailable':
        return {'status': 'unavailable', 'academic': resolved, 'events': [], 'requirements': []}
    teaching, original, session_issues, session_fingerprint = sessions.project(resolved)
    if any(issue.get('code') in {'proposal_pending', 'proposal_incomplete', 'delivery_changed'} for issue in resolved.get('issues', [])):
        session_issues.append({'code': 'academic_schedule_incomplete', 'message': 'Some proposed module delivery choices are pending. Teaching conflict checks are incomplete until the existing selections are resolved.'})
    boundaries = support_periods(resolved)
    scope = boundaries['mcmPeriod']
    support_ready = boundaries['status'] == 'ready'
    programme_rules = recurring.rules(resolved)
    ownership_context = resolved_ownership if resolved_ownership is not None else ownership.load(resolved, kind, learner_id, profiles=request_reads.get('profiles'))
    snapshot = {**resolved, 'sessionFingerprint': session_fingerprint, 'teaching': teaching, 'coachingPeriod': scope, 'supportPeriod': boundaries,
                'schedulingRules': programme_rules, 'meetingOwnership': ownership_context}
    academic_key = digest(snapshot)
    saved = LearningCalendar.objects.filter(learner_kind=kind, learner_id=learner_id).first()
    required, contingent, issues = requirements(resolved, now.date(), boundaries=boundaries)
    ownership.annotate([*required, *contingent], resolved, ownership_context)
    loaded = occurrences.rows(saved) if occurrences.adopted(saved) else None
    persisted_preferences = occurrences.read(saved, loaded=loaded)
    from .reservations import scheduling_preferences, current
    if reservation is _RESERVATION_UNSET:
        reservation = current(kind, learner_id)
    if support_ready:
        preferences, summary = reconcile(scheduling_preferences(kind,learner_id,persisted_preferences,reservation=reservation), required, teaching, now=now, provider=provider, coaching_scope=scope or {})
    else:
        # An incomplete proposal cannot supersede saved meetings or commitments.
        preferences = deepcopy(persisted_preferences)
        summary = {key: [] for key in ('preserved', 'affected', 'added', 'superseded')}
    if validation_only:
        # Manager queue decisions need fresh academic/ownership requirements and
        # saved identities, not candidate grids or a rendered calendar. New or
        # changed PR requirements still fail the same Manager validation.
        held = ownership.held_ids(saved, now) if occurrences.adopted(saved) else set()
        ownership_issues = ownership.reconcile(preferences, persisted_preferences, required, held, now)
        return {'status':'ready','academic':resolved,'requirements':required,
                'preferences':persisted_preferences if occurrences.adopted(saved) else preferences, 'supportPeriod':boundaries,
                'ownershipIssues':ownership_issues}
    recurrence = deepcopy(saved.academic_snapshot.get('_recurringPreferences', {}) if saved else {})
    snapshot['_recurringPreferences'] = recurrence
    # Candidate times are learner eligibility only. Mutual support-meeting
    # conflicts are evaluated together by the recurrence engine.
    recurring_availability = {item['id']: options(item, teaching, original if resolved['status'] != 'approved' else [], {}, now=now)
                              for item in required}
    recurrence_issues = []
    if recurrence:
        try:
            normal = recurring.normalize(recurrence, programme_rules['category'])
            # Stale exceptions stay in the saved JSON/history, but do not bind
            # meetings that are no longer academically required.
            pending = [r for r in required if r['id'] not in preferences or preferences[r['id']].get('status') == 'needs_rescheduling']
            for meeting_kind, spec in normal.items():
                spec['exceptions'] = {k: v for k, v in spec['exceptions'].items() if k in {r['id'] for r in pending if r['type'] == meeting_kind}}
            candidates = recurring.generate(pending, recurring_availability, preferences, normal, programme_rules['category'])
            recurrence_issues = candidates['issues'] + [{'id': r['id'], 'title': r['title'], 'reason': 'A saved preference no longer fits the current schedule. Review and explicitly save an updated recurrence.', 'alternativeTimes': []}
                for r in pending if r['id'] in summary['affected'] and r['id'] not in {i['id'] for i in candidates['issues']}]
            for key in summary['added']:
                if key in candidates['preferences'] and key not in preferences:
                    candidate = candidates['preferences'][key]
                    # Never let a newly introduced preference collide with a
                    # preserved historical/confirmed/individually saved choice.
                    from .availability import overlaps
                    if not overlaps(datetime.fromisoformat(candidate['start']), datetime.fromisoformat(candidate['end']),
                                    [v for k, v in preferences.items() if k != key and v.get('status') not in ('superseded', 'needs_rescheduling', 'cancelled')]):
                        preferences[key] = candidate
        except ValueError as error:
            recurrence_issues = [{'id': 'recurring', 'title': 'Recurring schedule', 'reason': str(error), 'alternativeTimes': []}]
    held = ownership.held_ids(saved, now) if occurrences.adopted(saved) else set()
    ownership_issues = ownership.reconcile(preferences, persisted_preferences, required, held, now)
    summary['ownershipChanges'] = [i['requirementId'] for i in ownership_issues if i['code'] == 'ownership_changed']
    availability = {item['id']: options(item, teaching, original if resolved['status'] != 'approved' else [], preferences, now=now, provider=provider) for item in required}
    needed = []
    for item in required:
        preference = preferences.get(item['id']) or {}
        if not preference or preference.get('status') in ('needs_rescheduling', 'superseded', 'cancelled'):
            needed.append(item['id'])
        if not any(o['status'] == 'resolved' for o in item['ownershipByDate'].values()):
            issues.append({'code': 'organiser_missing', 'requirementId': item['id'], 'message': 'Responsible local staff ownership requires resolution. These are unverified preferences, not bookable availability.'})
        if not item.get('template'):
            issues.append({'code': 'review_template_unavailable', 'requirementId': item['id'], 'message': 'The applicable programme review template is not uniquely available. Staff review is required.'})
    by_id = {item['id']: item for item in required}
    support_events = []
    # Once adopted, only persisted occurrences are rendered as saved meetings.
    # Academic recalculation remains a candidate until the reconcile POST commits.
    display_preferences = persisted_preferences if occurrences.adopted(saved) else preferences
    for key, value in display_preferences.items():
        if value.get('status') in ('superseded','cancelled') or not value.get('start'):
            continue
        requirement = by_id.get(key) or value.get('requirement') or {}
        support_events.append({'id': key, 'title': requirement.get('title', key), 'type': requirement.get('type', 'progress'),
            'start': value['start'], 'end': value['end'], 'status': value['status'], 'organiser': requirement.get('organiser'),
            'moduleId': requirement.get('moduleId'), 'deliveryId': requirement.get('deliveryId'), 'provisional': True, 'booked': False})
        support_events[-1].update(month=requirement.get('month'), participants=requirement.get('participants', recurring.participants(requirement.get('type'))),
                                  ownership=value.get('ownership'),
                                  organiser={k: value['ownership'].get(k) for k in ('staffUuid','name','email','role')} if (value.get('ownership') or {}).get('status') == 'resolved' else None,
                                  occurrenceId=value.get('occurrenceId'),
                                  booked=bool(value.get('externalEventId') or value.get('status') == 'confirmed'),
                                  provisional=not bool(value.get('externalEventId') or value.get('status') == 'confirmed'))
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
    result = {'status': 'ready', 'revision': saved.revision if saved else 0,
            'contextKey': digest({'academic': academic_key, 'policy': policy(), 'date': now.date().isoformat(), 'rulesVersion': programme_rules['version']}),
            'academicFingerprint': academic_key, 'academic': resolved, 'snapshot': snapshot, 'coachingPeriod': scope, 'supportPeriod': boundaries,
            'supportOwnership': ownership_context.get('group') if programme_rules['category'] == 'marketing' else None,
            'calendarId': saved.pk if saved else None, 'availabilityMode': 'on_demand',
            'integration': 'not_connected', 'availability': 'unverified', 'timezone': 'Europe/London', 'policy': policy(),
            'events': teaching + support_events, 'requirements': [{**item, 'options': availability[item['id']]} for item in required],
            'contingentRequirements': contingent, 'monthlyDays': monthly_options(required, availability, category=programme_rules['category']),
            'preferences': display_preferences, '_projectedPreferences': preferences,
            'occurrenceStorage': 'normalized' if occurrences.adopted(saved) else 'legacy_pending_backfill' if occurrences.enabled() and saved else 'pending',
            'occurrences': occurrences.describe(saved, loaded=loaded) if occurrences.adopted(saved) else [],
            'monthlyDay': saved.monthly_day if saved else None, 'monthlyTime': saved.monthly_time if saved else '',
            'schedulingRules': programme_rules, 'recurringPreferences': recurrence, 'recurringIssues': recurrence_issues,
            'recurringOptions': recurring.recurring_options(required, recurring_availability, preferences, programme_rules['category']),
            'ownershipIssues': ownership_issues, 'ownershipAvailability': 'not_connected',
            'issues': issues + session_issues, 'sessionCoverageComplete': not session_issues and support_ready,
            'pendingRequirementIds': needed, 'preferencesComplete': not needed and support_ready,
            'calendarRevealed': bool(saved and saved.revealed_at) or not needed,
            'reconciliationRequired': support_ready and (not saved or bool(occurrences.enabled() and not occurrences.adopted(saved) or saved.academic_fingerprint != academic_key or persisted_preferences != preferences
                or saved.academic_snapshot.get('_scheduleNotification') != notification)),
            'changeSummary': summary, 'scheduleNotification': notification,
            'scheduleUpdated': bool(notification and not notification.get('acknowledged'))}
    from .reservations import decorate
    return decorate(result,kind,learner_id,reservation=reservation)


def preview(current, raw, *, available=None, selections=None):
    if current['status'] != 'ready':
        raise ValueError('The academic schedule is not ready for meeting preferences.')
    if current.get('supportPeriod', {}).get('status') == 'unavailable':
        raise ValueError(current['supportPeriod']['issues'][0]['message'])
    category = current['schedulingRules']['category']
    normal = recurring.normalize(raw, category)
    if category=='marketing' and normal.get('coaching'):
        key=normal['coaching']['key']
        reference=recurring.weekday_reference(key)
        saved_key=(current.get('recurringPreferences',{}).get('coaching') or {}).get('key')
        if reference and key!=saved_key:
            first=recurring.marketing_reference(current['requirements'],current['preferences'])
            if not first or reference.isoformat() not in first['dates']:
                raise ValueError('Choose a weekday date from the first applicable unconfirmed coaching month.')
    required = [item for item in current['requirements'] if not (current['preferences'].get(item['id'], {}).get('externalEventId')
                or current['preferences'].get(item['id'], {}).get('status') in ('confirmed', 'historical'))]
    confirmed_ids = {item['id'] for item in current['requirements']} - {item['id'] for item in required}
    for spec in normal.values():
        spec['exceptions'] = {k: v for k, v in spec['exceptions'].items() if k not in confirmed_ids}
    # Use a fresh eligibility projection, without old same-type preferences.
    availability = available if available is not None else {item['id']: options(item, current['snapshot']['teaching'], [], {}, now=timezone.now().astimezone(UK)) for item in required}
    result = recurring.generate(required, availability, current['preferences'], normal, category, selections=selections)
    ownership.attach(result['preferences'], required)
    result['ownershipReady'] = bool(result['preferences']) and all((v.get('ownership') or {}).get('status') == 'resolved' for v in result['preferences'].values())
    return result


def save(kind, learner_id, body, actor, *, prepared=None, build_response=True, availability_token=None, availability_actor=None, response_context=None):
    from .reservations import guard_write
    guard_write(kind,learner_id)
    if not isinstance(body, dict) or set(body) - {'revision', 'contextKey', 'action', 'preferences', 'monthlyDay', 'monthlyTime', 'recurring'}:
        raise ValueError('Provide only calendar preference fields.')
    if type(body.get('revision')) is not int or body.get('action') not in ('save', 'save_recurring', 'reconcile', 'acknowledge_update'):
        raise ValueError('Reload the learning calendar before saving.')
    with transaction.atomic():
        stored = LearningCalendar.objects.select_for_update().filter(learner_kind=kind, learner_id=learner_id).first()
        current = prepared if prepared is not None else build(kind, learner_id)
        if current['status'] != 'ready' or body.get('contextKey') != current['contextKey']:
            raise CalendarConflict('The academic schedule changed. Reload the calendar before saving preferences.')
        if current.get('supportPeriod', {}).get('status') == 'unavailable':
            raise CalendarConflict(current['supportPeriod']['issues'][0]['message'])
        if body['revision'] != current['revision']:
            if body['action'] == 'reconcile' and not current['reconciliationRequired']:
                return current
            raise CalendarConflict('Another preference change was saved. Reload before trying again.')
        available = None
        if availability_token is not None:
            from .on_demand import restore
            available = restore(availability_token, current, kind, learner_id, availability_actor)
        preferences = deepcopy(current['_projectedPreferences'])
        if body['action'] == 'acknowledge_update' and current['snapshot'].get('_scheduleNotification'):
            current['snapshot']['_scheduleNotification']['acknowledged'] = True
        day, clock = current['monthlyDay'], current['monthlyTime']
        if body['action'] == 'save_recurring':
            if not body.get('recurring'):
                raise ValueError('Choose a recurring MCM or Progress Review preference.')
            plan = preview(current, body['recurring'], available=available, selections=body.get('preferences'))
            if not plan['complete']:
                raise ValueError('A complete eligible recurring schedule could not be calculated. ' + ' '.join(f"{i['title']}: {i['reason']}" for i in plan['issues']))
            preferences.update(plan['preferences'])
            current['snapshot']['_recurringPreferences'].update(plan['recurring'])
            mcm = plan['recurring'].get('coaching')
            if mcm:
                # Legacy numeric projection is not a weekday or reference date.
                # The complete new pattern lives in the existing snapshot JSON.
                day = int(mcm['key']) if current['schedulingRules']['category'] == 'marketing' and mcm['key'].isdigit() else None
                clock = mcm['time']
        if body['action'] == 'save':
            if current['recurringPreferences']:
                raise ValueError('Use the recurring scheduling controls to update an adopted recurring preference.')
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
                if preferences.get(key, {}).get('externalEventId') or preferences.get(key, {}).get('status') == 'confirmed':
                    raise ValueError('Confirmed meetings cannot be changed through provisional preferences.')
                if not isinstance(value, dict) or set(value) != {'date', 'time'}:
                    raise ValueError('Each preference needs an explicit date and time.')
                if not all(isinstance(value[field], str) for field in ('date', 'time')):
                    raise ValueError('Each preference needs an explicit date and time.')
                if requirement['type'] == 'coaching' and (day is None or value['date'][-2:] != str(day)):
                    raise ValueError('Monthly preferences must use the explicitly selected recurring day.')
                # Validate against teaching independently of OLD preferences;
                # check the whole newly submitted set together below.
                allowed = options(requirement, current['snapshot']['teaching'], [], {}, now=timezone.now().astimezone(UK))
                if not any(slot['time'] == value['time'] for slot in allowed.get(value['date'], [])):
                    raise ValueError('A selected appointment is outside its window, in the past, or conflicts with a known activity.')
                start, end = local_interval(value['date'], value['time'], requirement['minutes'])
                preferences[key] = {**value, 'start': start.isoformat(), 'end': end.isoformat(), 'status': 'unverified_preference',
                                    'requirement': {k: v for k, v in requirement.items() if k != 'options'}, 'externalEventId': None}
            for key in required.keys() - raw.keys():
                if key in preferences and not (preferences[key].get('externalEventId') or preferences[key].get('status') == 'confirmed'):
                    preferences[key]['status'] = 'needs_rescheduling'
            # Validate the full newly submitted set, rather than allowing two new
            # preferences to pass by checking only their old database values.
            from .availability import overlaps
            active = [(key, pref) for key, pref in preferences.items() if pref.get('start') and
                      (key in required and pref.get('status') == 'unverified_preference' or pref.get('externalEventId') or pref.get('status') == 'confirmed')]
            for i, (key, pref) in enumerate(active):
                start, end = datetime.fromisoformat(pref['start']), datetime.fromisoformat(pref['end'])
                if overlaps(start, end, [value for _, value in active[i + 1:]]):
                    raise ValueError('Support preferences overlap. Choose a different time for the affected appointment.')
        ownership.reconcile(preferences, current['preferences'], current['requirements'],
                            ownership.held_ids(stored, timezone.now()) if occurrences.adopted(stored) else set(),
                            timezone.now())
        notice = current['snapshot'].get('_scheduleNotification')
        if notice:
            notice['rescheduling'] = [item for item in notice['rescheduling'] if preferences.get(item['id'], {}).get('status') == 'needs_rescheduling']
        if stored and (not occurrences.enabled() or occurrences.adopted(stored)) and stored.academic_fingerprint == current['academicFingerprint'] and occurrences.canonical(occurrences.read(stored)) == occurrences.canonical(preferences) and stored.monthly_day == day and stored.monthly_time == clock and stored.academic_snapshot.get('_scheduleNotification') == current['snapshot'].get('_scheduleNotification') and stored.academic_snapshot.get('_recurringPreferences', {}) == current['snapshot'].get('_recurringPreferences', {}):
            return current
        if stored is None:
            stored = LearningCalendar(learner_kind=kind, learner_id=learner_id)
        else:
            if occurrences.enabled() and not occurrences.adopted(stored):
                LearningCalendarRevision.objects.get_or_create(calendar=stored,number=stored.revision,defaults={
                    'academic_snapshot':deepcopy(stored.academic_snapshot),'preferences':deepcopy(stored.preferences),
                    'summary':{'event':'LEGACY_JSON_BASELINE'},'actor':actor})
            stored.revision += 1
        stored.academic_snapshot, stored.academic_fingerprint = current['snapshot'], current['academicFingerprint']
        stored.preferences, stored.monthly_day, stored.monthly_time = preferences, day, clock
        if stored.revealed_at is None and all(key in preferences and preferences[key].get('status') == 'unverified_preference' for key in (item['id'] for item in current['requirements'])):
            stored.revealed_at = timezone.now()
        stored.save()
        revision = LearningCalendarRevision.objects.create(calendar=stored, number=stored.revision, academic_snapshot=current['snapshot'],
                                               preferences=preferences, summary=current['changeSummary'], actor=actor)
        if occurrences.enabled():
            occurrences.persist(stored, preferences, current['requirements'], current['contingentRequirements'], current['academic'], revision)
        # Detect an academic change concurrent with this calendar-only write.
        if academic.resolve(kind, learner_id).get('fingerprint') != current['academic'].get('fingerprint'):
            raise CalendarConflict('The authoritative academic decision changed during this save. Reload and retry.')
        verified_ownership=ownership.load(current['academic'], kind, learner_id)
        if verified_ownership != current['snapshot']['meetingOwnership']:
            raise CalendarConflict('Local staff assignments changed during this save. Reload and retry.')
        if response_context is not None:
            response_context['ownership']=verified_ownership
    # The full academic fingerprint and staff assignments were just re-read and
    # checked above. Reuse that verified request input for the response only;
    # a subsequent request/locked validation always resolves independently.
    return build(kind, learner_id, resolved=current['academic']) if build_response else current
