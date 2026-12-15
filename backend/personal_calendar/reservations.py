"""Disabled-by-default internal leases. Local ownership; no external bookings."""
from contextvars import ContextVar
from copy import deepcopy
from datetime import datetime, timezone as utc
from hashlib import sha256
from uuid import UUID
import json
from django.conf import settings
from django.db import connections, transaction
from django.utils import timezone
from programme_suitability.rpl_review import digest
from enrolment_api.document_templates.registry import TemplateError
from .models import LearningCalendar, LearningCalendarRevision, MeetingReservation
from . import occurrences
from .policy import MEETING_RESERVATION_DURATION

RESERVATION_DURATION = MEETING_RESERVATION_DURATION
ACTIVE = ('temporarily_reserved','confirmed_internally')
EXPIRY_REASON = 'Required signatures were not recorded within 48 hours.'
_reserving = ContextVar('meeting_reservation_save', default=False)
_UNSET = object()


class ReservationError(TemplateError, ValueError):
    pass


def enabled():
    return bool(getattr(settings,'PERSONAL_CALENDAR_RESERVATIONS_ENABLED',False))


def require_same_database(using='enrolment'):
    def identity(alias):
        config=connections[alias].settings_dict
        return config['ENGINE'],config['NAME'],str(config.get('HOST','')).replace('-pooler.','.'),str(config.get('PORT') or '5432')
    if identity('default')!=identity(using):
        raise ReservationError('Meeting and document persistence must use the same Enrolment database.')


def effective(row, now=None):
    now = now or timezone.now()
    return 'expired' if row.status == 'temporarily_reserved' and now >= row.expires_at else row.status


def expire_locked(row, now):
    if effective(row,now) == 'expired' and row.status == 'temporarily_reserved':
        row.status='expired';row.expired_at=row.expires_at;row.reason=EXPIRY_REASON
        row.save(update_fields=['status','expired_at','reason'])
        from .holds import pending_expiry
        pending_expiry(row,now)
    return row


def current(kind, learner_id, using='default', *, summary_only=False):
    if not enabled(): return None
    with transaction.atomic(using=using):
        # A subquery keeps the lock on the reservation, not the joined calendar.
        # Django OF(self) emits an invalid qualified name for db_table schemas.
        calendars=LearningCalendar.objects.using(using).filter(learner_kind=kind,learner_id=learner_id).values('pk')
        query=MeetingReservation.objects.using(using).select_for_update(no_key=True).filter(calendar_id__in=calendars,learner_id=learner_id)
        if summary_only:
            fields=['id','request_id','created_at','status','version','expires_at','confirmed_at','expired_at','reason']
            from .holds import enabled as holds_enabled
            if holds_enabled():fields+=['hold_operations','hold_state','hold_next_attempt_at']
            query=query.only(*fields)
        row=query.order_by('-version').first()
        return expire_locked(row,timezone.now()) if row else None


def summary(row):
    value = {'enabled':enabled(),'id':str(row.pk) if row else None,'status':effective(row) if row else 'draft',
        'requestId':str(row.request_id) if row else None,'createdAt':row.created_at.isoformat() if row else None,
        'version':row.version if row else None,'expiresAt':row.expires_at.isoformat() if row else None,
        'confirmedAt':row.confirmed_at.isoformat() if row and row.confirmed_at else None,
        'rebookingRequired':bool(row and effective(row) in ('expired','requires_rescheduling')),
        'availability':'not_verified','bookingStatus':'not_connected'}
    from . import holds
    if row and holds.enabled():
        value['outlookHolds']=holds.diagnostic(row)
        value['bookingStatus']='temporary_holds_verified' if value['outlookHolds']['currentReady'] else 'temporary_holds_incomplete'
    elif holds.enabled():
        value['outlookHolds']={'state':'not_requested','cleanupPending':False,'nextAttemptAt':None,'operations':0,'verified':0,'failed':0}
    if row and holds.enabled():
        from .finalisation import diagnostic
        final=diagnostic(row)
        if final['operations']:
            value['outlookFinalisation']=final
            value['bookingStatus']='outlook_finalised' if final['state']=='finalised' else 'outlook_finalisation_attention_required' if final['state']=='attention_required' else 'outlook_finalisation_pending'
        from .invitations import diagnostic as invitation_diagnostic
        invitation=invitation_diagnostic(row)
        if invitation['operations']:value['outlookInvitations']=invitation
    return value


def observe(kind, learner_id):
    """Read an uncertain outcome without locks, expiry writes, Graph or academics.

    effective()/summary() still report the original deadline as expired. The
    existing expiry/signature worker retains all durable transition safeguards.
    """
    fields=['id','request_id','created_at','status','version','expires_at','confirmed_at','expired_at','reason']
    from . import holds
    if holds.enabled():fields+=['hold_operations','hold_state','hold_next_attempt_at']
    calendars=LearningCalendar.objects.filter(learner_kind=kind,learner_id=learner_id).values('pk')
    return MeetingReservation.objects.filter(calendar_id__in=calendars,learner_id=learner_id).only(*fields).order_by('-version').first()


def frozen_preferences(row):
    preferences=revision_data(row,'preferences')
    return {key:value for key,value in preferences.items() if value.get('occurrenceId') in row.occurrence_ids}


def revision_data(row,field):
    if getattr(row,'_reservation_cached_revision',None)!=row.schedule_revision_id:
        for name in ('preferences','academic_snapshot'):
            row.__dict__.pop('_reservation_'+name,None)
        row._reservation_cached_revision=row.schedule_revision_id
    cache_name='_reservation_'+field
    if not hasattr(row,cache_name):
        value=LearningCalendarRevision.objects.using(row._state.db or 'default').filter(
            pk=row.schedule_revision_id,calendar_id=row.calendar_id,calendar__learner_id=row.learner_id
        ).values_list(field,flat=True).get()
        setattr(row,cache_name,value)
    return getattr(row,cache_name)


def fingerprint(preferences,identities=None):
    return digest({k:{f:v.get(f) for f in ('occurrenceId','start','end','requirement')} for k,v in preferences.items()
                   if v.get('start') and (identities is None or v.get('occurrenceId') in identities) and v.get('status') not in ('superseded','cancelled','contingent')})


class UnresolvedResources:
    """Ownership adapter: stable resource keys and bounded confirmed intervals.

    Intervals are (set_of_keys, aware_start, aware_end). Production ownership is
    deliberately undefined here; no staff or external calendar is selected.
    """
    def resources(self, occurrence): return ()
    def confirmed_intervals(self, keys, window_start, window_end): return ()


def lock_resources(alias,keys):
    if not keys:return
    if not connections[alias].in_atomic_block or connections[alias].vendor!='postgresql':
        raise ReservationError('Resource protection requires a PostgreSQL transaction.')
    with connections[alias].cursor() as cursor:
        for key in sorted(set(keys)):
            lock=int.from_bytes(sha256(('meeting-resource:'+key).encode()).digest()[:8],'big',signed=True)
            cursor.execute('SELECT pg_advisory_xact_lock(%s)',[lock])


def resource_predicate(keys):
    """One indexed membership expression for both observation and locked writes."""
    return (' OR '.join(["jsonb_path_query_array(r.resource_bindings, '$.*[*]') @> %s::jsonb"]*len(keys)),
            [json.dumps([key]) for key in keys])


def lock_ownership(prepared):
    """Freeze only the selected assignment rows and responsible staff accounts."""
    require_same_database('enrolment')
    from programme_suitability.catalog_models import CatalogGroup, CatalogDelivery
    from learner_api.models import StaffUser
    from login.models import LoginAccount
    owners=[owner for requirement in prepared.get('requirements',[]) for owner in requirement.get('ownershipByDate',{}).values()]
    group_ids={o['groupId'] for o in owners if o.get('groupId')}
    delivery_ids={o['deliveryId'] for o in owners if o.get('deliveryId')}
    for model,ids in ((CatalogGroup,group_ids),(CatalogDelivery,delivery_ids)):
        list(model.objects.using('default').filter(pk__in=ids).order_by('pk').select_for_update(no_key=True).values_list('pk',flat=True))
    staff=list(StaffUser.objects.using('default').filter(uuid__in={o['staffUuid'] for o in owners if o.get('staffUuid')}).order_by('pk').select_for_update(no_key=True).values_list('pk',flat=True))
    list(LoginAccount.objects.using('default').filter(subject_type='staff',subject_id__in=staff).order_by('pk').select_for_update(no_key=True).values_list('pk',flat=True))


def protect_slots(calendar, bindings, preferences, resolver, now):
    """Sorted transaction locks serialize overlaps for a resource across learners/types."""
    alias=calendar._state.db or 'default'
    if not connections[alias].in_atomic_block: raise RuntimeError('Slot validation requires a transaction.')
    keys=sorted({key for values in bindings.values() for key in values})
    if not keys: return
    if connections[alias].vendor != 'postgresql': raise ReservationError('Resource protection requires PostgreSQL.')
    lock_resources(alias,keys)
    now=timezone.now()  # Lock waits must not keep an elapsed lease blocking slots.
    proposed=[(set(bindings.get(value.get('occurrenceId'),[])),datetime.fromisoformat(value['start']),datetime.fromisoformat(value['end']))
              for value in preferences.values() if value.get('start') and datetime.fromisoformat(value['end'])>now and bindings.get(value.get('occurrenceId'))]
    if not proposed:return
    # The expression index projects the existing binding arrays inside Postgres.
    # Exact resource/occurrence membership and interval overlap are checked in
    # SQL against each authoritative occurrence table, without loading snapshots.
    candidates=[(key,start,end) for resources,start,end in proposed for key in sorted(resources)]
    values=','.join(['(%s::text,%s::timestamptz,%s::timestamptz)']*len(candidates))
    resources_sql,resource_params=resource_predicate(keys)
    for model in occurrences.MODELS:
        table=connections[alias].ops.quote_name(model._meta.db_table)
        sql=f'''SELECT 1 FROM "curriculum"."personal_calendar_meeting_reservations" r
            JOIN {table} m ON m.calendar_id=r.calendar_id AND m.learner_id=r.learner_id
            JOIN (VALUES {values}) AS candidate(resource,start_at,end_at)
              ON m.start_at<candidate.end_at AND m.end_at>candidate.start_at
            WHERE r.calendar_id<>%s AND r.status IN ('temporarily_reserved','confirmed_internally')
              AND (r.status='confirmed_internally' OR r.expires_at>%s)
              AND ({resources_sql})
              AND (r.resource_bindings -> m.id::text) ? candidate.resource
              AND r.occurrence_ids ? m.id::text AND m.required
              AND m.status IN ('unverified_preference','availability_verified','confirmed','historical')
            LIMIT 1'''
        params=[value for candidate in candidates for value in candidate]+[calendar.pk,now]+resource_params
        with connections[alias].cursor() as cursor:
            cursor.execute(sql,params)
            if cursor.fetchone():
                raise ReservationError('A responsible resource has an overlapping reserved or confirmed meeting.')
    # An eventual adapter supplies existing confirmed appointments for the same
    # resolved resource. This phase makes no staff or Graph calls.
    occupied=resolver.confirmed_intervals(keys,min(start for _,start,_ in proposed),max(end for _,_,end in proposed))
    from .manager_review import staged_intervals
    pending=staged_intervals(keys,min(start for _,start,_ in proposed),max(end for _,_,end in proposed),calendar_id=calendar.pk,using=alias,now=now)
    occupied=list(occupied)+[(set([key]),a,b) for key,values in pending.items() for a,b in values]
    for resources,start,end in proposed:
        if any(resources & other and start < finish and end > begin for other,begin,finish in occupied):
            raise ReservationError('A responsible resource has an overlapping reserved or confirmed meeting.')


class ScheduleNeedsChanges(ValueError):
    """A fresh, read-only calculation; no partial reservation was created."""
    def __init__(self, preview, availability):
        super().__init__('Review the highlighted appointments and choose another date or time.')
        self.preview, self.availability = preview, availability


def reserve(kind, learner_id, body, actor, *, resolver=None, provider=None, response_context=None):
    if not enabled(): raise ReservationError('Temporary meeting reservations are not enabled.')
    require_same_database()
    if not occurrences.enabled(): raise ReservationError('Persisted occurrence storage is required.')
    if not isinstance(body,dict) or set(body)-{'requestId','reservationId','recurring','revision','contextKey','preferences'}:
        raise ReservationError('Provide only reservation fields.')
    try: request_id=UUID(str(body.get('requestId')))
    except (ValueError,TypeError): raise ReservationError('A stable reservation request ID is required.')
    from learner_api.models import EnrolmentUser
    from . import service
    from .ownership import LocalStaffResources
    resolver=resolver or LocalStaffResources()
    availability_token=None
    if isinstance(resolver,LocalStaffResources):
        # Idempotent retries do not need another external calendar observation.
        with transaction.atomic():
            calendars=LearningCalendar.objects.filter(learner_kind=kind,learner_id=learner_id).values('pk')
            retry=MeetingReservation.objects.select_for_update(no_key=True).filter(
                calendar_id__in=calendars,learner_id=learner_id,request_id=request_id).first()
            if retry:
                if not same_recurrence(retry,body.get('recurring'),body.get('preferences')):
                    raise ReservationError('This request ID was already used for a different schedule.')
                return summary(expire_locked(retry,timezone.now()))
            active=MeetingReservation.objects.select_for_update(no_key=True).filter(
                calendar_id__in=calendars,learner_id=learner_id,status__in=ACTIVE).order_by('-version').first()
            if active and effective(active) in ACTIVE:
                if same_recurrence(active,body.get('recurring'),body.get('preferences')):return summary(active)
                raise ReservationError('The current reservation is already active. Its expiry cannot be extended by saving again.')
        from .on_demand import fetch
        prepared=service.build(kind,learner_id)
        specs=body.get('recurring')
        if not isinstance(specs,dict) or not all(isinstance(specs.get(k),dict) and specs[k].get('key') and specs[k].get('time') for k in ('coaching','progress')):
            raise ReservationError('Both recurring MCM and Progress Review preferences are required. Incomplete choices remain drafts.')
        if body.get('contextKey') != prepared.get('contextKey') or body.get('revision') != prepared.get('revision'):
            raise service.CalendarConflict('The meeting schedule changed. Reload before reserving.')
        available=fetch(prepared,kind,learner_id,actor,provider=provider)
        from .on_demand import restore
        plan=service.preview(prepared,body.get('recurring'),available=restore(available['token'],prepared,kind,learner_id,actor),
                             selections=body.get('preferences'))
        if not plan['complete'] or available['status']!='ready':
            plan['complete']=False
            raise ScheduleNeedsChanges(plan,available)
        availability_token=available['token']
    with transaction.atomic():
        # This existing learner row also serializes the first calendar creation.
        learner=EnrolmentUser.all_learners.using('default').select_for_update(no_key=True).only('id','learner_type').get(pk=learner_id)
        if (learner.learner_type or 'apprenticeship') != kind: raise ReservationError('Learner type mismatch.')
        calendar=LearningCalendar.objects.select_for_update(no_key=True).filter(learner_kind=kind,learner_id=learner_id).first()
        previous=current(kind,learner_id)
        if calendar:
            retry=MeetingReservation.objects.filter(calendar=calendar,learner_id=learner_id,request_id=request_id).first()
            if retry:
                if not same_recurrence(retry,body.get('recurring'),body.get('preferences')):raise ReservationError('This request ID was already used for a different schedule.')
                return summary(retry)
        if previous and effective(previous) in ACTIVE:
            if same_recurrence(previous,body.get('recurring'),body.get('preferences')):
                return summary(previous)
            raise ReservationError('The current reservation is already active. Its expiry cannot be extended by saving again.')
        if previous and str(previous.pk) != body.get('reservationId'):
            raise ReservationError('The reservation changed. Reload before rebooking.')
        if isinstance(resolver,LocalStaffResources):lock_ownership(prepared)
        current_data=service.build(kind,learner_id)
        if isinstance(resolver, LocalStaffResources) and any(i.get('protected') for i in current_data.get('ownershipIssues', [])):
            raise ReservationError('Existing staff ownership commitments require review before reserving a new schedule.')
        if not current_data.get('requirements'):
            raise ReservationError('There are no applicable future meeting requirements to reserve.')
        if not current_data.get('sessionCoverageComplete'):
            raise ReservationError('Actual teaching sessions must be verified before reserving the complete schedule.')
        specs=body.get('recurring')
        if not isinstance(specs,dict) or not all(specs.get(k,{}).get('key') and specs.get(k,{}).get('time') for k in ('coaching','progress')):
            raise ReservationError('Both recurring MCM and Progress Review preferences are required. Incomplete choices remain drafts.')
        token=_reserving.set(True)
        try:
            result=service.save(kind,learner_id,{'action':'save_recurring','recurring':specs,'revision':body.get('revision'),'contextKey':body.get('contextKey'),
                **({'preferences':body['preferences']} if 'preferences' in body else {})},actor,prepared=current_data,build_response=False,
                availability_token=availability_token,availability_actor=actor,response_context=response_context)
        finally: _reserving.reset(token)
        if response_context is not None:
            response_context['academic']=result['academic']
        # The public payload still describes the previous expired lease until
        # replacement commits. Validate the persisted rows below, not that UI flag.
        calendar=LearningCalendar.objects.select_for_update(no_key=True).get(learner_kind=kind,learner_id=learner_id)
        revision=LearningCalendarRevision.objects.get(calendar=calendar,calendar__learner_id=learner_id,number=calendar.revision)
        if previous and revision.pk == previous.schedule_revision_id:
            calendar.revision+=1;calendar.save(update_fields=['revision'])
            revision=LearningCalendarRevision.objects.create(calendar=calendar,number=calendar.revision,
                academic_snapshot=deepcopy(calendar.academic_snapshot),preferences=occurrences.read(calendar),
                summary={'event':'REBOOKING_VERSION'},actor=actor)
        rows=[r for r in occurrences.rows(calendar) if r.required and str(r.programme_id)==result['academic']['programmeId'] and r.status not in ('superseded','cancelled','contingent')]
        if not any(item.start_at and item.status not in occurrences.PROTECTED for item in rows):
            raise ReservationError('There are no unreserved future occurrences. Existing confirmed meetings remain unchanged.')
        ids={r.requirement_id for r in rows if r.start_at and r.status != 'needs_rescheduling'}
        if {r['id'] for r in result['requirements']} - ids: raise ReservationError('Required occurrences are incomplete.')
        preferences=occurrences.read(calendar)
        bindings={str(row.pk):list(resolver.resources(row)) for row in rows}
        now=timezone.now().astimezone(utc.utc)
        protect_slots(calendar,bindings,preferences,resolver,now)
        now=timezone.now().astimezone(utc.utc)
        if any(item.start_at and item.start_at<=now and item.status not in occurrences.PROTECTED for item in rows):
            raise ReservationError('A selected occurrence elapsed during validation. Recalculate the schedule.')
        if previous:
            previous=MeetingReservation.objects.select_for_update(no_key=True).get(pk=previous.pk,learner_id=learner_id,calendar=calendar)
            expire_locked(previous,now)
            if previous.status in ACTIVE:raise ReservationError('The previous reservation is still active.')
        row=MeetingReservation.objects.create(calendar=calendar,learner_id=learner_id,schedule_revision=revision,
            version=(previous.version+1 if previous else 1),request_id=request_id,created_at=now,expires_at=now+RESERVATION_DURATION,
            supersedes=previous,occurrence_ids=[str(r.pk) for r in rows],schedule_hash=fingerprint(preferences,[str(r.pk) for r in rows]),resource_bindings=bindings)
        from .holds import prepare
        prepare(row,rows)
        from . import manager_review
        if manager_review.enabled():
            row.manager_review={'required':True}
            row.save(update_fields=['manager_review'])
        return summary(row)


def guard_write(kind,learner_id):
    if enabled() and not _reserving.get() and current(kind,learner_id):
        raise ReservationError('Use the complete meeting reservation workflow to change this schedule.')


def same_recurrence(row,raw,preferences=None):
    from .recurring import normalize
    snapshot=revision_data(row,'academic_snapshot')
    if normalize(raw,snapshot['schedulingRules']['category'])!=snapshot.get('_recurringPreferences'):
        return False
    if preferences is not None:
        saved=revision_data(row,'preferences')
        if not isinstance(preferences,dict) or any(not isinstance(value,dict) or set(value)!={'date','time'}
            or value!={field:saved.get(key,{}).get(field) for field in ('date','time')} for key,value in preferences.items()):
            return False
    return True


def decorate(data,kind,learner_id,*,reservation=_UNSET):
    if not enabled(): return data
    row=current(kind,learner_id) if reservation is _UNSET else reservation
    data['reservation']=summary(row)
    from . import manager_review
    if row and manager_review.enabled() and row.manager_review.get('notification'):
        data['managerScheduleNotification']=row.manager_review['notification']
    if row and effective(row) in ('expired','requires_rescheduling'):
        keys={key for key,value in frozen_preferences(row).items() if value.get('status') not in occurrences.PROTECTED and not value.get('externalEventId')}
        data['events']=[e for e in data['events'] if e['id'] not in keys]
        data['preferences']={k:v for k,v in data['preferences'].items() if k not in keys}
        data['_projectedPreferences']={k:v for k,v in data['_projectedPreferences'].items() if k not in keys}
        data['pendingRequirementIds']=[r['id'] for r in data['requirements']]
        data['preferencesComplete']=False
    return data


def scheduling_preferences(kind,learner_id,preferences,*,reservation=_UNSET):
    row=current(kind,learner_id) if reservation is _UNSET else reservation
    if not row or effective(row) not in ('expired','requires_rescheduling'):return preferences
    keys=set(frozen_preferences(row))
    return {key:value for key,value in preferences.items() if key not in keys or value.get('status') in occurrences.PROTECTED or value.get('externalEventId')}


def document_schedule(kind,learner_id,using='default',*,reservation=_UNSET):
    row=current(kind,learner_id,using) if reservation is _UNSET else reservation
    if not row: return None  # Existing learners are never adopted by a read.
    if effective(row) not in ACTIVE: raise ReservationError('Rebook your expired meeting schedule before issuing or signing a Training Plan.')
    from .manager_review import require_confirmation
    require_confirmation(row,using)
    calendar=LearningCalendar.objects.using(using).get(pk=row.calendar_id,learner_id=learner_id,learner_kind=kind)
    loaded=[item for model in occurrences.MODELS for item in model.objects.using(using).filter(
        calendar=calendar,learner_id=learner_id,id__in=row.occurrence_ids)]
    if fingerprint(occurrences.read(calendar,loaded=loaded),row.occurrence_ids) != row.schedule_hash:
        raise ReservationError('The reserved schedule changed. A reviewed replacement is required.')
    entries=[]
    for item in loaded:
        value=occurrences.payload(item);req=item.requirement_snapshot
        entries.append({'id':str(item.pk),'requirementId':item.requirement_id,'type':item.preference_key,
            'date':value['date'],'start':value['start'],'end':value['end'],'durationMinutes':item.duration_minutes,
            'title':req.get('title',item.requirement_id),'coachingMonth':item.coaching_month.strftime('%Y-%m') if hasattr(item,'coaching_month') else None,
            'moduleName':req.get('moduleName'),'deliveryId':str(item.module_delivery_id) if hasattr(item,'module_delivery_id') and item.module_delivery_id else None,
            'reviewNumber':getattr(item,'review_number',None),'participants':deepcopy(req.get('participants',[]))})
    return {'reservationId':str(row.pk),'scheduleVersion':row.version,'scheduleHash':row.schedule_hash,'entries':sorted(entries,key=lambda e:(e['type'],e['requirementId']))}


def bind_document(document, *, revision_id=None):
    """Bind only an existing trusted issuance snapshot; never mutate its signatures."""
    if not enabled(): return
    alias=document._state.db or 'default'
    require_same_database(alias)
    if not connections[alias].in_atomic_block: raise RuntimeError('Document binding requires the existing issuance transaction.')
    row=current(document.learner_kind,document.learner_id,alias)
    if not row: return
    if row.status=='confirmed_internally' and row.training_plan_id!=document.pk:
        raise ReservationError('This confirmed schedule remains bound to its signed Training Plan; use an authorised schedule-change workflow.')
    schedule=(document.otjh or {}).get('meetingReservation')
    expected=document_schedule(document.learner_kind,document.learner_id,alias,reservation=row)
    if schedule != expected: raise ReservationError('This Training Plan does not contain the current reserved meeting schedule.')
    if document.apprentice_signature or document.employer_signature or document.provider_signature:
        raise ReservationError('An existing signed document cannot be rebound. Use the authorised sign-again revision workflow.')
    row.training_plan_id=document.pk;row.document_revision_id=revision_id;row.document_hash=digest(schedule)
    row.signature_evidence={};row.save(update_fields=['training_plan_id','document_revision_id','document_hash','signature_evidence'])


def apply_document_schedule(otjh,kind,learner_id):
    if not enabled(): return
    schedule=document_schedule(kind,learner_id)
    if not schedule: return
    otjh['meetingReservation']=schedule
    overview=otjh.get('activitiesOverview')
    if not overview: raise ReservationError('The existing Training Plan activities layout is required for the reserved schedule.')
    # Preserve academic content and its authoritative OTJ calculations. The
    # existing pending-coaching and Progress Review tables render these rows.
    for module in overview.get('modules',[]):
        module['activities']=[r for r in module.get('activities',[]) if r.get('reviewTypeCode')!='mcm']
    coaching=[];reviews=[]
    for entry in schedule['entries']:
        row={**entry,'hours':entry['durationMinutes']/60,'kind':'meeting','scheduleKind':'reserved internally',
             'participants':', '.join(entry.get('participants') or (['Learner','Manager'] if entry['type']=='progress' else ['Learner'])),
             'reviewTypeCode':'progress_review' if entry['type']=='progress' else 'mcm',
             'templateId':'','requiredRoles':['learner','employer'] if entry['type']=='progress' else ['learner']}
        if entry['type']=='progress' and entry.get('deliveryId'):
            row['title']+=f" Â· Delivery {entry['deliveryId']}"
        (reviews if entry['type']=='progress' else coaching).append(row)
    overview['reviews']=sorted(reviews,key=lambda r:r['start'])
    overview['unassignedMeetings']=sorted(coaching,key=lambda r:r['start'])


def validate_revision(revision):
    if not enabled(): return
    schedule=document_schedule(revision.issue.learner_kind,revision.issue.learner_id,revision._state.db or 'default')
    if not schedule: return
    if revision.signature_method != 'sign-again': raise ReservationError('Changed meeting schedules require fresh signatures; keep-signatures is not allowed.')
    if revision.data.get('otjh',{}).get('meetingReservation') != schedule:
        raise ReservationError('Create a current Training Plan revision containing the new reserved schedule.')


def progression_error(request,view_name):
    if not enabled(): return None
    account=getattr(request,'login_account',None)
    if not account or account.role!='learner' or request.method in ('GET','HEAD','OPTIONS'): return None
    # Authentication/logout, support, draft evidence and recovery remain usable.
    protected={'complete_wizard_step','enrolment_user_finish','issue_training_plan','sign_training_plan','sign_revision','finalize_revision'}
    if view_name not in protected: return None
    row=current('apprenticeship',account.subject_id)
    if row and effective(row) in ('expired','requires_rescheduling'):
        from django.http import JsonResponse
        return JsonResponse({'error':'Rebook your meeting schedule to continue.','code':'meeting_rebooking_required'},status=409)
    return None


def record_signature(request,document,party):
    """Called by the existing authorised signature writer in its own transaction."""
    if not enabled(): return
    alias=document._state.db or 'default'
    require_same_database(alias)
    if not connections[alias].in_atomic_block: raise RuntimeError('Signature verification requires the existing signature transaction.')
    row=current(document.learner_kind,document.learner_id,alias)
    if not row: return
    if effective(row) not in ACTIVE or row.training_plan_id != document.pk:
        raise ReservationError('This Training Plan is expired or belongs to a different reservation version.')
    schedule=(document.otjh or {}).get('meetingReservation')
    if digest(schedule) != row.document_hash or schedule != document_schedule(document.learner_kind,document.learner_id,alias,reservation=row):
        raise ReservationError('The signed schedule does not match the reserved Training Plan version.')
    account=getattr(request,'login_account',None)
    trusted=bool(account and account.is_active and (
        party=='apprentice' and account.role=='learner' and account.subject_type=='learner' and account.subject_id==row.learner_id))
    if account and account.is_active and party=='employer' and account.role=='employer':
        from enrolment_api.auth import _employs
        trusted=_employs(account,row.learner_id)
    evidence=deepcopy(row.signature_evidence)
    signature=getattr(document,party+'_signature');at=getattr(document,party+'_signed_at')
    if party in ('apprentice','employer'):
        if signature and not trusted: raise ReservationError('This reservation requires the authenticated learner and linked Manager to sign for themselves.')
        if row.status=='confirmed_internally': return  # Preserve the original verified evidence on duplicate callbacks.
        evidence.pop(party,None)
        if signature and at and row.created_at <= at < row.expires_at:
            evidence[party]={'accountId':str(account.pk),'signedAt':at.isoformat(),'signatureHash':sha256(signature.encode()).hexdigest()}
    valid=all(p in evidence and getattr(document,p+'_signed_at') and evidence[p]['signedAt']==getattr(document,p+'_signed_at').isoformat()
        and evidence[p]['signatureHash']==sha256(getattr(document,p+'_signature').encode()).hexdigest() for p in ('apprentice','employer'))
    row.signature_evidence=evidence
    if row.status=='temporarily_reserved' and valid:
        # Serialize confirmation with competing reservations as expiry nears.
        lock_resources(alias,{key for values in row.resource_bindings.values() for key in values})
        if timezone.now()>=row.expires_at:
            raise ReservationError('The reservation expired before signature confirmation completed. Rebook before signing.')
        row.status='confirmed_internally';row.confirmed_at=timezone.now()
        from .finalisation import prepare
        prepare(row,schedule,row.confirmed_at)
    row.save(update_fields=['signature_evidence','status','confirmed_at'])
