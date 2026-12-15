"""Persistent calendar-only notices; academic outcomes remain read-only inputs."""
from copy import deepcopy
from programme_suitability.rpl_review import digest
from .requirements import requirements


def schedule_notification(saved, snapshot, required, summary, today):
    if not saved and (snapshot['status'] != 'approved' or 'proposedDeliveries' not in snapshot):
        return None
    # Existing submitted learners may have no calendar row from before this
    # feature. Their frozen proposal provides the read-only comparison baseline.
    previous = saved.academic_snapshot if saved else {**snapshot, 'status': 'provisional', 'deliveries': snapshot['proposedDeliveries']}
    previous_fingerprint = saved.academic_fingerprint if saved else digest(previous)
    notice = deepcopy(previous.get('_scheduleNotification'))
    old = {row['academicModuleId']: row for row in previous.get('deliveries', [])}
    current = {row['academicModuleId']: row for row in snapshot.get('deliveries', [])}

    def signature(row):
        return tuple(row.get(key) for key in ('id', 'revisionId', 'cohortId', 'groupId', 'start', 'end'))

    changes = [{'moduleId': key, 'name': current[key]['name'], 'kind': 'restored'} for key in sorted(current.keys() - old.keys())]
    changes += [{'moduleId': key, 'name': current[key]['name'], 'kind': 'changed'} for key in sorted(current.keys() & old.keys()) if signature(current[key]) != signature(old[key])]
    changes += [{'moduleId': key, 'name': old[key]['name'], 'kind': 'removed'} for key in sorted(old.keys() - current.keys())]

    def sessions(value):
        return [{key: event.get(key) for key in ('id', 'deliveryId', 'date', 'start', 'end')} for event in value.get('teaching', [])]

    teaching_changed = digest(sessions(previous)) != digest(sessions(snapshot))
    rules_changed = previous.get('schedulingRules') != snapshot.get('schedulingRules')
    period_changed = previous.get('supportPeriod') != snapshot.get('supportPeriod')
    if changes or teaching_changed or rules_changed or period_changed:
        # Pre-upgrade snapshots did not store the canonical confirmed ID. Equal
        # catalogue programme identities establish that the programme is still
        # the same; never infer it from its display name or recommendation.
        baseline = dict(previous)
        if not baseline.get('confirmedProgrammeId') and previous.get('programmeId') == snapshot.get('programmeId'):
            baseline['confirmedProgrammeId'] = snapshot.get('confirmedProgrammeId')
        previous_required = {row['id'] for row in requirements(baseline, today)[0]}
        additional = [{'id': row['id'], 'title': row['title']} for row in required if row['type'] == 'progress' and row['id'] not in previous_required]
        notice = {'id': digest({'before': previous_fingerprint, 'after': snapshot.get('fingerprint'), 'changes': changes, 'teaching': sessions(snapshot)}),
                  'acknowledged': False, 'academicStatus': snapshot['status'], 'changedModules': changes,
                  'additionalReviews': additional, 'teachingChanged': teaching_changed, 'rulesChanged': rules_changed,
                  'durationChanged': (previous.get('schedulingRules') or {}).get('meetingMinutes') != (snapshot.get('schedulingRules') or {}).get('meetingMinutes')}
    if notice:
        by_id = {row['id']: row for row in required}
        notice['rescheduling'] = [{'id': key, 'title': by_id[key]['title']} for key in summary['affected'] if key in by_id]
    return notice
