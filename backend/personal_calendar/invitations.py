"""Teams and native Outlook attendee synchronisation in the existing saga.

No sendMail, separate onlineMeeting resource, delivery claim or public endpoint.
Intent is registered only by Step 17's trusted two-signature transition.
"""
from datetime import datetime, timedelta
from hashlib import sha256
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email, URLValidator

from . import finalisation
from .graph_holds import valid_event, retry_seconds

TERMINAL = 'attendees_synced'


def enabled():
    return finalisation.enabled() and bool(getattr(settings,'PERSONAL_CALENDAR_OUTLOOK_INVITATIONS_ENABLED',False))


def recipients(row, using):
    """Three targeted identity reads, once per complete signature transition."""
    from learner_api.models import EnrolmentUser,OrganisationContact
    from login.models import LoginAccount
    source=EnrolmentUser.all_learners.using(using).only('id','email','line_manager_contact_id').get(pk=row.learner_id)
    contact=OrganisationContact.objects.using(using).filter(pk=source.line_manager_contact_id).values_list('contact_email',flat=True).first()
    evidence=row.signature_evidence.get('employer') or {}
    try:account_id=int(evidence.get('accountId'))
    except (ValueError,TypeError):account_id=None
    manager_valid=bool(account_id and LoginAccount.objects.using(using).filter(pk=account_id,
        subject_id=source.line_manager_contact_id,subject_type='employer',role='employer',is_active=True).exists())
    def address(value):
        value=str(value or '').strip().casefold()
        try:validate_email(value)
        except ValidationError:return ''
        return value
    return address(source.email),address(contact) if manager_valid else ''


def prepare(op, entry, people):
    if not enabled():return
    learner,manager=people
    op['teamsRequested']=True
    op['meetingType']=entry['type']
    op['attendeeIssue']='' if learner and (entry['type']!='progress' or manager) else 'attendee_identity_review'
    addresses=[learner]+([manager] if entry['type']=='progress' else [])
    # The responsible mailbox remains the organiser, never its own attendee.
    op['attendees']=sorted({v for v in addresses if v and v!=op['mailbox'].casefold()})


def after_final(op, now):
    if not op.get('teamsRequested') or op['stage']!='finalised':return
    op['stage']='failed' if op.get('attendeeIssue') else 'teams_calendar'
    op['error']=op.get('attendeeIssue','')
    op['nextAttemptAt']=now.isoformat()


def attendees(event):
    values=event.get('attendees')
    if not isinstance(values,list):raise ValueError()
    result=[]
    for value in values:
        address=value['emailAddress']['address'].strip().casefold()
        validate_email(address)
        if value.get('type')!='required':raise ValueError()
        result.append(address)
    if len(result)!=len(set(result)):raise ValueError()
    return set(result)


def safe_event(event, op):
    """Retain Step 17 identity checks while admitting our own Teams/attendees."""
    try:
        if not attendees(event).issubset(set(op['attendees'])):return False
        if event.get('organizer',{}).get('emailAddress',{}).get('address','').casefold()!=op['mailbox'].casefold():return False
        if type(event.get('isOnlineMeeting')) is not bool:return False
        if event.get('isOnlineMeeting') and event.get('onlineMeetingProvider')!='teamsForBusiness':return False
        if not event['isOnlineMeeting'] and event.get('onlineMeeting'):return False
        scrubbed={**event,'attendees':[],'isOnlineMeeting':False,'onlineMeeting':None}
        return finalisation.safe_event(scrubbed,op) and finalisation.final_event(scrubbed,op)
    except (ValueError,TypeError,KeyError,AttributeError,ValidationError):return False


def join_url(event):
    try:
        value=(event.get('onlineMeeting') or {}).get('joinUrl')
        if not isinstance(value,str) or len(value)>2048:raise ValueError()
        URLValidator(schemes=['https'])(value)
        parsed=urlsplit(value)
        if parsed.username or parsed.password:raise ValueError()
        return value
    except (ValueError,TypeError,AttributeError,ValidationError):return ''


def invitation_interval(body, op):
    """Revalidate a newer owned Teams version, never waive If-Match.

    Only the signed, busy, single-instance event with the SAME verified Teams
    URL and either no recipients or the complete approved recipient set can
    supply a newer version. Partial/unexpected recipients require review.
    All interval coverage and external conflicts still use the common check.
    """
    values=body.get('value')
    own=[v for v in values if isinstance(v,dict) and v.get('id')==op.get('eventId')] if isinstance(values,list) else []
    candidate=op
    event=own[0] if len(own)==1 else None
    if event and event.get('@odata.etag')!=op.get('etag'):
        if not (isinstance(op.get('etag'),str) and 0<len(op['etag'])<=512
                and safe_event(event,op) and event['isOnlineMeeting'] and op.get('teamsUrl')
                and join_url(event)==op['teamsUrl'] and attendees(event) in (set(),set(op['attendees']))):
            return False,'event_identity_review',None
        candidate={**op,'etag':event['@odata.etag']}
    clear,reason=finalisation.interval_clear(body,candidate,verify=safe_event)
    # Even an unchanged version must still have the already verified Teams URL
    # and the exact pre-invitation recipient state before an attendee PATCH.
    if clear and not (event and event['isOnlineMeeting'] and op.get('teamsUrl')
            and join_url(event)==op['teamsUrl'] and attendees(event) in (set(),set(op['attendees']))):
        return False,'event_identity_review',None
    return clear,reason,event if clear else None


def apply(op, response, now):
    stage=op['stage'];status=response.get('status');body=response.get('body') or {}
    if not isinstance(body,dict):body={};status=503
    success=False;reason='event_identity_review'
    if stage=='teams_calendar' and status==200:
        allowed=body.get('allowedOnlineMeetingProviders')
        if isinstance(allowed,list) and 'teamsForBusiness' in allowed:
            op['stage']='teams_verify';success=True
        else:reason='teams_unsupported_review'
    elif stage=='teams_verify' and status==200 and safe_event(body,op):
        op['etag']=body['@odata.etag']
        if body['isOnlineMeeting']:
            url=join_url(body)
            if not url:status=503;reason='teams_join_url_pending'
            else:
                op['teamsUrl']=url
                if attendees(body)==set(op['attendees']):
                    op['stage']=TERMINAL;op['attendeesSyncedAt']=now.isoformat();success=True
                    op['invitationUncertain']=False
                else:
                    # A fresh exact event read is the reconciliation boundary.
                    # Recheck conflicts and use this ETag on a retry, so stale
                    # reads cannot blindly resend an already applied update.
                    op['invitationUncertain']=False
                    op['stage']='teams_invite_conflicts';success=True
        else:
            op['teamsEnableUncertain']=False
            op['stage']='teams_conflicts';success=True
    elif stage in ('teams_conflicts','teams_invite_conflicts') and status==200:
        if stage=='teams_invite_conflicts':
            clear,reason,event=invitation_interval(body,op)
            if clear:
                if event['@odata.etag']!=op.get('etag'):
                    from .integration_diagnostics import metadata
                    op['lastVersionRevalidation']={'at':now.isoformat(),'stage':stage,**metadata(response),
                        'expectedEtagHash':sha256(op['etag'].encode()).hexdigest(),
                        'observedEtagHash':sha256(event['@odata.etag'].encode()).hexdigest(),
                        'signedPropertiesVerified':True,'sameTeamsUrl':True,'externalConflictsClear':True}
                op['etag']=event['@odata.etag']
                # An already applied invite is reconciled with an exact GET,
                # never submitted again, even after an uncertain response.
                op['stage']='teams_verify' if attendees(event)==set(op['attendees']) else 'teams_invite'
                success=True
        else:
            clear,reason=finalisation.interval_clear(body,op,verify=safe_event)
            if clear:op['stage']='teams_enable';success=True
    elif stage in ('teams_enable','teams_invite') and status==200:
        op['stage']='teams_verify';success=True
    if success:
        op['error']='';op['nextAttemptAt']=now.isoformat();return
    op['attempts']+=1
    retryable=status in (401,408,409,412,429,500,502,503,504)
    if stage in ('teams_enable','teams_invite'):
        if status in (400,401,403,404,412,422,429):
            op['teamsEnableUncertain' if stage=='teams_enable' else 'invitationUncertain']=False
        op['stage']='teams_verify'
    elif stage in ('teams_conflicts','teams_invite_conflicts') and retryable:op['stage']='teams_verify'
    op['error']=reason if reason!='event_identity_review' else 'graph_retry' if retryable else 'identity_or_permission_review'
    from .holds import MAX_ATTEMPTS
    if not retryable or op['attempts']>=MAX_ATTEMPTS:op['stage']='failed'
    else:
        headers=response.get('headers') or {}
        op['nextAttemptAt']=(now+timedelta(seconds=retry_seconds(headers if isinstance(headers,dict) else {},op['attempts'],now))).isoformat()
    from .integration_diagnostics import record_failure
    record_failure(op,stage,response,now,reason,retryable,effective_status=status)


def persist(row, identities=None):
    """Bounded bulk writes, same reservation lock/transaction as ledger results."""
    from . import occurrences
    operations={o['occurrenceId']:o for o in row.hold_operations if o.get('teamsRequested') and not o.get('retired')
        and (identities is None or o['identity'] in identities)}
    if not operations:return
    using=row._state.db or 'default'
    fields=['id','metadata','outlook_event_id','calendar_owner','teams_url','booking_status','sync_status']
    for model in occurrences.MODELS:
        changed=[]
        for item in model.objects.using(using).filter(calendar_id=row.calendar_id,learner_id=row.learner_id,
                pk__in=operations).select_for_update(no_key=True).only(*fields):
            op=operations[str(item.pk)]
            before=tuple(getattr(item,name) for name in fields[1:])
            if op.get('finalisedAt'):
                item.outlook_event_id=op['eventId'];item.calendar_owner=op['mailbox']
                item.teams_url=op.get('teamsUrl','')
            item.booking_status='confirmed_internally'
            item.sync_status='attendees_synced' if op['stage']==TERMINAL else 'attention_required' if op['stage']=='failed' else 'teams_ready' if item.teams_url else 'pending'
            item.metadata={**item.metadata,'outlookIntegration':{'invitationStatus':item.sync_status,
                'emailDelivery':'unverified','staffUuid':op['staffUuid']}}
            if before!=tuple(getattr(item,name) for name in fields[1:]):
                from django.utils import timezone
                item.updated_at=timezone.now();changed.append(item)
        if changed:model.objects.using(using).bulk_update(changed,[*fields[1:],'updated_at'])


def diagnostic(row):
    ops=[o for o in row.hold_operations if o.get('teamsRequested') and not o.get('retired')]
    done=sum(o['stage']==TERMINAL for o in ops);failed=sum(o['stage']=='failed' for o in ops)
    return {'state':'not_requested' if not ops else 'attention_required' if failed else 'attendees_synced' if done==len(ops) else 'pending',
        'operations':len(ops),'attendeesSynced':done,'failed':failed,'emailDelivery':'unverified'}


def confirmed_meetings(learner_id):
    """Internal read contract. Caller must authorise this exact learner first.

    No HTTP endpoint or Graph request. Never returns reservation operation JSON,
    attendee addresses, private event content or unrelated learner records.
    """
    from . import occurrences
    if not isinstance(learner_id,int) or isinstance(learner_id,bool) or learner_id<=0:raise ValueError('One learner ID is required.')
    fields=('id','learner_id','preference_key','start_at','end_at','outlook_event_id','calendar_owner',
        'teams_url','booking_status','sync_status','updated_at','metadata__ownership__staffUuid')
    result=[]
    for model in occurrences.MODELS:
        for value in model.objects.filter(learner_id=learner_id,booking_status='confirmed_internally').exclude(
                status__in=('cancelled','superseded','historical')).values(*fields):
            value['staffUuid']=value.pop('metadata__ownership__staffUuid');result.append(value)
    return sorted(result,key=lambda item:(item['start_at'],str(item['id'])))
