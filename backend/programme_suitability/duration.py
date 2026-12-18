"""Learner-specific practical and EPA dates from a frozen assessor plan.

The catalogue's month duration is calendar arithmetic. Whole-module RPL can
shorten it only by the module's scheduled calendar span, without counting an
overlap twice or ending before the last remaining delivery activity.
"""
from datetime import date, timedelta
from decimal import ROUND_CEILING
from decimal import Decimal, InvalidOperation

from .catalog_models import inclusive_month_end


class DurationError(ValueError):
    pass


def _day(value, label):
    try:
        return value if isinstance(value, date) else date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise DurationError(f'{label} is missing or invalid.') from exc


def _hours(value):
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise DurationError('The approved module hours are unavailable.') from exc


def _union_days(intervals):
    total = 0
    right = None
    for start, end in sorted(intervals):
        if right is None or start > right:
            total += (end - start).days + 1
            right = end
        elif end > right:
            total += (end - right).days
            right = end
    return total


def calculate_dates(plan, cohort, *, start_date, reductions=(), selections=(),
                    projected_hours=None, weekly_hours=None):
    """Return a provisional preview; callers alone decide when to persist it."""
    start = _day(start_date, 'Official Start Date')
    if not plan.get('available'):
        raise DurationError('The frozen Programme Structure plan is unavailable.')
    months = cohort.training_duration_months
    if not isinstance(months, int) or months < 1:
        raise DurationError('The Home Cohort practical training duration is unavailable.')
    if cohort.epa_period is None or cohort.epa_unit not in {'months', 'weeks', 'days'}:
        raise DurationError('The Home Cohort EPA period is unavailable.')
    home = plan.get('homeCohort') or {}
    if str(cohort.pk) != str(home.get('id')) or cohort.start_date != _day(home.get('start'), 'Frozen Home Cohort start') or cohort.effective_training_end_date != _day(home.get('end'), 'Frozen Home Cohort end'):
        raise DurationError('The Home Cohort dates changed after the report snapshot. Refresh and review the draft.')

    modules = {str(item['moduleId']): item for item in plan.get('modules') or []}
    offers = {str(item['id']): item for item in plan.get('deliveries') or []}
    reduced = {}
    for item in reductions:
        module_id = str(item.get('moduleId') or '')
        if module_id not in modules or module_id in reduced:
            raise DurationError('The RPL module decision does not match the frozen plan.')
        amount = _hours(item.get('reducedHours'))
        if amount < 0 or amount > _hours(modules[module_id].get('plannedHours')):
            raise DurationError('The RPL hours exceed the frozen module hours.')
        reduced[module_id] = amount
    excluded = {module_id for module_id, module in modules.items()
                if reduced.get(module_id, Decimal(0)) == _hours(module.get('plannedHours'))}
    choices = {}
    for item in selections:
        module_id, delivery_id = str(item.get('moduleId') or ''), str(item.get('deliveryId') or '')
        if module_id not in modules or module_id in excluded or module_id in choices or delivery_id not in offers:
            raise DurationError('An approved alternative delivery does not match the remaining plan.')
        offer = offers[delivery_id]
        if str(offer.get('requiredModuleId') or offer.get('academicModuleId') or offer.get('moduleId')) != module_id:
            raise DurationError('An alternative delivery is not the approved required module.')
        choices[module_id] = offer

    removed_intervals = []
    nominal_weeks = 0
    remaining_ends = []
    for module_id, module in modules.items():
        if module_id in excluded:
            weeks = module.get('durationWeeks')
            if not isinstance(weeks, int) or weeks < 1:
                raise DurationError('An excluded module has no verified duration in weeks.')
            first, last = _day(module.get('start'), 'Excluded module start'), _day(module.get('end'), 'Excluded module end')
            if last < first:
                raise DurationError('An excluded module has an invalid schedule.')
            nominal_weeks += weeks
            removed_intervals.append((first, min(last, first + timedelta(weeks=weeks) - timedelta(days=1))))
            continue
        offer = choices.get(module_id) or offers.get(str(module.get('deliveryId') or ''))
        if not offer:
            raise DurationError('A remaining module delivery is unavailable.')
        first, last = _day(offer.get('start'), 'Remaining module start'), _day(offer.get('end'), 'Remaining module end')
        if last < first or first < start:
            raise DurationError('The selected Start Date is after a required training activity or its schedule is invalid.')
        remaining_ends.append(last)
    if not remaining_ends:
        raise DurationError('No required practical training activity remains after RPL.')
    if projected_hours is not None and _hours(projected_hours) < Decimal('187'):
        raise DurationError('The remaining planned training is below the 187-hour funding floor.')

    original_end = inclusive_month_end(start, months)
    reducible_days = _union_days(removed_intervals)
    nominal_end = original_end - timedelta(days=reducible_days)
    last_activity = max(remaining_ends)
    practical_end = max(nominal_end, last_activity)
    minimum_end = inclusive_month_end(start, 8)
    if weekly_hours not in (None, ''):
        weekly = _hours(weekly_hours)
        if weekly <= 0:
            raise DurationError('The recorded weekly working hours are invalid.')
        if weekly < 30:
            standard_days = (minimum_end - start).days + 1
            required_days = int((Decimal(standard_days) * Decimal(30) / weekly).to_integral_value(rounding=ROUND_CEILING))
            minimum_end = start + timedelta(days=required_days - 1)
    if practical_end < minimum_end:
        raise DurationError('The adjusted practical period is shorter than the funding minimum for the recorded working hours. Review the training schedule and Start Date.')
    if cohort.epa_unit == 'months':
        apprenticeship_end = inclusive_month_end(practical_end + timedelta(days=1), cohort.epa_period)
    else:
        apprenticeship_end = practical_end + timedelta(days=cohort.epa_period *
            (7 if cohort.epa_unit == 'weeks' else 1))
    return {
        'startDate': start.isoformat(),
        'originalPracticalEndDate': original_end.isoformat(),
        'practicalTrainingEndDate': practical_end.isoformat(),
        'apprenticeshipEndDate': apprenticeship_end.isoformat(),
        'lastRequiredActivityDate': last_activity.isoformat(),
        'minimumPracticalEndDate': minimum_end.isoformat(),
        'originalTrainingMonths': months,
        'nominalRemovedWeeks': nominal_weeks,
        'calendarReductionDays': reducible_days,
        'actualShorteningDays': max((original_end - practical_end).days, 0),
        'scheduleLimited': practical_end > nominal_end,
        'epaPeriod': cohort.epa_period,
        'epaUnit': cohort.epa_unit,
        'practicalDurationDays': (practical_end - start).days + 1,
        'totalDurationDays': (apprenticeship_end - start).days + 1,
    }
