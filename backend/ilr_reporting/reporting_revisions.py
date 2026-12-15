"""Pure whole-learner revision invariants for the initial FM36/PT25 scope.

There is no persistence or reported-row unlock here. Registry allocation,
official obligation checks and database guards follow architecture approval.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import uuid


class ReportingRevisionError(ValueError):
    pass


def _uuid(value, message: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ReportingRevisionError(message) from exc


def _aim_identity(aim: dict, episode_id: str) -> tuple[str, int, str, str | None, str | None, str]:
    try:
        logical_id = _uuid(aim.get('logical_aim_id') or aim['id'], 'Invalid logical aim ID')
        sequence = aim['aim_seq_number']
        if type(sequence) is not int or not 1 <= sequence <= 98:
            raise ValueError
        aim_type = str(aim['aim_type'])
        if aim_type not in {'1', '3'}:
            raise ValueError
        parent = aim.get('parent_id', aim.get('parent_aim_id'))
        parent_id = _uuid(parent, 'Invalid parent aim ID') if parent else None
        swsup = aim.get('swsup_aim_id')
        swsup_id = _uuid(swsup, 'Invalid software aim ID') if swsup else None
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ReportingRevisionError('A reporting aim has an invalid logical identity') from exc
    return logical_id, sequence, aim_type, parent_id, swsup_id, episode_id


def _aims(snapshot: dict) -> dict[str, tuple[str, int, str, str | None, str | None, str]]:
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get('episodes'), list):
        raise ReportingRevisionError('Whole-learner snapshot must contain programme episodes')
    _uuid(snapshot.get('provider'), 'Invalid reporting provider identity')
    learner = snapshot.get('learner')
    if not isinstance(learner, dict):
        raise ReportingRevisionError('Whole-learner snapshot needs one learner identity')
    _uuid(learner.get('learner_uuid'), 'Invalid reporting learner identity')
    reference = learner.get('learn_ref_number')
    if not isinstance(reference, str) or not re.fullmatch(r'[A-Za-z0-9 ]{1,12}', reference) or not reference.strip():
        raise ReportingRevisionError('Invalid learner reference number')
    year = snapshot.get('collection_year')
    if (not isinstance(year, str) or not re.fullmatch(r'\d{4}-\d{2}', year)
            or int(year[5:]) != (int(year[:4]) + 1) % 100):
        raise ReportingRevisionError('Invalid collection year')
    identities = {}
    sequences = set()
    software_ids = set()
    episode_ids = set()
    episode_numbers = set()
    episode_links = []
    continuing_links = []
    for episode in snapshot['episodes']:
        if not isinstance(episode, dict) or not isinstance(episode.get('aims'), list):
            raise ReportingRevisionError('A reportable episode needs an aim list')
        episode_id = _uuid(episode.get('episode_id'), 'Invalid reportable episode ID')
        if episode_id in episode_ids:
            raise ReportingRevisionError('Duplicate episode in whole-learner snapshot')
        episode_ids.add(episode_id)
        episode_number = episode.get('episode_number')
        if type(episode_number) is not int or episode_number < 1 or episode_number in episode_numbers:
            raise ReportingRevisionError('Duplicate or invalid logical episode number')
        episode_numbers.add(episode_number)
        restart = episode.get('restart_of_id')
        transfer = episode.get('transfer_of_id')
        if restart and transfer:
            raise ReportingRevisionError('Episode cannot be both restart and transfer')
        predecessor = restart or transfer
        if predecessor:
            predecessor = _uuid(predecessor, 'Invalid predecessor episode ID')
            if predecessor == episode_id:
                raise ReportingRevisionError('Episode cannot precede itself')
            episode_links.append((episode_number, predecessor))
        programme = []
        components = []
        for aim in episode['aims']:
            if not isinstance(aim, dict):
                raise ReportingRevisionError('Reporting snapshot contains an invalid aim')
            identity = _aim_identity(aim, episode_id)
            if identity[0] in identities or identity[1] in sequences:
                raise ReportingRevisionError('Duplicate logical aim or sequence across learner episodes')
            if identity[4] and identity[4] in software_ids:
                raise ReportingRevisionError('Software aim ID belongs to another logical aim')
            identities[identity[0]] = identity
            sequences.add(identity[1])
            if identity[4]:
                software_ids.add(identity[4])
            (programme if identity[2] == '1' else components).append(identity)
        linked_components = episode.get('continuing_component_ids', [])
        if not isinstance(linked_components, list):
            raise ReportingRevisionError('Continuing component links must be a list')
        linked_components = [_uuid(value, 'Invalid continuing component ID') for value in linked_components]
        if len(linked_components) != len(set(linked_components)):
            raise ReportingRevisionError('Duplicate continuing component link')
        closed_programme = len(programme) == 1 and any(
            aim.get('completion_status') in {'2', '3', '6'}
            for aim in episode['aims'] if aim.get('aim_type') == '1'
        )
        if len(programme) != 1 or not (components or linked_components or closed_programme):
            raise ReportingRevisionError('Funded standard episode needs one programme and a component aim')
        if programme[0][3] is not None or any(row[3] != programme[0][0] for row in components):
            raise ReportingRevisionError('Components must belong to their episode programme aim')
        continuing_links.extend((episode_id, linked_id) for linked_id in linked_components)
    if not identities:
        raise ReportingRevisionError('Whole-learner snapshot needs at least one reportable aim')
    numbers_by_id = {_uuid(row['episode_id'], 'Invalid reportable episode ID'): row['episode_number']
                     for row in snapshot['episodes']}
    for number, predecessor in episode_links:
        if predecessor in numbers_by_id and numbers_by_id[predecessor] >= number:
            raise ReportingRevisionError('Episode predecessor must have an earlier number')
    for episode_id, linked_id in continuing_links:
        if linked_id not in identities or identities[linked_id][2] != '3' or identities[linked_id][5] == episode_id:
            raise ReportingRevisionError('Continuing component link must target another episode component')
        if numbers_by_id[identities[linked_id][5]] >= numbers_by_id[episode_id]:
            raise ReportingRevisionError('Continuing component must originate in an earlier episode')
    return identities


def _check_record_list(records, label: str) -> None:
    if not isinstance(records, list) or any(not isinstance(row, dict) for row in records):
        raise ReportingRevisionError(f'{label} must be objects in a list')
    seen = set()
    for row in records:
        identity = row.get('id')
        if not isinstance(identity, str) or not identity or identity in seen:
            raise ReportingRevisionError(f'{label} need distinct stable IDs')
        seen.add(identity)


def _reject_floats(value) -> None:
    if isinstance(value, float):
        raise ReportingRevisionError('Reporting snapshot cannot contain floating-point values')
    if isinstance(value, dict):
        for child in value.values():
            _reject_floats(child)
    elif isinstance(value, list):
        for child in value:
            _reject_floats(child)


def validate_continuation(snapshot: dict, previous: dict | None = None, *,
                          required_previous_aim_ids: set[str] | None = None,
                          approved_removed_aim_ids: set[str] | None = None,
                          reference_change_approved: bool = False,
                          registry_max_sequence: int | None = None) -> None:
    """Validate one learner across all episodes, with explicit year obligations.

    A cross-year caller must supply the official/historical required aim set.
    Registry uniqueness still provides the final cross-year sequence guarantee.
    """
    current = _aims(snapshot)
    if previous is None:
        return
    earlier = _aims(previous)
    if (snapshot.get('provider'), (snapshot.get('learner') or {}).get('learner_uuid')) != (
            previous.get('provider'), (previous.get('learner') or {}).get('learner_uuid')):
        raise ReportingRevisionError('Provider or learner identity changed across revisions')
    same_year = snapshot.get('collection_year') == previous.get('collection_year')
    earlier_episodes = {str(uuid.UUID(str(row['episode_id']))): row for row in previous['episodes']}
    current_episodes = {str(uuid.UUID(str(row['episode_id']))): row for row in snapshot['episodes']}
    def aim_rows(document):
        return {str(uuid.UUID(str(aim.get('logical_aim_id') or aim['id']))): aim
                for episode in document['episodes'] for aim in episode['aims']}
    earlier_rows, current_rows = aim_rows(previous), aim_rows(snapshot)
    for episode_id in earlier_episodes.keys() & current_episodes.keys():
        old = earlier_episodes[episode_id]
        new = current_episodes[episode_id]
        if (old['episode_number'], old.get('restart_of_id'), old.get('transfer_of_id')) != (
                new['episode_number'], new.get('restart_of_id'), new.get('transfer_of_id')):
            raise ReportingRevisionError('Continuing episode identity or predecessor changed')
    if not same_year and required_previous_aim_ids is None:
        raise ReportingRevisionError('Cross-year reporting needs a reviewed required-aim set')
    removed = approved_removed_aim_ids or set()
    if removed - (set(earlier) - set(current)):
        raise ReportingRevisionError('Approved aim removal must identify a missing prior aim')
    required = (set(earlier) - removed) if same_year else required_previous_aim_ids or set()
    if not required <= set(current):
        raise ReportingRevisionError('A required previously reported aim is missing')
    for aim_id, old in earlier.items():
        if aim_id not in current:
            continue
        new = current[aim_id]
        if old[:3] != new[:3] or old[4] != new[4]:
            raise ReportingRevisionError('Continuing aim identity or sequence changed')
        if old[3] != new[3] or old[5] != new[5]:
            new_episode = current_episodes[new[5]]
            if (old[2] != '3' or new_episode.get('transfer_of_id') != old[5]
                    or old[5] == new[5]):
                raise ReportingRevisionError('Continuing aim parent or episode changed without transfer')
            if any(earlier_rows[aim_id].get(field) != current_rows[aim_id].get(field)
                   for field in ('start_date', 'planned_end_date')):
                raise ReportingRevisionError('Transferred continuing component keeps original start and planned end')
    old_ref = (previous.get('learner') or {}).get('learn_ref_number')
    new_ref = (snapshot.get('learner') or {}).get('learn_ref_number')
    if old_ref != new_ref and not reference_change_approved:
        raise ReportingRevisionError('Learner reference change needs authorised reconciliation')
    new_aims = [identity for aim_id, identity in current.items() if aim_id not in earlier]
    if new_aims:
        if not same_year and registry_max_sequence is None:
            raise ReportingRevisionError('New cross-year aims need the logical-aim sequence registry')
        highest = registry_max_sequence if registry_max_sequence is not None else max(row[1] for row in earlier.values())
        if any(identity[1] <= highest for identity in new_aims):
            raise ReportingRevisionError('New aims must use unused learner-wide sequences')


def canonical_snapshot(snapshot: dict, previous: dict | None = None, **continuation) -> tuple[str, str]:
    """Deterministic whole-learner UTF-8 JSON and SHA-256, without mutation."""
    validate_continuation(snapshot, previous, **continuation)
    ordered = copy.deepcopy(snapshot)
    _reject_floats(ordered)
    for field in ('learner_fam_records', 'provider_learner_monitoring_records', 'employment_records', 'health_records'):
        if field not in ordered:
            raise ReportingRevisionError(f'Missing learner-level {field}')
        _check_record_list(ordered[field], field)
    ordered['episodes'].sort(key=lambda row: (row.get('episode_number', 0), str(row['episode_id'])))
    if 'prior_attainment_records' in ordered:
        _check_record_list(ordered['prior_attainment_records'], 'Prior attainment records')
        ordered['prior_attainment_records'].sort(key=lambda row: (str(row.get('date_applies') or ''), str(row.get('id') or '')))
    for episode in ordered['episodes']:
        episode['aims'].sort(key=lambda aim: (aim['aim_seq_number'], str(aim.get('logical_aim_id') or aim['id'])))
        if 'continuing_component_ids' in episode:
            episode['continuing_component_ids'].sort()
        for aim in episode['aims']:
            for field in ('fam_records', 'hours_records', 'financial_records', 'provider_monitoring_records'):
                if field in aim:
                    _check_record_list(aim[field], 'Reporting child records')
                    aim[field].sort(key=lambda row: (
                        str(row.get('type') or row.get('occurrence') or ''), str(row.get('code') or ''),
                        str(row.get('date_from') or row.get('date') or ''), str(row.get('id') or ''),
                    ))
    for field in ('learner_fam_records', 'provider_learner_monitoring_records', 'employment_records', 'health_records'):
        if field in ordered:
            ordered[field].sort(key=lambda row: (
                str(row.get('date_from') or row.get('date') or ''),
                str(row.get('type') or row.get('occurrence') or ''),
                str(row.get('code') or ''), str(row.get('id') or ''),
            ))
    try:
        payload = json.dumps(ordered, sort_keys=True, separators=(',', ':'),
                             ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ReportingRevisionError('Reporting snapshot is not canonical JSON') from exc
    return payload, hashlib.sha256(payload.encode('utf-8')).hexdigest()
