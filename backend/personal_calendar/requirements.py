import calendar
from datetime import date, timedelta

from .policy import policy, MARKETING_MCM_FIRST_DAY, MARKETING_MCM_WEEKDAYS
from .recurring import rules as programme_rules, participants
from .learning_period import resolve as support_periods


def month_after(day, offset):
    year, month = divmod(day.year * 12 + day.month - 1 + offset, 12)
    return date(year, month + 1, 1)


def coaching_period(academic):
    return support_periods(academic)['mcmPeriod']


def requirements(academic, today, *, boundaries=None):
    """Generate support requirements only; academic assignments are input data."""
    boundaries = boundaries or support_periods(academic)
    if boundaries['status'] != 'ready':
        return [], [], list(academic.get('issues', [])) + boundaries['issues']
    if boundaries.get('noMeetingsRequired'):
        return [], [], list(academic.get('issues', []))
    period = boundaries['learningPeriod']
    begins, ends = date.fromisoformat(period['start']), date.fromisoformat(period['end'])
    rules = policy()
    programme = programme_rules(academic)
    if programme['category'] == 'unknown':
        return [], [], [{'code': 'scheduling_programme_unavailable', 'message': 'A supported confirmed programme identity is required before scheduling support meetings.'}]
    coach = academic.get('coach') or {}
    templates = academic.get('templates') or {}
    result, contingent, issues = [], [], list(academic.get('issues', []))
    scope = boundaries['mcmPeriod']
    coaching_end = date.fromisoformat(scope['end'])
    coaching_start = date.fromisoformat(scope['start']) if scope else None
    # A previous coaching month can still be fulfilled in the first week of this
    # month. Its stable requirement identity must remain the previous month.
    earliest = month_after(today, -1) if programme['category'] == 'project' else today
    cursor = month_after(max(coaching_start, earliest), 0) if coaching_start else None
    while cursor is not None and cursor <= coaching_end:
        final = date(cursor.year, cursor.month, calendar.monthrange(cursor.year, cursor.month)[1])
        window_end = month_after(cursor, 1) + timedelta(days=6) if programme['category'] == 'project' else final
        window_start = date(cursor.year, cursor.month, MARKETING_MCM_FIRST_DAY) if programme['category'] == 'marketing' else final - timedelta(days=6)
        # Structural eligibility is independent of staff availability and today.
        # A partial boundary month with no permissible weekday is not a booking.
        structural_first, structural_last = max(coaching_start, window_start), min(coaching_end, window_end)
        weekdays = programme['weekdays'] if programme['category'] == 'project' else MARKETING_MCM_WEEKDAYS
        structural = [structural_first + timedelta(days=i) for i in range(max(0, (structural_last-structural_first).days+1))
                      if (structural_first+timedelta(days=i)).weekday() in weekdays]
        first, last = max(coaching_start, begins, today, window_start), min(coaching_end, window_end)
        if structural and window_end >= today and cursor <= coaching_end:
            valid = [(first + timedelta(days=i)).isoformat() for i in range(max(0, (last - first).days + 1))
                     if programme['category'] != 'project' or (first + timedelta(days=i)).weekday() in programme['weekdays']]
            key = f'coaching:{cursor:%Y-%m}'
            result.append({'id': key, 'type': 'coaching', 'title': f'Monthly Coaching Meeting — {cursor:%B %Y}',
                           'month': f'{cursor:%Y-%m}', 'dates': valid, 'minutes': rules['meeting_minutes'], 'organiser': coach,
                           'template': templates.get('coaching'), 'required': True, 'participants': participants('coaching', programme['category']),
                           **({'allowedWeekdays': list(MARKETING_MCM_WEEKDAYS)} if programme['category']=='marketing' else {}),
                           'windowStart': window_start.isoformat(), 'windowEnd': window_end.isoformat()})
            if not valid or programme['category']=='marketing' and not any(date.fromisoformat(day).weekday() in MARKETING_MCM_WEEKDAYS for day in valid):
                issues.append({'code': 'monthly_date_exception', 'requirementId': key, 'message': f'{cursor:%B %Y} has no eligible future date in its programme-specific window inside the learning period. Staff review is required.'})
        cursor = month_after(cursor, 1)
    for delivery, required in [(d, True) for d in academic.get('deliveries', [])] + [(d, False) for d in academic.get('contingentDeliveries', [])]:
        module_start, module_end = date.fromisoformat(delivery['start']), date.fromisoformat(delivery['end'])
        for ordinal, offset in ((1, 1), (2, 3)):
            first_month = month_after(module_start, offset)
            # Contingent reviews keep their original academic boundaries, not
            # the shortened active proposal from which they were omitted.
            review_period = academic['period'] if not required else period
            review_start, review_end = date.fromisoformat(review_period['start']), date.fromisoformat(review_period['end'])
            first, last = max(first_month, review_start, module_start, today), min(first_month + timedelta(days=13), review_end, module_end)
            calendar_dates = [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)] if first <= last else []
            dates = [day for day in calendar_dates if date.fromisoformat(day).weekday() in programme['reviewWeekdays']]
            key = f'progress:{delivery["academicModuleId"]}:{ordinal}'
            item = {'id': key, 'type': 'progress', 'title': f'{delivery["name"]} — Progress Review {ordinal}',
                    'dates': dates, 'calendarDates':calendar_dates, 'allowedWeekdays':programme['reviewWeekdays'],
                    'windowStart': first_month.isoformat(), 'windowEnd': (first_month + timedelta(days=13)).isoformat(),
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
