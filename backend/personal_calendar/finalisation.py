"""Final bookings in the existing hold ledger, never in the signature request.

Only the trusted internal-confirmation transition registers work. No historical
scan, retrospective adoption, independent signer or new queue is introduced.
"""
from copy import deepcopy
from datetime import datetime, timedelta
from uuid import UUID, uuid5

from django.conf import settings

from .graph_holds import PROPERTY, TEMPORARY_SUBJECTS, valid_event, retry_seconds

FINAL_PROPERTY = 'String {6b3d5b6c-5477-4bcf-b341-f5be1d1869d4} Name EnrolmentFinalBooking'
# Already-created holds retain this legacy title until normal final confirmation.
TEMPORARY_SUBJECT = 'Temporary enrolment meeting reservation'


def enabled():
    from .holds import enabled as holds_enabled
    return holds_enabled() and bool(getattr(settings, 'PERSONAL_CALENDAR_OUTLOOK_FINALISATION_ENABLED', False))


def prepare(row, schedule, now):
    """Same routed transaction/row lock as both trusted signature evidences."""
    if not enabled() or not row.hold_operations:
        return
    entries = {entry['id']: entry for entry in schedule['entries']}
    from . import invitations
    people=invitations.recipients(row,row._state.db or 'default') if invitations.enabled() else None
    ops = deepcopy(row.hold_operations)
    for op in ops:
        if op.get('retired') or op.get('cleanup'):
            continue  # Keep pending retirement cleanup independent of booking.
        entry = entries.get(op['occurrenceId'])
        if (not entry or datetime.fromisoformat(entry['start']) != datetime.fromisoformat(op['start'])
                or datetime.fromisoformat(entry['end']) != datetime.fromisoformat(op['end'])):
            raise ValueError('Outlook hold does not match the signed meeting schedule.')
        op.update(finalisation=True, finalStamp=row.document_hash, meetingType=entry['type'],
            finalSubject=('Progress Review' if entry['type']=='progress' else 'Monthly Coaching Meeting')+f' | Learner {row.learner_id}',
            finalTransactionId=str(uuid5(UUID(op['identity']), 'final:'+row.document_hash)),
            stage='final_verify' if op.get('eventId') else 'final_discover',
            attempts=0, error='', nextAttemptAt=max(now, datetime.fromisoformat(op['nextAttemptAt'])).isoformat())
        if people is not None:invitations.prepare(op,entry,people)
    row.hold_operations = ops
    invitations.persist(row)
    # Revoke an in-flight temporary worker's lease: it must not overwrite this
    # durable intent with a pre-signature response. Unknown POSTs retain markers.
    row.hold_state='pending';row.hold_next_attempt_at=now
    row.hold_lease_id=None;row.hold_lease_until=None
    row.save(update_fields=['hold_operations','hold_state','hold_next_attempt_at','hold_lease_id','hold_lease_until'])


def final_event(event, op):
    try:
        return bool(valid_event(event, op) and event.get('subject')==op['finalSubject'] and
            any(p.get('id')==FINAL_PROPERTY and p.get('value')==op['finalStamp']
                for p in event.get('singleValueExtendedProperties', [])))
    except (TypeError, AttributeError):
        return False


def safe_event(event, op):
    # A repurposed/cancelled/recurring event is never overwritten, even if its
    # original application marker survived the external edit.
    try:
        temporary=((event.get('subject')==TEMPORARY_SUBJECT or (
            op.get('meetingType') in TEMPORARY_SUBJECTS and event.get('subject')==TEMPORARY_SUBJECTS[op['meetingType']])) and not any(
            p.get('id')==FINAL_PROPERTY for p in event.get('singleValueExtendedProperties', [])))
        return bool(valid_event(event, op) and event.get('isCancelled') is False
            and event.get('isAllDay') is False and event.get('recurrence') is None
            and event.get('type')=='singleInstance' and (temporary or final_event(event,op)))
    except (TypeError, AttributeError):
        return False


def interval_clear(body, op, *, verify=None):
    """Bounded complete calendarView; exclude only the exact verified own event."""
    from .graph_availability import instant
    events=body.get('value')
    if not isinstance(events,list) or body.get('@odata.nextLink'):
        return False, 'calendar_coverage_review'
    own=[];start=datetime.fromisoformat(op['start']);end=datetime.fromisoformat(op['end'])
    for event in events:
        if not isinstance(event,dict):return False,'calendar_coverage_review'
        if op.get('eventId') and event.get('id')==op['eventId']:
            if not (verify or safe_event)(event,op) or event['@odata.etag']!=op.get('etag'):
                return False,'event_identity_review'
            own.append(event);continue
        if event.get('showAs')=='free':continue
        try:
            a,b=instant(event['start']),instant(event['end'])
            if a>=b:raise ValueError()
        except (ValueError,TypeError,KeyError):return False,'calendar_coverage_review'
        if a<end and start<b:return False,'external_conflict_review'
    if op.get('eventId') and len(own)!=1:return False,'event_identity_review'
    return True,''


def apply(op, response, now):
    stage=op['stage'];status=response.get('status');body=response.get('body') or {}
    if not isinstance(body,dict):body={};status=503
    success=False;reason='event_identity_review'
    if stage=='final_verify' and status==200 and safe_event(body,op):
        op['etag']=body['@odata.etag']
        if not final_event(body,op) and op.get('promotionAcknowledged'):
            # A successful PATCH acknowledgement is not proof of completion.
            # Bound stale/inconsistent read recovery instead of endlessly
            # issuing the same acknowledged mutation on every worker run.
            status=503
        else:
            op['stage']='finalised' if final_event(body,op) else 'final_conflicts'
            op['creationUncertain']=False;success=True
    elif stage=='final_verify' and status==404 and isinstance(body.get('error'),dict) and body['error'].get('code')=='ErrorItemNotFound':
        op.setdefault('eventHistory',[]).append({'eventId':op['eventId'],'missingVerifiedAt':now.isoformat()})
        op['eventId']='';op.pop('etag',None);op['stage']='final_discover';success=True
    elif stage=='final_discover' and status==200:
        events=body.get('value')
        if isinstance(events,list) and not body.get('@odata.nextLink') and len(events)<=1:
            if not events:
                if op.get('creationUncertain'):status=503
                else:op['stage']='final_conflicts';success=True
            elif isinstance(events[0],dict) and events[0].get('id'):
                candidate={**op,'eventId':events[0]['id']}
                if safe_event(events[0],candidate):
                    op['eventId']=candidate['eventId'];op['etag']=events[0]['@odata.etag']
                    op['creationUncertain']=False
                    op['stage']='finalised' if final_event(events[0],op) else 'final_conflicts';success=True
    elif stage=='final_conflicts' and status==200:
        clear,reason=interval_clear(body,op)
        if clear:op['stage']='final_promote' if op.get('eventId') else 'final_create';success=True
    elif stage=='final_promote' and status==200:
        op['stage']='final_verify';op['promotionAcknowledged']=True;success=True
    elif stage=='final_create' and status==201 and isinstance(body.get('id'),str) and body['id']:
        op['eventId']=body['id'];op['creationUncertain']=False;op['stage']='final_verify';success=True
    if success:
        op['error']='';op['nextAttemptAt']=now.isoformat()
        if op['stage']=='finalised':op['finalisedAt']=now.isoformat()
        return
    op['attempts']+=1
    retryable=status in (401,408,409,412,429,500,502,503,504)
    if stage=='final_create' and status in (400,401,403,404,422,429):op['creationUncertain']=False
    op['error']='graph_retry' if retryable else reason
    from .holds import MAX_ATTEMPTS
    if not retryable or op['attempts']>=MAX_ATTEMPTS:
        op['stage']='failed'
    else:
        # Re-read the event and exact interval before retrying any mutation.
        if stage in ('final_create','final_conflicts') and not op.get('eventId'):op['stage']='final_discover'
        elif stage in ('final_promote','final_conflicts'):op['stage']='final_verify'
        headers=response.get('headers') or {}
        op['nextAttemptAt']=(now+timedelta(seconds=retry_seconds(headers if isinstance(headers,dict) else {},op['attempts'],now))).isoformat()
    from .integration_diagnostics import record_failure
    record_failure(op,stage,response,now,reason,retryable,effective_status=status)


def diagnostic(row):
    ops=[op for op in row.hold_operations if op.get('finalisation') and not op.get('retired')]
    done=sum(bool(op.get('finalisedAt')) for op in ops)
    failed=sum(op['stage']=='failed' and not op.get('finalisedAt') for op in ops)
    return {'state':'not_requested' if not ops else 'attention_required' if failed else 'finalised' if done==len(ops) else 'pending',
        'operations':len(ops),'finalised':done,'failed':failed}
