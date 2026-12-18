"""Report-only catalogue evidence and decimal calculations. Never applies a plan.

Assessor decisions live in source_versions.rplAssessment (schemaVersion 1),
separate from the immutable source_snapshot and its evidence hash. This existing
report-version-scoped JSON store avoids changing shared schema or allocation.
"""
from copy import deepcopy
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import json


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def number(value):
    if value is None or value == '' or isinstance(value, bool):
        return None
    try:
        result = Decimal(str(value))
        return result if result.is_finite() and result >= 0 else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def text(value):
    return format(value, 'f') if value is not None else None


def catalogue_baseline(kind, learner_id, *, using=None, as_of=None):
    from .your_modules import learner_data
    from .catalog_models import CatalogProgramme, CatalogModuleRevision
    data = learner_data(kind, learner_id, today=as_of, require_layout=False,
                        **({'placement_using': using} if using else {}))
    if data['status'] != 'ready':
        return {'available': False, 'source': 'programme_structure', 'modules': [],
                'plannedHours': None, 'message': data.get('message', 'Catalogue unavailable.'),
                'deliveries': [], 'pricing': {'originalPrice': None, 'epaCost': None}}
    programme = CatalogProgramme.objects.get(pk=data['programmeId'])
    revisions = {str(r.pk): r for r in CatalogModuleRevision.objects.filter(
        pk__in={o['revisionId'] for o in data['offerings']})}
    deliveries = []
    for offer in data['offerings']:
        revision = revisions.get(offer['revisionId'])
        if revision is None:
            continue
        curriculum = revision.source_curriculum or {}
        deliveries.append({**offer, 'plannedHours': text(number(curriculum.get('planned_otj_hours'))),
                           'durationWeeks': revision.weeks, 'ksbs': revision.ksbs,
                           'originalTrainingContent': [
                               {'week': topic.get('week'), 'content': str(topic.get('content') or '')}
                               for topic in (revision.weekly_topics or []) if isinstance(topic, dict) and topic.get('content')
                           ],
                           'sourceCurriculum': curriculum})
    modules = []
    for module in data['modules']:
        home = [o for o in deliveries if o['home'] and o['moduleId'] == module['id']]
        offering = home[0] if len(home) == 1 else {}
        modules.append({'moduleId': module['id'], 'title': module['name'],
                        'plannedHours': offering.get('plannedHours'),
                        'durationWeeks': offering.get('durationWeeks'),
                        'authoritativeKsbMappings': offering.get('ksbs', []),
                        'content': (offering.get('sourceCurriculum') or {}).get('description', ''),
                        'originalTrainingContent': offering.get('originalTrainingContent', []),
                        'ksbCodes': [k['code'] for k in offering.get('ksbs', []) if isinstance(k, dict) and k.get('code')],
                        'deliveryId': offering.get('id'), 'revisionId': offering.get('revisionId'),
                        'start': offering.get('start'), 'end': offering.get('end'),
                        'cohortId': data['homeCohort']['id'], 'groupId': offering.get('groupId')})
    modules.sort(key=lambda m: (m.get('start') or '9999-12-31', m['moduleId']))
    available = bool(modules) and all(m['plannedHours'] is not None for m in modules)
    total = sum((number(m['plannedHours']) for m in modules), Decimal(0)) if available else None
    return {'available': available, 'source': 'programme_structure', 'modules': modules,
            'plannedHours': text(total), 'programmeId': data['programmeId'],
            'homeCohort': data['homeCohort'], 'deliveries': deliveries,
            'message': '' if available else 'Standard module hours or pinned deliveries are incomplete in Programme Structure.',
            'pricing': {'originalPrice': text(number(programme.total_cost)),
                        'epaCost': text(number(programme.epa_cost)), 'currency': 'GBP',
                        'programmeId': str(programme.pk), 'updatedAt': programme.updated_at.isoformat()}}


def calculate(snapshot, reductions, selections=(), *, confirmed=None, reason='', context=None):
    """Pure, server-authoritative report calculation; all amounts remain Decimal."""
    if not isinstance(reason, str) or len(reason) > 20000:
        raise ValueError('Financial adjustment reason must be text of at most 20000 characters.')
    plan = snapshot.get('trainingPlan') or {}
    modules = {m['moduleId']: m for m in plan.get('modules', [])}
    original = number(plan.get('plannedHours'))
    total = Decimal(0)
    reduced = {}
    for row in reductions:
        key = row.get('moduleId')
        value = number(row.get('reducedHours'))
        maximum = number(modules.get(key, {}).get('plannedHours'))
        if key in reduced or value is None or maximum is None or value <= 0 or value > maximum:
            raise ValueError('Choose unique standard modules with positive reductions no greater than their original hours.')
        reduced[key] = value
        total += value
    if reduced and (original is None or total > original):
        raise ValueError('Reductions cannot exceed the authoritative original programme hours.')
    if not isinstance(selections, list) and selections != ():
        raise ValueError('Delivery selections must be a list.')
    deliveries = {o['id']: o for o in plan.get('deliveries', [])}
    chosen, seen = [], set()
    difference = Decimal(0)
    for choice in selections:
        if not isinstance(choice, dict):
            raise ValueError('Each delivery choice must identify a standard module and delivery.')
        key, delivery_id = choice.get('moduleId'), choice.get('deliveryId')
        module, offer = modules.get(key), deliveries.get(delivery_id)
        if (not module or not offer or key in seen or
                (offer.get('requiredModuleId') or offer.get('academicModuleId') or offer['moduleId']) != key):
            raise ValueError('Choose each standard requirement once using a related frozen catalogue delivery.')
        base, actual = number(module.get('plannedHours')), number(offer.get('plannedHours'))
        if base is None or actual is None:
            raise ValueError('The selected delivery has missing curriculum hours.')
        if reduced.get(key) == base:
            raise ValueError('An excluded module cannot also have a selected delivery.')
        if reduced.get(key, Decimal(0)) > actual:
            raise ValueError('Partial RPL hours exceed the selected delivery hours; review this adjustment.')
        seen.add(key)
        difference += actual - base
        chosen.append(deepcopy(offer))
    # Assessor adjustments retain the existing calendar-overlap safeguard.
    from .your_modules_proposal import overlap_allowed
    effective = [deliveries.get(m.get('deliveryId')) for key, m in modules.items()
                 if key not in seen and reduced.get(key) != number(m.get('plannedHours'))]
    effective = [o for o in effective if o] + chosen
    for i, first in enumerate(effective):
        for second in effective[i + 1:]:
            if (first in chosen or second in chosen) and not overlap_allowed(first, second):
                raise ValueError('Adjusted deliveries exceed the permitted two-calendar-month overlap.')
    ratio = total / original if original is not None and original > 0 else None
    pricing = plan.get('pricing') or {}
    price, epa = number(pricing.get('originalPrice')), number(pricing.get('epaCost'))
    training = price - epa if price is not None and epa is not None and price >= epa else None
    suggested = (training * ratio).quantize(Decimal('.01'), rounding=ROUND_HALF_UP) if training is not None and ratio is not None else None
    fingerprint = digest({'baseline': plan, 'reductions': {k: text(v) for k, v in sorted(reduced.items())}, 'selections': list(selections)})
    amount = None
    if confirmed is not None and confirmed != '':
        amount = number(confirmed)
        if amount is None or training is None or suggested is None or amount > training:
            raise ValueError('Enter a valid non-negative financial reduction no greater than training cost excluding EPA.')
        if amount != amount.quantize(Decimal('.01')):
            raise ValueError('Financial reductions must have at most two decimal places.')
        if context != fingerprint:
            raise ValueError('The financial calculation changed. Review and confirm the amount again.')
        if amount != suggested and not str(reason or '').strip():
            raise ValueError('Record a reason for a financial reduction different from the suggestion.')
    remaining = original - total if original is not None else None
    return {'schemaVersion': 1, 'contextKey': fingerprint,
            'originalHours': text(original), 'reductionHours': text(total),
            'remainingHours': text(remaining), 'reductionPercentage': text(ratio * 100 if ratio is not None else None),
            'deliveryHoursDifference': text(difference),
            'projectedDeliveryHours': text(remaining + difference if remaining is not None else None),
            'originalPrice': text(price), 'epaCost': text(epa), 'trainingCost': text(training),
            'suggestedDiscount': text(suggested), 'confirmedDiscount': text(amount),
            'adjustedPrice': text((price - amount).quantize(Decimal('.01')) if amount is not None else None),
            'suggestedAdjustedPrice': text(price - suggested if suggested is not None else None),
            'financialReason': str(reason or '').strip(), 'deliverySelections': list(selections),
            'selectedDeliveries': chosen, 'operationallyApplied': False}
