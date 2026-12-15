"""Durable per-reservation hold saga; all network work is outside row locks."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone as utc
from uuid import uuid4, uuid5

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import MeetingReservation
from . import reservations
from .graph_holds import HoldClient, valid_event, retry_seconds

MAX_ATTEMPTS = 8
LEASE = timedelta(minutes=5)
TERMINAL = ('verified','finalised','attendees_synced','deleted','absent','failed')


def enabled():
    return reservations.enabled() and bool(getattr(settings,'PERSONAL_CALENDAR_OUTLOOK_HOLDS_ENABLED',False))


def prepare(row, rows):
    """Called within atomic complete-schedule reservation creation only."""
    if not enabled():
        return
    operations = []
    for occurrence in rows:
        if occurrence.status in ('confirmed','historical','cancelled','superseded'):
            continue
        owner = occurrence.metadata.get('ownership') or {}
        if owner.get('status') != 'resolved' or not owner.get('staffUuid') or not owner.get('email'):
            raise reservations.ReservationError('A responsible staff mailbox must be resolved for every temporary hold.')
        identity = str(uuid5(row.pk, str(occurrence.pk)))
        operations.append({'identity':identity,'reservationId':str(row.pk),'version':row.version,
            'occurrenceId':str(occurrence.pk),'meetingType':occurrence.preference_key,
            'staffUuid':owner['staffUuid'],'mailbox':owner['email'].casefold(),
            'start':occurrence.start_at.astimezone(utc.utc).isoformat(),'end':occurrence.end_at.astimezone(utc.utc).isoformat(),
            'eventId':'','stage':'discover','attempts':0,'nextAttemptAt':row.created_at.isoformat(),'error':''})
    if not operations:
        raise reservations.ReservationError('No temporary holds are required.')
    row.hold_operations=operations;row.hold_state='pending';row.hold_next_attempt_at=row.created_at
    row.save(update_fields=['hold_operations','hold_state','hold_next_attempt_at'])


def pending_expiry(row, now):
    """Same row lock as signature confirmation; confirmed identities never enter cleanup."""
    if row.status == 'confirmed_internally' or row.hold_state in ('not_requested','cleaned'):
        return
    if row.status not in ('expired','superseded','requires_rescheduling') and now < row.expires_at:
        return
    ops=deepcopy(row.hold_operations)
    for op in ops:
        if not op.get('cleanup') and op['stage'] not in ('deleted','absent'):
            # Discover even unknown creations: a response may have been lost.
            op['stage']='delete_verify' if op.get('eventId') else 'discover'
            # A Graph Retry-After remains valid across the expiry transition.
            op['nextAttemptAt']=max(now,datetime.fromisoformat(op['nextAttemptAt'])).isoformat()
            op['cleanup']=True
            op['creationError']=op.get('error','')
            op['attempts']=0
    row.hold_operations=ops
    if row.hold_state!='processing':row.hold_state='cleanup_pending'
    row.hold_next_attempt_at=now
    row.save(update_fields=['hold_operations','hold_state','hold_next_attempt_at'])


def due_queryset(now, reservation_id=None):
    due = Q(hold_state__in=('pending','cleanup_pending'),hold_next_attempt_at__lte=now)
    abandoned = Q(hold_state='processing',hold_lease_until__lte=now)
    query=MeetingReservation.objects.select_for_update(skip_locked=True,no_key=True).filter(due|abandoned)
    if reservation_id is not None:query=query.filter(pk=reservation_id)
    return query.order_by('hold_next_attempt_at','pk')[:1]


def claim(now, reservation_id=None):
    """Two indexed predicates; bounded, skip-locked, no learner scans."""
    with transaction.atomic():
        row=next(iter(due_queryset(now,reservation_id)),None)
        if row is None:
            return None
        reservations.expire_locked(row, now)
        cleanup=row.status in ('expired','superseded','requires_rescheduling')
        if cleanup:
            pending_expiry(row,now)
        ops=deepcopy(row.hold_operations)
        for op in ops:
            # An interrupted POST is recovered by operation-marker discovery.
            if row.hold_state=='processing' and op['stage']=='create':
                op['stage']='discover'
            elif row.hold_state=='processing' and op['stage']=='final_create':
                op['stage']='final_discover'
            elif row.hold_state=='processing' and op['stage']=='final_promote':
                op['stage']='final_verify'
            elif row.hold_state=='processing' and op['stage'] in ('teams_enable','teams_invite'):
                op['stage']='teams_verify'
        row.hold_operations=ops;row.hold_state='processing'
        row.hold_lease_id=uuid4();row.hold_lease_until=now+LEASE
        row.save(update_fields=['hold_operations','hold_state','hold_lease_id','hold_lease_until'])
        return row, cleanup


def apply(op, response, cleanup, now):
    """Persist only codes, never Graph titles, descriptions, attendee data or tokens."""
    if op.get('finalisation') and not op.get('cleanup'):
        from . import invitations
        if op['stage'].startswith('teams_'):
            invitations.apply(op,response,now)
            return
        from .finalisation import apply as apply_final
        apply_final(op,response,now)
        invitations.after_final(op,now)
        return
    stage=op['stage'];status=response.get('status');body=response.get('body') or {}
    if not isinstance(body,dict):body={};status=503
    success=False
    if stage=='discover' and status==200:
        events=body.get('value')
        if isinstance(events,list) and not body.get('@odata.nextLink') and len(events)<=1:
            if not events:
                if cleanup and op.get('creationUncertain'):
                    # A timed-out POST is not proved absent by one empty read.
                    # Keep recovering; exhausted uncertainty requires review.
                    status=503
                else:
                    op['stage']='absent' if cleanup else 'create';success=True
            elif isinstance(events[0],dict) and events[0].get('id'):
                found=events[0]['id']
                if not op.get('eventId') or op['eventId']==found:
                    op['eventId']=found
                    if valid_event(events[0],op):
                        op['creationUncertain']=False
                        op['etag']=events[0]['@odata.etag'];op['stage']='delete' if cleanup else 'verified';success=True
    elif stage=='create' and status==201 and body.get('id'):
        op['creationUncertain']=False
        op['eventId']=body['id'];op['stage']='delete_verify' if cleanup else 'verify';success=True
    elif stage in ('verify','delete_verify') and status==200 and valid_event(body,op):
        op['etag']=body['@odata.etag'];op['stage']='delete' if cleanup else 'verified';success=True
    elif stage=='delete' and status==204:
        op['stage']='deleted';success=True
    elif stage in ('delete_verify','delete') and status==404 and op.get('eventId') and body.get('error',{}).get('code')=='ErrorItemNotFound':
        # Exact persisted mailbox/event endpoint only; generic 404 is not success.
        op['stage']='deleted';success=True
    if success:
        op['error']='';op['nextAttemptAt']=now.isoformat()
        return
    if stage=='create' and status in (400,401,403,404,422,429):
        op['creationUncertain']=False  # A definite rejection, not a lost success.
    op['attempts']+=1
    retryable=status in (401,408,409,412,429,500,502,503,504)
    op['error']='graph_retry' if retryable else 'identity_or_permission_review'
    if op['attempts']>=MAX_ATTEMPTS or not retryable:
        op['stage']='failed'
    else:
        # Never replay an uncertain POST without first looking up its marker.
        if stage=='create':op['stage']='discover'
        if stage=='delete':op['stage']='delete_verify'
        op['nextAttemptAt']=(now+timedelta(seconds=retry_seconds(response.get('headers',{}),op['attempts'],now))).isoformat()
    from .integration_diagnostics import record_failure
    record_failure(op,stage,response,now,op['error'],retryable,effective_status=status)


def process_claim(row, cleanup, client, *, max_rounds=5):
    from . import manager_review
    lease=row.hold_lease_id
    for _ in range(max_rounds):
        now=timezone.now()
        # Revalidate deadline and lease before each batch, then release all locks.
        with transaction.atomic():
            manager_review.lock_context(row)
            current=MeetingReservation.objects.select_for_update(no_key=True).get(pk=row.pk)
            if current.hold_lease_id!=lease or current.hold_lease_until<=now:
                return
            if cleanup and current.status=='confirmed_internally':
                raise RuntimeError('Confirmed hold identities cannot enter cleanup.')
            reservations.expire_locked(current,now)
            became_expired=current.status in ('expired','superseded','requires_rescheduling')
            if became_expired and not cleanup:
                pending_expiry(current,now);cleanup=True
            ops=deepcopy(current.hold_operations)
            from .finalisation import enabled as final_enabled
            from .invitations import enabled as invitations_enabled
            jobs=[op for op in ops if op['stage'] not in TERMINAL and datetime.fromisoformat(op['nextAttemptAt'])<=now
                and (not op.get('finalisation') or op.get('cleanup') or (final_enabled() and current.status=='confirmed_internally'))
                and (not op['stage'].startswith('teams_') or invitations_enabled())][:20]
            if not jobs:
                break
            # Older pending operations predate meeting-type-specific subjects.
            # Resolve their type from this reservation's saved schedule only;
            # existing external events are never renamed by the hold worker.
            untyped=[op for op in jobs if op['stage'] in ('create','final_create') and not op.get('meetingType')]
            if untyped:
                types={value['occurrenceId']:value['requirement']['type']
                    for value in reservations.frozen_preferences(current).values()}
                for op in untyped:op['meetingType']=types[op['occurrenceId']]
            for op in jobs:
                if op['stage'] in ('create','final_create'):op['creationUncertain']=True
                if op['stage']=='teams_enable':op['teamsEnableUncertain']=True
                if op['stage']=='teams_invite':op['invitationUncertain']=True
            current.hold_operations=ops
            current.hold_lease_until=now+LEASE
            current.save(update_fields=['hold_operations','hold_lease_until'])
        responses=client.batch([(op,op['stage']) for op in jobs])
        with transaction.atomic():
            manager_review.lock_context(row)
            current=MeetingReservation.objects.select_for_update(no_key=True).get(pk=row.pk)
            if current.hold_lease_id!=lease:
                return  # A new worker will rediscover any uncertain external result.
            cleanup=cleanup or reservations.effective(current) in ('expired','superseded','requires_rescheduling')
            by_id={op['identity']:op for op in ops}
            for index,op in enumerate(jobs):
                response=responses[index] if index<len(responses) else {'status':503}
                processed_at=timezone.now();stage=op['stage']
                apply(by_id[op['identity']],response,cleanup or bool(op.get('cleanup')),processed_at)
                from .integration_diagnostics import record_attempt
                record_attempt(by_id[op['identity']],stage,response,processed_at)
            current.hold_operations=ops;current.save(update_fields=['hold_operations'])
            from .invitations import persist
            persist(current,{op['identity'] for op in jobs})
    with transaction.atomic():
        manager_review.lock_context(row)
        current=MeetingReservation.objects.select_for_update(no_key=True).get(pk=row.pk)
        if current.hold_lease_id!=lease:
            return
        now=timezone.now();reservations.expire_locked(current,now)
        manager_review.settle(current,now)
        ops=current.hold_operations
        failed=any(op['stage']=='failed' for op in ops)
        original_failed=any(op['stage']=='failed' and not op.get('replacement') and not op.get('retired') for op in ops)
        if original_failed and current.status=='temporarily_reserved':
            current.status='requires_rescheduling';current.reason='Temporary Outlook holds could not be completed.'
            current.save(update_fields=['status','reason'])
            # Compensate every successful/uncertain creation, keeping failed IDs for review.
            pending_expiry(current,now);ops=current.hold_operations;cleanup=True
        pending=[op for op in ops if op['stage'] not in TERMINAL]
        if pending:
            current.hold_state='cleanup_pending' if cleanup else 'pending'
            current.hold_next_attempt_at=min(datetime.fromisoformat(op['nextAttemptAt']) for op in pending)
        else:
            current.hold_state='attention_required' if failed else 'cleaned' if cleanup else 'ready'
            current.hold_next_attempt_at=None
        current.hold_lease_id=None;current.hold_lease_until=None
        current.save(update_fields=['hold_state','hold_next_attempt_at','hold_lease_id','hold_lease_until'])


def run(*, limit=20, client=None, reservation_id=None):
    """Lazily construct Graph client: empty runs have zero Graph/OAuth requests."""
    if not enabled():
        return 0
    if client is None and not getattr(settings,'PERSONAL_CALENDAR_OUTLOOK_WRITES_ENABLED',False):
        return 0
    completed=0
    for _ in range(limit):
        job=claim(timezone.now(),reservation_id)
        if job is None:break
        row,cleanup=job
        client=client or HoldClient()
        process_claim(row,cleanup,client)
        completed+=1
    return completed


def diagnostic(row):
    active=[op for op in row.hold_operations if not op.get('retired')]
    current_ready=bool(active) and all((op['stage'] in ('verified','finalised','attendees_synced') or op.get('finalisedAt')) and not op.get('cleanup') for op in active)
    cleanup_pending=any(op.get('cleanup') and op['stage'] not in ('deleted','absent') for op in row.hold_operations)
    return {'state':row.hold_state,'cleanupPending':cleanup_pending or row.hold_state=='cleanup_pending',
        'currentReady':current_ready,
        'nextAttemptAt':row.hold_next_attempt_at.isoformat() if row.hold_next_attempt_at else None,
        'operations':len(row.hold_operations),'verified':sum(o['stage']=='verified' for o in row.hold_operations),
        'failed':sum(o['stage']=='failed' for o in row.hold_operations)}


def own_availability(current, kind, learner_id, provider):
    """Exclude only verified own live holds, checking all overlapping Outlook events.

    getSchedule has no event IDs; never subtract anonymous busy intervals. This
    bounded event-aware read runs on demand only, not on cleanup or a timer.
    Expired reservations never qualify, even if their holds remain busy.
    """
    if not enabled():return provider
    row=MeetingReservation.objects.filter(calendar__learner_kind=kind,learner_id=learner_id,
        status__in=reservations.ACTIVE).only('status','expires_at','hold_operations').first()
    if row is None or reservations.effective(row) not in reservations.ACTIVE:return provider
    ops=[o for o in row.hold_operations if o['stage']=='verified' and not o.get('retired')]
    if 'requirements' in current:
        wanted={current.get('preferences',{}).get(item['id'],{}).get('occurrenceId') for item in current['requirements']}
        ops=[o for o in ops if o['occurrenceId'] in wanted]
    if not ops:return provider
    from .policy import UK
    from .graph_availability import instant
    from datetime import time
    groups={}
    for op in ops:
        day=datetime.fromisoformat(op['start']).astimezone(UK).date()
        groups.setdefault((op['mailbox'],day),[]).append(op)
    jobs=[]
    for (mailbox,day),items in groups.items():
        first=datetime.combine(day,time.min,UK);last=datetime.combine(day+timedelta(days=1),time.min,UK)
        jobs.append(({**items[0],'start':first.astimezone(utc.utc).isoformat(),'end':last.astimezone(utc.utc).isoformat()},items,first,last))
    client=HoldClient(client=getattr(provider,'client',None));verified_days={}
    for offset in range(0,len(jobs),20):
        chunk=jobs[offset:offset+20]
        for (query,items,first,last),result in zip(chunk,client.batch([(query,'own_availability') for query,_,_,_ in chunk])):
            body=result.get('body') or {}
            if not isinstance(body,dict):continue
            events=body.get('value')
            if result.get('status')!=200 or body.get('@odata.nextLink') or not isinstance(events,list):continue
            if any(not isinstance(event,dict) for event in events):continue
            identities={op['eventId']:op for op in items}
            verified={event.get('id') for event in events if event.get('id') in identities and valid_event(event,identities[event['id']])}
            if verified!=set(identities):continue
            if any(sum(event.get('id')==identity for event in events)!=1 for identity in verified):continue
            try:
                busy=tuple((instant(event['start']),instant(event['end'])) for event in events
                    if event.get('id') not in verified and str(event.get('showAs','unknown')).lower()!='free')
            except (KeyError,TypeError,ValueError):continue
            if any(a>=b for a,b in busy):continue
            verified_days[(query['mailbox'],first.date())]=(first,last,busy)
    provider.client.metrics.update({'holdReadBatchRequests':client.metrics['batchRequests'],'holdReadOperations':client.metrics['operations']})
    class OwnAware:
        failures=provider.failures
        client=provider.client
        def available(self,mailbox,start,end):
            if provider.available(mailbox,start,end):return True
            box=str(mailbox).casefold();day=start.astimezone(UK).date()
            record=verified_days.get((box,day))
            if record is None or box in provider.failures:return False
            first,last,busy=record
            if not first<=start<end<=last:return False
            # Preserve observed working hours and complete coverage.
            from dataclasses import replace
            return any(replace(observation,busy=busy).free(start,end) for observation in provider.observations.get(box,[]))
    return OwnAware()
