"""Request-local support boundaries over verified academic evidence; no writes."""
import calendar
from datetime import date

VERSION = 1


def resolve(academic):
    def unavailable(code, message):
        return {'version': VERSION, 'status': 'unavailable', 'issues': [{'code': code, 'message': message}],
                'learningPeriod': None, 'mcmPeriod': None}

    try:
        home = academic['period']
        lower, upper = date.fromisoformat(home['start']), date.fromisoformat(home['end'])
        if lower > upper:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        return unavailable('learning_period_unavailable', 'Your training dates need to be verified by the enrolment team.')
    basis = academic.get('meetingBasis') or {}
    approved = academic.get('status') == 'approved'
    if not approved and not basis.get('screeningReady'):
        return unavailable('screening_unavailable', 'Complete Skills Radar so your module schedule can be verified.')
    ppl = basis.get('hasPotentialPriorLearning') is True
    if not approved and (not basis.get('proposalComplete') or any(i.get('code') in
            {'proposal_pending', 'proposal_incomplete', 'delivery_changed'} for i in academic.get('issues', []))):
        return unavailable('proposal_incomplete', 'Complete and save your module selections in Your Modules first.')
    deliveries = academic.get('deliveries') or []
    if not deliveries:
        if approved:
            # An applied, verified full exemption is an explicit empty plan,
            # unlike a provisional proposal with missing delivery selections.
            return {'version':VERSION, 'status':'ready', 'mode':'approved', 'issues':[],
                    'learningPeriod':None, 'mcmPeriod':None, 'noMeetingsRequired':True}
        return unavailable('learning_deliveries_unavailable', 'Your remaining module deliveries need to be verified by the enrolment team.')
    mode = 'approved' if approved else 'proposed' if ppl else 'home'
    start, end = lower, upper
    if ppl or approved and academic.get('reductions'):
        try:
            intervals = [(date.fromisoformat(d['start']), date.fromisoformat(d['end'])) for d in deliveries]
            if any(not lower <= a <= b <= upper for a, b in intervals):
                raise ValueError
            start, end = min(a for a, _ in intervals), max(b for _, b in intervals)
        except (KeyError, TypeError, ValueError):
            return unavailable('learning_deliveries_unavailable', 'Review the module delivery dates in Your Modules before scheduling meetings.')
    month_end = date(end.year, end.month, calendar.monthrange(end.year, end.month)[1])
    remaining = (month_end - end).days
    mcm_end = min(month_end, upper) if ppl and mode != 'home' and remaining <= 10 else end
    return {'version': VERSION, 'status': 'ready', 'mode': mode, 'issues': [],
            'learningPeriod': {'start': start.isoformat(), 'end': end.isoformat()},
            'mcmPeriod': {'start': start.isoformat(), 'end': mcm_end.isoformat()},
            'finalMonthRemainingDays': remaining, 'mcmExtended': mcm_end > end}
