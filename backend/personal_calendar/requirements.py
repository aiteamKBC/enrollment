import calendar
from datetime import date, timedelta

from .policy import policy
from .recurring import rules as programme_rules, participants


def month_after(day, offset):
    year, month = divmod(day.year * 12 + day.month - 1 + offset, 12)
    return date(year, month + 1, 1)


def coaching_period(academic):
    """Only current fixed/selected/final deliveries determine the coaching start.

    Home-cohort, original, omitted and unselected alternative dates are not
    substitutes when current delivery dates are unavailable.
    """
    deliveries = academic.get('deliveries') or []
    if not deliveries:
        return None
    try:
        starts = [date.fromisoformat(delivery['start']) for delivery in deliveries]
        end = date.fromisoformat(academic['period']['end'])
    except (KeyError, TypeError, ValueError):
        return None
    start = min(starts)
    return {'start': start.isoformat(), 'end': end.isoformat()} if start <= end else None


def requirements(academic, today):
    """Generate support requirements only; academic assignments are input data."""
    period = academic.get('period') or {}
    if not period.get('start') or not period.get('end'):
        return [], [], [{'code': 'learning_period_unavailable', 'message': 'The authoritative learning period is not available.'}]
    begins, ends = date.fromisoformat(period['start']), date.fromisoformat(period['end'])
    rules = policy()
    programme = programme_rules(academic)
    if programme['category'] == 'unknown':
        return [], [], [{'code': 'scheduling_programme_unavailable', 'message': 'A supported confirmed programme identity is required before scheduling support meetings.'}]
    coach = academic.get('coach') or {}
    templates = academic.get('templates') or {}
    result, contingent, issues = [], [], list(academic.get('issues', []))
    scope = coaching_period(academic)
    if scope is None and (academic.get('deliveries') or academic.get('status') != 'approved'):
        issues.append({'code': 'coaching_start_unavailable', 'message': 'Monthly coaching cannot start until the current module delivery start dates are available. No cohort or enrolment date has been substituted.'})
    coaching_start = date.fromisoformat(scope['start']) if scope else None
    # A previous coaching month can still be fulfilled in the first week of this
    # month. Its stable requirement identity must remain the previous month.
    earliest = month_after(today, -1) if programme['category'] == 'project' else today
    cursor = month_after(max(coaching_start, earliest), 0) if coaching_start else None
    while cursor is not None and cursor <= ends:
        final = date(cursor.year, cursor.month, calendar.monthrange(cursor.year, cursor.month)[1])
        window_end = month_after(cursor, 1) + timedelta(days=6) if programme['category'] == 'project' else final
        first, last = max(coaching_start, begins, today, final - timedelta(days=6)), min(ends, window_end)
        if window_end >= today and cursor <= ends:
            valid = [(first + timedelta(days=i)).isoformat() for i in range(max(0, (last - first).days + 1))
                     if programme['category'] != 'project' or (first + timedelta(days=i)).weekday() in programme['weekdays']]
            key = f'coaching:{cursor:%Y-%m}'
            result.append({'id': key, 'type': 'coaching', 'title': f'Monthly Coaching Meeting — {cursor:%B %Y}',
                           'month': f'{cursor:%Y-%m}', 'dates': valid, 'minutes': rules['meeting_minutes'], 'organiser': coach,
                           'template': templates.get('coaching'), 'required': True, 'participants': participants('coaching', programme['category']),
                           'windowStart': (final - timedelta(days=6)).isoformat(), 'windowEnd': window_end.isoformat()})
            if not valid:
                issues.append({'code': 'monthly_date_exception', 'requirementId': key, 'message': f'{cursor:%B %Y} has no eligible future date in its programme-specific window inside the learning period. Staff review is required.'})
        cursor = month_after(cursor, 1)
    for delivery, required in [(d, True) for d in academic.get('deliveries', [])] + [(d, False) for d in academic.get('contingentDeliveries', [])]:
        module_start, module_end = date.fromisoformat(delivery['start']), date.fromisoformat(delivery['end'])
        for ordinal, offset in ((1, 1), (2, 3)):
            first_month = month_after(module_start, offset)
            first, last = max(first_month, begins, module_start, today), min(first_month + timedelta(days=13), ends, module_end)
            dates = [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)
                     if (first + timedelta(days=i)).weekday() in programme['weekdays']] if first <= last else []
            key = f'progress:{delivery["academicModuleId"]}:{ordinal}'
            item = {'id': key, 'type': 'progress', 'title': f'{delivery["name"]} — Progress Review {ordinal}',
                    'dates': dates, 'windowStart': first_month.isoformat(), 'windowEnd': (first_month + timedelta(days=13)).isoformat(),
                    'minutes': rules['meeting_minutes'], 'organiser': coach, 'template': templates.get('progress'),
                    'deliveryId': delivery['id'], 'moduleId': delivery['academicModuleId'], 'required': required,
                    'moduleName': delivery['name'], 'reviewNumber': ordinal, 'participants': participants('progress', programme['category']),
                    'equivalencePending': bool(delivery.get('equivalencePending')) and academic['status'] != 'approved',
                    'status': 'approved_assignment' if academic['status'] == 'approved' else 'provisional'}
            (result if required else contingent).append(item)
            if required and not dates and first_month + timedelta(days=13) >= today:
                issues.append({'code': 'review_window_exception', 'requirementId': key, 'message': f'{item["title"]}: the review window does not intersect the valid learning period. Staff review is required.'})
            # Historical requirements are retained by preference reconciliation, not generated as new appointments.
            if required and first_month + timedelta(days=13) < today:
                result.pop()
    return result, contingent, issues
