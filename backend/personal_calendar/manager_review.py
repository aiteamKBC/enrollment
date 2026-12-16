"""Manager self-confirmation and staged PR replacement, under the original lease.

No Manager calendar access. Pending replacement slots/holds are separate from
current occurrences until verified; history lives inside the same reservation.
"""
from copy import deepcopy
from datetime import datetime, timezone as utc
from uuid import UUID, uuid4, uuid5

from django.conf import settings
from django.db import transaction, connections
from django.utils import timezone

from learner_api.models import EnrolmentUser, TrainingPlanDocument
from programme_suitability.rpl_review import digest
from . import reservations as r, occurrences, service, ownership, on_demand, recurring
from .models import MeetingReservation, LearningCalendar, LearningCalendarRevision, ProgressReview
from .policy import SUPPORT_MEETING_MINUTES


def enabled():
    return r.enabled() and bool(getattr(settings,'PERSONAL_CALENDAR_MANAGER_REVIEW_ENABLED',False))


def applies(row):return bool(enabled() and row and row.manager_review.get('required'))


def account_valid(account):
    return bool(account and account.is_active and account.role=='employer' and account.subject_type=='employer')


def learner_for(account,kind,learner_id,*,lock=False):
    if not account_valid(account):raise PermissionError('Not found.')
    query=EnrolmentUser.all_learners.filter(pk=learner_id,line_manager_contact_id=account.subject_id)
    if lock:
        r.require_same_database('enrolment')
        query=query.using('default').select_for_update(no_key=True)
    learner=query.only('id','username','programme','learner_type','line_manager_contact_id').first()
    if not learner or (learner.learner_type or 'apprenticeship')!=kind:raise PermissionError('Not found.')
    if lock:
        from login.models import LoginAccount
        if not LoginAccount.objects.using('default').select_for_update(no_key=True).filter(pk=account.pk,is_active=True,role='employer',subject_type='employer',subject_id=account.subject_id).exists():
            raise PermissionError('Not found.')
    return learner


def current(kind,learner_id,*,lock=False):
    calendars=LearningCalendar.objects.filter(learner_kind=kind,learner_id=learner_id).values('pk')
    query=MeetingReservation.objects.filter(calendar_id__in=calendars,learner_id=learner_id)
    if lock:query=query.select_for_update(no_key=True)
    return query.order_by('-version').first()


def pr_fingerprint(row,preferences=None):
    preferences=preferences if preferences is not None else r.frozen_preferences(row)
    return digest({key:{field:value.get(field) for field in ('occurrenceId','start','end','ownership','requirement')}
        for key,value in preferences.items() if value.get('requirement',{}).get('type')=='progress' or key.startswith('progress:')})


def confirmed(row,manager_id,preferences=None):
    evidence=row.manager_review.get('confirmation') or {}
    return bool(evidence.get('managerId')==manager_id and evidence.get('reservationId')==str(row.pk)
        and evidence.get('fingerprint')==pr_fingerprint(row,preferences) and not row.manager_review.get('pending'))


def validate(row,current_data,*,allow_confirmed=False):
    if not applies(row):raise r.ReservationError('This historical reservation is outside the Manager review workflow.')
    if not row or r.effective(row) not in (r.ACTIVE if allow_confirmed else ('temporarily_reserved',)):
        raise r.ReservationError('This reservation expired or is already confirmed. Use the learner rebooking workflow when required.')
    saved=r.frozen_preferences(row)
    if pr_fingerprint(row,current_data.get('preferences',{}))!=pr_fingerprint(row,saved):
        raise r.ReservationError('The persisted Progress Review schedule changed. A reviewed schedule version is required.')
    definitions={item['id']:item for item in current_data.get('requirements',[]) if item['type']=='progress'}
    ids={key for key,value in saved.items() if value.get('requirement',{}).get('type')=='progress' or key.startswith('progress:')}
    if set(definitions)!=ids:raise r.ReservationError('Progress Review requirements changed. The academic schedule requires review.')
    for key in ids:
        value=saved[key];req=definitions[key]
        for field in ('deliveryId','moduleId','windowStart','windowEnd','minutes','reviewNumber'):
            if value.get('requirement',{}).get(field)!=req.get(field):raise r.ReservationError('Progress Review academic requirements changed.')
        owner=ownership.at(req,value['date'])
        if owner.get('status')!='resolved' or owner!=value.get('ownership'):
            raise r.ReservationError('Progress Review ownership changed. Staff commitments require review.')
    if any(issue.get('protected') and issue.get('requirementId') in ids for issue in current_data.get('ownershipIssues',[])):
        raise r.ReservationError('Existing academic or staff commitments require review.')
    return saved


def confirmation(row,account,preferences):
    if timezone.now()>=row.expires_at:raise r.ReservationError('The original reservation expired before Manager confirmation completed.')
    return {'accountId':str(account.pk),'managerId':account.subject_id,'reservationId':str(row.pk),
        'scheduleVersion':row.version,'fingerprint':pr_fingerprint(row,preferences),'confirmedAt':timezone.now().isoformat()}


def review(kind,learner_id,account,*,queue_only=False):
    if not enabled():return {'enabled':False,'required':False}
    learner=learner_for(account,kind,learner_id);row=current(kind,learner_id)
    if not applies(row):return {'enabled':True,'required':False}
    data=(service.build(kind,learner_id,reservation=row,validation_only=True) if queue_only
          else service.build(kind,learner_id))
    preferences=r.frozen_preferences(row);issue=''
    if r.effective(row)=='temporarily_reserved':
        try:validate(row,data)
        except ValueError as exc:issue=str(exc)
    required=r.effective(row)=='temporarily_reserved' and (bool(issue) or not confirmed(row,account.subject_id))
    if queue_only:return {'enabled':True,'required':required}
    from .views import calendar_payload
    from types import SimpleNamespace
    projected=calendar_payload(data,SimpleNamespace(GET={'projection':'recurring'}))
    return {'enabled':True,'required':required,'learnerId':learner.pk,'kind':kind,'learnerName':learner.username or '',
        'programme':learner.programme or data.get('academic',{}).get('programmeName',''),'reservationId':str(row.pk),
        'version':row.version,'fingerprint':pr_fingerprint(row),'expiresAt':row.expires_at.isoformat(),
        'status':r.effective(row),'issue':issue,'pending':public_pending(row),'lastResult':row.manager_review.get('lastResult'),
        'signatureReady':bool(row.training_plan_id and row.document_hash and TrainingPlanDocument.objects.filter(pk=row.training_plan_id,learner_id=row.learner_id,status='active').exists()),
        'reviews':[{'id':key,'start':value['start'],'end':value['end'],'minutes':SUPPORT_MEETING_MINUTES,
            'staff':(value.get('ownership') or {}).get('name',''),'role':(value.get('ownership') or {}).get('role','')}
            for key,value in preferences.items() if key.startswith('progress:')],
        'calendar':projected,
        'confirmation':row.manager_review.get('confirmation') if not required else None}


def public_pending(row):
    pending=row.manager_review.get('pending')
    return {'requestId':pending['requestId'],'state':pending['state']} if pending else None


def assert_version(row,body):
    if not row or body.get('reservationId')!=str(row.pk) or body.get('version')!=row.version or body.get('fingerprint')!=pr_fingerprint(row):
        raise r.ReservationError('The schedule version changed. Reload the Manager review.')


def confirm(kind,learner_id,account,body):
    if not enabled():raise r.ReservationError('Manager schedule review is disabled.')
    with transaction.atomic():
        learner=learner_for(account,kind,learner_id,lock=True)
        row=current(kind,learner_id,lock=True)
        assert_version(row,body)
        if row.manager_review.get('pending'):raise r.ReservationError('A replacement is still pending. Refresh its status.')
        data=service.build(kind,learner_id);saved=validate(row,data)
        if not confirmed(row,learner.line_manager_contact_id,saved):
            metadata=deepcopy(row.manager_review);metadata['confirmation']=confirmation(row,account,saved)
            row.manager_review=metadata;row.save(update_fields=['manager_review'])
        if timezone.now()>=row.expires_at:raise r.ReservationError('The original reservation expired during Manager confirmation.')
    return {'state':'confirmed','version':row.version}


def require_confirmation(row,using='default'):
    if not applies(row):return
    # Both trusted signatures already confirmed this immutable commitment.
    # Later Manager reassignment cannot remove historical evidence or prevent
    # the Provider completing the existing document workflow.
    if r.effective(row)=='confirmed_internally':return
    manager=EnrolmentUser.all_learners.using(using).filter(pk=row.learner_id).values_list('line_manager_contact_id',flat=True).get()
    # Document issuance/signing may hold this row on the enrolment connection.
    # Re-locking it through default would wait on our own outer transaction.
    data=service.build(row.calendar.learner_kind,row.learner_id,reservation=row)
    validate(row,data,allow_confirmed=True)
    if not confirmed(row,manager):raise r.ReservationError('The current Progress Review schedule requires Manager confirmation before Training Plan issuance or signature.')


def candidates(current_data,raw,available):
    if not isinstance(raw,dict) or set(raw)!={'progress'}:raise ValueError('Only the recurring Progress Review preference can be changed.')
    plan=service.preview(current_data,raw,available=available)
    if not plan['complete'] or not plan.get('ownershipReady'):raise ValueError('A complete eligible Progress Review schedule could not be calculated.')
    return plan


class StaffCommitments(ownership.LocalStaffResources):
    """Recheck confirmed legacy occurrences under the same resource locks."""
    def __init__(self,calendar_id):self.calendar_id=calendar_id
    def confirmed_intervals(self,keys,window_start,window_end):
        identities=[key.removeprefix('staff:') for key in keys]
        for model in occurrences.MODELS:
            query=model.objects.filter(required=True,status='confirmed',start_at__lt=window_end,end_at__gt=window_start,
                metadata__ownership__staffUuid__in=identities).exclude(calendar_id=self.calendar_id)
            for identity,a,b in query.values_list('metadata__ownership__staffUuid','start_at','end_at'):
                yield {'staff:'+identity},a,b


def preview(kind,learner_id,account,raw,*,provider=None):
    learner_for(account,kind,learner_id)
    row=current(kind,learner_id);data=service.build(kind,learner_id);validate(row,data)
    if not isinstance(raw,dict) or set(raw)!={'progress'}:raise ValueError('Only recurring Progress Reviews may be changed.')
    recurring.normalize(raw,data['schedulingRules']['category'])
    target=pr_context(data)
    observation=on_demand.fetch(target,kind,learner_id,str(account.pk),provider=provider)
    available=on_demand.restore(observation['token'],target,kind,learner_id,str(account.pk))
    # A preview must identify unavailable individual reviews. Actual replacement
    # still uses candidates(), requiring a complete owned schedule under locks.
    return service.preview(data,raw,available=available),observation


def pr_context(data):
    target=deepcopy(data)
    target['requirements']=[item for item in data['requirements'] if item['type']=='progress']
    target['contextKey']=digest({'source':data['contextKey'],'scope':'manager-progress-only'})
    return target


def reschedule(kind,learner_id,account,body,*,provider=None):
    if not enabled():raise r.ReservationError('Manager schedule review is disabled.')
    try:request_id=str(UUID(str(body.get('requestId'))))
    except (ValueError,TypeError):raise ValueError('A stable rescheduling request ID is required.')
    learner_for(account,kind,learner_id)
    initial=current(kind,learner_id)
    if initial:
        history=initial.manager_review.get('requests',{})
        if request_id in history:
            if history[request_id]['input']!=digest(body.get('recurring')):raise ValueError('Request ID already belongs to different preferences.')
            return history[request_id]['result']
        pending=initial.manager_review.get('pending')
        if pending:
            if r.effective(initial)!='temporarily_reserved':raise r.ReservationError('The original reservation expired. The learner must rebook.')
            if pending['requestId']==request_id and pending['input']==digest(body.get('recurring')):return {'state':'pending','requestId':request_id}
            raise ValueError('A replacement operation is already pending.')
    data=service.build(kind,learner_id);saved=validate(initial,data);assert_version(initial,body)
    raw=body.get('recurring')
    if not isinstance(raw,dict) or set(raw)!={'progress'}:raise ValueError('Only recurring Progress Reviews may be changed.')
    recurring.normalize(raw,data['schedulingRules']['category'])
    target=pr_context(data)
    observed=on_demand.fetch(target,kind,learner_id,str(account.pk),provider=provider)
    if observed['status']!='ready':raise ValueError('Fresh staff availability could not be verified.')
    with transaction.atomic():
        learner=learner_for(account,kind,learner_id,lock=True)
        calendar=LearningCalendar.objects.select_for_update(no_key=True).get(pk=initial.calendar_id,learner_id=learner_id)
        row=current(kind,learner_id,lock=True)
        completed=row.manager_review.get('requests',{}).get(request_id) if row else None
        if completed:
            if completed['input']!=digest(body.get('recurring')):raise ValueError('Request ID already belongs to different preferences.')
            return completed['result']
        assert_version(row,body)
        pending=row.manager_review.get('pending')
        if pending:
            if r.effective(row)!='temporarily_reserved':raise ValueError('The original reservation expired.')
            if pending['requestId']==request_id and pending['input']==digest(body.get('recurring')):
                return {'state':'pending','requestId':request_id}
            raise ValueError('Another replacement is already pending.')
        if row.hold_state!='ready':raise ValueError('The current temporary holds must finish synchronising before rescheduling.')
        r.lock_ownership(data)
        fresh=service.build(kind,learner_id);saved=validate(row,fresh)
        available=on_demand.restore(observed['token'],pr_context(fresh),kind,learner_id,str(account.pk))
        proposed=candidates(fresh,body.get('recurring'),available)
        changed={key:value for key,value in proposed['preferences'].items() if
            any(value.get(field)!=saved.get(key,{}).get(field) for field in ('start','end','ownership'))}
        if not changed:
            result={'state':'confirmed','version':row.version}
            metadata=deepcopy(row.manager_review);metadata['confirmation']=confirmation(row,account,saved)
            metadata.setdefault('requests',{})[request_id]={'input':digest(body['recurring']),'result':result}
            row.manager_review=metadata
            row.save(update_fields=['manager_review'])
            if timezone.now()>=row.expires_at:raise r.ReservationError('The original reservation expired during Manager confirmation.')
            return result
        ids={key:value['occurrenceId'] for key,value in saved.items()}
        for key,value in changed.items():
            value['occurrenceId']=ids[key]
            value['requirement']=deepcopy(saved[key]['requirement'])
        now=timezone.now()
        resources={value['occurrenceId']:['staff:'+value['ownership']['staffUuid']] for value in changed.values()}
        r.protect_slots(calendar,resources,changed,StaffCommitments(calendar.pk),now)
        from .availability import overlaps
        unaffected=[value for key,value in saved.items() if key not in changed]
        if any(overlaps(datetime.fromisoformat(v['start']),datetime.fromisoformat(v['end']),unaffected) for v in changed.values()):
            raise ValueError('A replacement Progress Review overlaps an existing MCM or review.')
        if timezone.now()>=row.expires_at:raise ValueError('The original reservation expired during rescheduling.')
        metadata=deepcopy(row.manager_review)
        metadata['pending']={'requestId':request_id,'input':digest(body['recurring']),'state':'creating','managerId':learner.line_manager_contact_id,
            'accountId':str(account.pk),'baseVersion':row.version,'baseFingerprint':pr_fingerprint(row),'contextKey':fresh['contextKey'],
            'preferences':changed,'recurring':proposed['recurring']['progress'],'resourceBindings':resources,
            'originalBindings':deepcopy(row.resource_bindings),'createdAt':now.isoformat()}
        operations=deepcopy(row.hold_operations)
        for key,value in changed.items():
            old=next((op for op in operations if op['occurrenceId']==value['occurrenceId'] and op['stage']=='verified' and not op.get('retired')),None)
            if not old:raise ValueError('The current Progress Review hold identity is unavailable.')
            operation=str(uuid5(UUID(request_id),value['occurrenceId']))
            operations.append({'identity':operation,'reservationId':str(row.pk),'version':row.version+1,
                'occurrenceId':value['occurrenceId'],'meetingType':value['requirement']['type'],
                'staffUuid':value['ownership']['staffUuid'],
                'mailbox':value['ownership']['email'].casefold(),'start':datetime.fromisoformat(value['start']).astimezone(utc.utc).isoformat(),
                'end':datetime.fromisoformat(value['end']).astimezone(utc.utc).isoformat(),
                'eventId':'','stage':'discover','attempts':0,'nextAttemptAt':now.isoformat(),'error':'','replacement':request_id,'replaces':old['identity']})
        # Include staged owners in the existing resource GIN index; restore exact
        # bindings on abort or recompute them on promotion.
        bindings=deepcopy(row.resource_bindings)
        for identity,keys in resources.items():bindings[identity]=sorted(set(bindings.get(identity,[])+keys))
        row.manager_review=metadata;row.resource_bindings=bindings;row.hold_operations=operations
        row.hold_state='pending';row.hold_next_attempt_at=now
        row.save(update_fields=['manager_review','resource_bindings','hold_operations','hold_state','hold_next_attempt_at'])
        if timezone.now()>=row.expires_at or service.academic.resolve(kind,learner_id).get('fingerprint')!=fresh['academic'].get('fingerprint'):
            raise ValueError('The reservation expired or the academic decision changed during the save.')
    return {'state':'pending','requestId':request_id}


def cleanup_operation(op,now):
    if op['stage'] in ('deleted','absent'):return
    op.update(cleanup=True,retired=True,stage='delete_verify' if op.get('eventId') else 'discover',attempts=0,
        nextAttemptAt=max(now,datetime.fromisoformat(op['nextAttemptAt'])).isoformat())


def settle(row,now):
    """Under reservation lock in the existing hold worker; no external calls."""
    pending=row.manager_review.get('pending')
    if not pending:return False
    ops=row.hold_operations;selected=[o for o in ops if o.get('replacement')==pending['requestId']]
    failed=any(o['stage']=='failed' for o in selected)
    expired=r.effective(row,now)!='temporarily_reserved'
    if not expired and not failed and not all(o['stage']=='verified' for o in selected):return True
    kind=row.calendar.learner_kind
    learner=EnrolmentUser.all_learners.only('id','line_manager_contact_id').get(pk=row.learner_id)
    current_data=service.build(kind,row.learner_id)
    reason=''
    try:
        r.lock_ownership(current_data)
        validate(row,current_data)
        if learner.line_manager_contact_id!=pending['managerId']:raise ValueError('Manager assignment changed.')
        from login.models import LoginAccount
        if not LoginAccount.objects.using('default').select_for_update(no_key=True).filter(pk=pending['accountId'],subject_type='employer',subject_id=pending['managerId'],role='employer',is_active=True).first():
            raise ValueError('The authorising Manager account is no longer active.')
        if row.version!=pending['baseVersion'] or pr_fingerprint(row)!=pending['baseFingerprint']:raise ValueError('Schedule version changed.')
        if current_data['contextKey']!=pending['contextKey']:raise ValueError('Academic schedule changed.')
        if failed:raise ValueError('Replacement holds could not be verified.')
    except ValueError as exc:reason=str(exc)
    metadata=deepcopy(row.manager_review);request_id=pending['requestId']
    if reason:
        for op in selected:cleanup_operation(op,now)
        row.resource_bindings=pending['originalBindings']
        result={'state':'failed','reason':reason,'requestId':request_id}
    else:
        calendar=LearningCalendar.objects.select_for_update(no_key=True).get(pk=row.calendar_id)
        preferences=occurrences.read(calendar);preferences.update(pending['preferences'])
        snapshot=deepcopy(calendar.academic_snapshot);snapshot.setdefault('_recurringPreferences',{})['progress']=pending['recurring']
        calendar.revision+=1;calendar.academic_snapshot=snapshot;calendar.preferences=preferences
        calendar.save(update_fields=['revision','academic_snapshot','preferences','updated_at'])
        revision=LearningCalendarRevision.objects.create(calendar=calendar,number=calendar.revision,academic_snapshot=snapshot,
            preferences=preferences,summary={'event':'MANAGER_PR_RESCHEDULE','requestId':request_id},actor=pending['accountId'])
        for key,value in pending['preferences'].items():
            item=ProgressReview.objects.select_for_update(no_key=True).get(pk=value['occurrenceId'],learner_id=row.learner_id,calendar=calendar)
            if item.status in occurrences.PROTECTED or item.outlook_event_id:raise ValueError('A committed meeting cannot be replaced.')
            item.start_at=datetime.fromisoformat(value['start']);item.end_at=datetime.fromisoformat(value['end']);item.actual_date=datetime.fromisoformat(value['date']).date()
            item.preference_revision=revision;item.metadata={**item.metadata,'ownership':value['ownership']}
            item.save(update_fields=['start_at','end_at','actual_date','preference_revision','metadata','updated_at'])
        metadata.setdefault('history',[]).append({'version':row.version,'scheduleRevision':row.schedule_revision_id,
            'scheduleHash':row.schedule_hash,'confirmation':metadata.get('confirmation'),'requestId':request_id,
            'trainingPlanId':str(row.training_plan_id) if row.training_plan_id else None,
            'documentRevisionId':str(row.document_revision_id) if row.document_revision_id else None})
        row.version+=1;row.schedule_revision=revision;row.schedule_hash=r.fingerprint(preferences,row.occurrence_ids)
        row.resource_bindings=deepcopy(pending['originalBindings']);row.resource_bindings.update(pending['resourceBindings'])
        # The issued document remains historical; a reviewed reissue is required.
        row.training_plan_id=None;row.document_revision_id=None;row.document_hash='';row.signature_evidence={}
        evidence={'pk':pending['accountId'],'subject_id':pending['managerId']}
        from types import SimpleNamespace
        metadata['confirmation']=confirmation(row,SimpleNamespace(**evidence),preferences)
        metadata['notification']={'id':request_id,'message':'Your Progress Review schedule has been updated by your manager.','createdAt':now.isoformat()}
        for op in selected:
            old=next(o for o in ops if o['identity']==op['replaces']);cleanup_operation(old,now)
        result={'state':'rescheduled','version':row.version,'requestId':request_id}
    metadata.setdefault('requests',{})[request_id]={'input':pending['input'],'result':result}
    metadata['lastResult']=result
    metadata.pop('pending',None);row.manager_review=metadata;row.hold_operations=ops
    row.save(update_fields=['manager_review','hold_operations','resource_bindings','version','schedule_revision','schedule_hash',
        'training_plan','document_revision_id','document_hash','signature_evidence'])
    if result['state']=='rescheduled' and (timezone.now()>=row.expires_at or
            service.academic.resolve(kind,row.learner_id).get('fingerprint')!=current_data['academic'].get('fingerprint')):
        # Roll back this short promotion transaction. The durable verified
        # candidates are recovered/compensated after the lease expires.
        raise r.ReservationError('The original reservation expired or the academic decision changed during promotion.')
    return True


def lock_context(row):
    """Same order as Manager saves; prevents calendar/reservation lock inversion."""
    if enabled() and row.manager_review.get('pending'):
        r.require_same_database('enrolment')
        EnrolmentUser.all_learners.using('default').select_for_update(no_key=True).only('id').get(pk=row.learner_id)
        LearningCalendar.objects.select_for_update(no_key=True).only('id').get(pk=row.calendar_id)


def staged_intervals(resources,start,end,*,calendar_id=None,using='default',now=None):
    if not enabled() or not resources:return {}
    now=now or timezone.now();contains,args=r.resource_predicate(sorted(resources))
    sql='''SELECT DISTINCT 'staff:'||(value->'ownership'->>'staffUuid'),
        (value->>'start')::timestamptz,(value->>'end')::timestamptz
        FROM curriculum.personal_calendar_meeting_reservations r
        CROSS JOIN LATERAL jsonb_each(COALESCE(r.manager_review->'pending'->'preferences','{}'::jsonb)) item
        WHERE r.status='temporarily_reserved' AND r.expires_at>%s AND r.calendar_id<>%s
        AND ('''+contains+''') AND ('staff:'||(value->'ownership'->>'staffUuid'))=ANY(%s::text[])
        AND (value->>'start')::timestamptz<%s AND (value->>'end')::timestamptz>%s'''
    result={key:[] for key in resources}
    with connections[using].cursor() as cursor:
        cursor.execute(sql,[now,calendar_id or -1]+args+[sorted(resources),end,start])
        for key,a,b in cursor.fetchall():result[key].append((a,b))
    return result


def queue(account):
    if not enabled():return {'enabled':False,'review':None}
    if not account_valid(account):raise PermissionError('Not found.')
    learners=EnrolmentUser.all_learners.filter(line_manager_contact_id=account.subject_id).values('pk')
    # Only this Manager's active reservations; never all learners or calendars.
    rows=MeetingReservation.objects.filter(learner_id__in=learners,status='temporarily_reserved',expires_at__gt=timezone.now(),manager_review__required=True).select_related('calendar').order_by('expires_at')
    for row in rows.iterator(chunk_size=50):
        value=review(row.calendar.learner_kind,row.learner_id,account,queue_only=True)
        if value['required']:
            # Reload the full authorised view only for an actionable popup.
            value=review(row.calendar.learner_kind,row.learner_id,account)
            if value['required']:return {'enabled':True,'review':value}
    return {'enabled':True,'review':None}
