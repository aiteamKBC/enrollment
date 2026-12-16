"""Validate a learner's provisional module order against the local catalogue.

The proposal is wizard evidence, not an RPL approval or a group reservation.
No learner placement or Training Plan is changed by these helpers.
"""

import hashlib
import json
import math
import calendar
from datetime import date

from enrolment_api.skills_radar.curriculum_impact import learner_module_impact
from enrolment_api.skills_radar.screening import read_setting
from enrolment_api.wizard_steps import LEVEL_SCORES
from .your_modules_schedule import POLICY, Schedule


class ProposalError(ValueError):
    pass


def required_module(offering):
    return offering.get('requiredModuleId', offering.get('academicModuleId', offering['moduleId']))


def overlap_allowed(first, second):
    """Inclusive date intersection may reach, but not exceed, two calendar months."""
    start = date.fromisoformat(max(first['start'], second['start']))
    end = date.fromisoformat(min(first['end'], second['end']))
    if end < start:
        return True
    year, month = divmod(start.year * 12 + start.month - 1 + 2, 12)
    boundary = date(year, month + 1, min(start.day, calendar.monthrange(year, month + 1)[1]))
    return end < boundary


def _fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), default=str).encode()).hexdigest()


def _question_id(ksb):
    standard = str(ksb.get('standard') or '').lower()
    version = str(ksb.get('standardVersion') or '').replace('.', '-')
    code = str(ksb.get('code') or '')
    return f'{standard}-v{version}-{code}' if standard and version and code else ''


def _screen_module(module, levels, rule):
    if module.get('status') != 'ready' or not module.get('revisionId') or not module.get('ksbs'):
        return 'unavailable'
    qualified = set()
    incomplete = False
    for ksb in module['ksbs']:
        weight = ksb.get('weight')
        try:
            hard = float(weight['hard_weight'])
            total = float(weight['total_weight'])
            hard_count = weight['hard_count']
            mapping_count = weight['mapping_count']
            valid = (type(hard_count) is int and type(mapping_count) is int and
                     0 <= hard_count <= mapping_count and math.isfinite(hard) and
                     math.isfinite(total) and 0 <= hard <= total and
                     (hard_count != 0 or hard == 0))
        except (TypeError, KeyError, ValueError, OverflowError):
            valid = False
        if not valid:
            incomplete = True
            continue
        score = LEVEL_SCORES.get(levels.get(_question_id(ksb)))
        if hard_count > 0 and score is not None and rule['minimumQualifyingRating'] <= score <= rule['maximumQualifyingRating']:
            qualified.add(str(ksb.get('id')))
    if len(qualified) >= rule['minimumHighRatedHardKsbs']:
        return 'potential'
    return 'unavailable' if incomplete else 'none'


def context(kind, learner_id, data, *, radar_draft=None, assessment=None):
    """Return the same screening rule and stable module identities used by Skills Radar."""
    impact = learner_module_impact(kind, learner_id, assessment=assessment, placement=data)
    rule = read_setting()
    levels = impact.get('savedLevels')
    if radar_draft is not None:
        assessments = radar_draft.get('assessments') if isinstance(radar_draft, dict) else None
        levels = {key: value.get('level') for key, value in (assessments or {}).items()
                  if isinstance(key, str) and isinstance(value, dict) and isinstance(value.get('level'), str)}
    available = impact.get('status') == 'ready' and impact.get('programmeId') == data.get('selectedProgramme')
    records = (impact.get('modules') or []) if available else []
    selected_ids = {mid for item in records for mid in
                    (item.get('catalogueModuleIds') or [item.get('catalogueModuleId')])} if data.get('requiresModuleSelection') else None
    modules = [module for module in data.get('modules', []) if selected_ids is None or module['id'] in selected_ids]
    screenings = {}
    for module in modules:
        matches = [item for item in records if module['id'] in
                   (item.get('catalogueModuleIds') or [item.get('catalogueModuleId')])]
        screenings[module['id']] = (_screen_module(matches[0], levels, rule)
                                  if available and isinstance(levels, dict) and len(matches) == 1 else 'unavailable')
    home_offers = {}
    for item in data.get('offerings', []):
        if item.get('home'):
            home_offers.setdefault(item['moduleId'], []).append(item)
    home = {mid: items[0] for mid, items in home_offers.items() if len(items) == 1}
    excluded = [module['id'] for module in modules if screenings[module['id']] == 'potential']
    first = min((home[mid]['start'] for mid in excluded if mid in home), default=None)
    fixed = [module['id'] for module in modules if module['id'] not in excluded and
             (first is None or module['id'] in home and home[module['id']]['start'] < first)]
    remaining = [module['id'] for module in modules if module['id'] not in excluded and module['id'] not in fixed]
    fixed.sort(key=lambda mid: (home.get(mid, {}).get('start', ''), mid))
    # No first excluded home delivery means there is no trustworthy chronological boundary.
    fixed_schedules = [home[mid] for mid in fixed if mid in home]
    fixed_schedules.sort(key=lambda item: item['start'])
    schedule_ready = not excluded or (all(mid in home for mid in [*excluded, *fixed]) and
        all(overlap_allowed(first, second) for i, first in enumerate(fixed_schedules) for second in fixed_schedules[i + 1:]))
    selection_known = bool(available and len(modules) == len(records) and
                           all(len([r for r in records if m['id'] in
                               (r.get('catalogueModuleIds') or [r.get('catalogueModuleId')])]) == 1 for m in modules))
    identity = {'proposalPolicy': POLICY,
                'programmeId': data.get('programmeId'), 'cohortId': (data.get('homeCohort') or {}).get('id'),
                'levels': levels, 'rule': {key: rule[key] for key in (
                    'minimumQualifyingRating', 'maximumQualifyingRating', 'minimumHighRatedHardKsbs')},
                'screenings': screenings, 'offerings': data.get('offerings', []), 'modules': modules}
    state = {'contextKey': _fingerprint(identity), 'screening': screenings,
            'excludedModuleIds': excluded, 'fixedModuleIds': fixed, 'selectableModuleIds': remaining,
            'scheduleReady': schedule_ready,
            'selectionKnown': selection_known, 'proposalPolicy': POLICY,
            'screeningReady': selection_known and all(value != 'unavailable' for value in screenings.values())}
    if excluded and schedule_ready and selection_known:
        state['scheduleReady'] = state['screeningReady'] and Schedule(data, state, overlap_allowed, required_module).possible([])
    return state


def options(data, state, selections):
    """Eligible next deliveries; the UI may change order, never dates or identities."""
    if state.get('proposalPolicy') == POLICY:
        return Schedule(data, state, overlap_allowed, required_module).options(selections)
    # Retain the contract of already-submitted snapshots and academic callers.
    home = data.get('homeCohort') or {}
    offerings = data.get('offerings') or []
    by_id = {item['id']: item for item in offerings}
    used = {item['moduleId'] for item in selections}
    fixed = [item for item in offerings if item.get('home') and item['moduleId'] in state['fixedModuleIds']]
    prior = fixed + [by_id[item['deliveryId']] for item in selections]
    after = max((item['start'] for item in prior), default='')
    return [item for item in offerings if required_module(item) in state['selectableModuleIds']
            and required_module(item) not in used
            and item.get('programmeId', data.get('programmeId')) == data.get('programmeId')
            and item['start'] >= after and item['start'] >= data.get('evaluatedOn', '')
            and all(overlap_allowed(item, previous) for previous in prior)
            and (item.get('home') or home.get('start', '') <= item['start'] <= home.get('end', ''))]


def validate(data, state, proposal):
    if not isinstance(proposal, dict) or set(proposal) != {'contextKey', 'selections', 'complete'}:
        raise ProposalError('Reload Your Modules before saving your proposed plan.')
    if proposal['contextKey'] != state['contextKey']:
        raise ProposalError('Your curriculum or Skills Radar results changed. Review Your Modules again.')
    if not state['selectionKnown'] or not state['scheduleReady']:
        raise ProposalError('The module curriculum or chronological schedule cannot be verified.')
    selections = proposal['selections']
    if not isinstance(selections, list) or len(selections) > len(state['selectableModuleIds']):
        raise ProposalError('Choose each remaining module once.')
    if state.get('proposalPolicy') == POLICY:
        if any(not isinstance(item, dict) or set(item) != {'moduleId', 'deliveryId'} or
               not all(isinstance(v, str) for v in item.values()) for item in selections):
            raise ProposalError('Choose a valid module and delivery.')
        engine = Schedule(data, state, overlap_allowed, required_module)
        chosen = engine.selected(selections)
        if chosen is None or not engine.possible(chosen):
            raise ProposalError('The proposal has an unavailable or duplicate delivery, excessive overlap, or an unacceptable study gap.')
        complete = len(selections) == len(state['selectableModuleIds'])
        if proposal['complete'] is not complete:
            raise ProposalError('The proposed module plan completion state is invalid.')
        # Preserve downstream date-order contracts without requiring click order.
        return {**proposal, 'selections': sorted(selections, key=lambda item:
                (engine.offers[item['deliveryId']]['start'], engine.offers[item['deliveryId']]['end'], item['moduleId']))}
    accepted = []
    for item in selections:
        if not isinstance(item, dict) or set(item) != {'moduleId', 'deliveryId'} or not all(isinstance(v, str) for v in item.values()):
            raise ProposalError('Choose a valid module and delivery.')
        choice = next((candidate for candidate in options(data, state, accepted)
                       if candidate['id'] == item['deliveryId'] and
                       required_module(candidate) == item['moduleId']), None)
        if choice is None:
            raise ProposalError('A selected delivery is unavailable, duplicated, out of order, or overlaps by more than two calendar months.')
        accepted.append(item)
    complete = len(accepted) == len(state['selectableModuleIds'])
    if proposal['complete'] is not complete:
        raise ProposalError('The proposed module plan completion state is invalid.')
    return proposal


def for_finish(learner_id, *, as_of=None):
    """Recheck saved learner choices immediately before group allocation."""
    from enrolment_api.models import ExtendedIlr
    from .your_modules import learner_data

    data = learner_data('apprenticeship', learner_id, today=as_of)
    # Historical wizard versions without this step keep their existing Finish path.
    if data['status'] != 'ready':
        return None
    state = context('apprenticeship', learner_id, data)
    if not state['excludedModuleIds']:
        return None
    saved = ExtendedIlr.objects.filter(learner_kind='apprenticeship', learner_id=learner_id).values_list(
        'wizard_draft__yourModulesProposal', flat=True).first()
    if saved is None:
        raise ProposalError('Review and save Your Modules before finishing onboarding.')
    saved = validate(data, state, saved)
    if not saved['complete']:
        raise ProposalError('Choose every remaining module and delivery before finishing onboarding.')
    return {'data': data, 'state': state, 'saved': saved}
