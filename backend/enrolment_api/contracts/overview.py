"""Fresh, learner-scoped status projection. Academic/PDF preparation is an action, not a card read."""
import json
from types import SimpleNamespace

from django.db import connections
from django.utils.dateparse import parse_datetime

from enrolment_api.document_templates.registry import PROGRAMMES
from learner_api.models import EnrolmentUser, OrganisationContact
from . import invitation_workflow

DB = 'enrolment'
STATUSES = ('draft', 'invited', 'correction_pending', 'ready_to_issue',
            'awaiting_employer_signature', 'awaiting_provider_signature', 'completed')

# All data is restricted by the authenticated learner. Only scalar programme
# metadata and a module-presence predicate cross the wire; no curriculum, legal
# clauses, PDF bytes, token hashes, OTPs or historical audit payloads are selected.
SQL = '''
SELECT u.id AS learner_id, u."Organisation_id" AS organisation_id,
       u."Learner_type" AS learner_type, u."Username" AS learner_name,
       u."Email" AS learner_email, u."Phone_number" AS learner_phone,
       pr.code AS programme_ref, u."Cohort" AS cohort,
       o."Name" AS organisation_name, o."Address_1" AS address_1,
       o."Address_2" AS address_2, o."City_Town" AS city, o."County" AS county,
       o."Post_code" AS postcode, o."Approx_no_of_employees" AS size, o."Levy_status" AS levy_status,
       rep.contact_name AS representative_name, rep.contact_email AS representative_email,
       rep.contact_phone AS representative_phone, rep.contact_role AS representative_position,
       req.required, req.satisfied_by_scope_id,
       COALESCE(ov.new_state, false) AS assessment_override,
       EXISTS(SELECT 1 FROM enrolment."Contract_scopes" prior
              JOIN enrolment."Contract_of_services" signed ON signed.id=prior.contract_id
              WHERE prior.learner_id=u.id AND prior.status='active' AND prior.programme_ref=pr.code
                AND signed.organisation_id=o.id AND signed.status IN ('awaiting_provider_signature','completed'))
         AS onboarding_candidate,
       COALESCE(bksb.started, false) OR
         (COALESCE(to_jsonb(u."English_assessments"), 'null'::jsonb) NOT IN ('null','""','{}','[]','false','0') OR
          COALESCE(to_jsonb(u."Maths_assessments"), 'null'::jsonb) NOT IN ('null','""','{}','[]','false','0') OR
          COALESCE(to_jsonb(u."ICT_assessments"), 'null'::jsonb) NOT IN ('null','""','{}','[]','false','0')) AS assessment_started,
       COALESCE(bksb.completed, false) AS assessment_completed,
       sc.id AS scope_id, c.id AS contract_id, c.status, c.revision, c.current_issue_id,c.provider_signature_required,
       c.updated_at, c.template_version_id,
       a.updated_at AS academic_updated_at,
       (EXISTS(SELECT 1 FROM public.programme_suitability_catalogprogramme cp
               WHERE cp.id::text=c.draft_source#>>'{fields,programme.total_cost,source_record_id}'
                 AND cp.updated_at>c.updated_at) OR
        EXISTS(SELECT 1 FROM public.programme_suitability_catalogcohort cc
               JOIN jsonb_each(COALESCE(c.draft_source->'fields','{}')) sf
                 ON sf.value->>'source_record_id'=cc.id::text
               WHERE sf.value->>'source_entity'='programme_catalogue'
                 AND sf.value->>'source_field' LIKE 'cohort.%%' AND cc.updated_at>c.updated_at)) AS source_is_newer,
       c.draft_answers#>>'{programme,schedule_version}' AS prepared_layout_version,
       COALESCE(wa."Override_version",wa."Submitted_version",wa."Pinned_version",current_layout.id)
          AS current_layout_version,
       jsonb_build_object('organisation', c.draft_answers->'organisation',
                          'representative', c.draft_answers->'representative',
                          'learner', c.draft_answers->'learner',
                          'programme', (c.draft_answers->'programme') - 'schedule') AS draft,
       CASE WHEN jsonb_typeof(c.draft_answers#>'{programme,schedule,modules}')='array'
            THEN jsonb_array_length(c.draft_answers#>'{programme,schedule,modules}')>0 ELSE false END AS schedule_ready,
       c.draft_answers#>>'{programme,schedule,name}' AS schedule_cohort,
       (SELECT COALESCE(jsonb_object_agg(f.key, jsonb_build_object('source_entity', f.value->>'source_entity')), '{}')
        FROM jsonb_each(COALESCE(c.draft_source->'fields','{}')) f
        WHERE f.key NOT LIKE 'programme.%%' AND f.key NOT LIKE 'line_manager.%%') AS source_fields,
       inv.payload AS invitation, delivery.payload AS delivery, attempted.payload AS attempted,
       EXISTS(SELECT 1 FROM enrolment."Contract_corrections" x WHERE x.contract_id=c.id
              AND x.status IN ('pending','approved','stale')) AS corrections_pending,
       EXISTS(SELECT 1 FROM enrolment."Contract_events" x WHERE x.contract_id=c.id
              AND x.event_type IN ('otp_requested','document_opened')
              AND x.details->>'invitation_id'=inv.id::text) AS opened,
       legal.id IS NOT NULL AS legal_available,
       requested.id AS job_id, requested.occurred_at AS job_requested_at,
       job_started.occurred_at AS job_started_at,job_done.details->>'state' AS job_state,
       job_done.occurred_at AS job_finished_at
FROM enrolment."Created_users" u
LEFT JOIN enrolment."Organisations" o ON o.id=u."Organisation_id"
LEFT JOIN LATERAL (
 SELECT selected_programme,selection_confirmed_at,updated_at FROM public.programme_suitability_assessments
 WHERE learner_kind='apprenticeship' AND learner_id=u.id ORDER BY id LIMIT 1
) a ON true
LEFT JOIN enrolment."Wizard_Layout_Assignments" wa ON wa."Learner_id"=u.id AND wa."Learner_kind"='apprenticeship'
LEFT JOIN LATERAL (
 SELECT id FROM enrolment."Wizard_Form_Layouts"
 WHERE COALESCE("Scope",'default')='default' AND NOT COALESCE("Archived",false)
   AND ("Learner_kind"='apprenticeship' OR "Learner_kind" IS NULL)
 ORDER BY ("Learner_kind"='apprenticeship') DESC NULLS LAST,id DESC LIMIT 1
) current_layout ON true
LEFT JOIN LATERAL (SELECT COALESCE(
 CASE WHEN a.selection_confirmed_at IS NOT NULL THEN (%s::jsonb)->>lower(trim(a.selected_programme)) END,
 (%s::jsonb)->>lower(trim(u."Target_programme")), (%s::jsonb)->>lower(trim(u."Programme"))) AS code) pr ON true
LEFT JOIN LATERAL (
 SELECT r.* FROM enrolment.organisation_contacts r
 WHERE r.organisation_id=o.id AND (r.id=u."Representative_contact_id" OR
    (r.is_primary AND r.contact_type IN (%s,%s) AND NOT EXISTS (
       SELECT 1 FROM enrolment.organisation_contacts assigned
       WHERE assigned.id=u."Representative_contact_id" AND assigned.organisation_id=o.id)))
 ORDER BY (r.id=u."Representative_contact_id") DESC NULLS LAST,r.id DESC LIMIT 1
) rep ON true
LEFT JOIN enrolment."Contract_onboarding_requirements" req ON req.learner_id=u.id
LEFT JOIN LATERAL (
 SELECT new_state FROM enrolment."Contract_assessment_access_overrides"
 WHERE learner_id=u.id ORDER BY revision DESC LIMIT 1
) ov ON true
LEFT JOIN LATERAL (
 SELECT bool_or("Status" NOT IN ('not_started','error') OR "Provider_session_id" IS NOT NULL OR
        COALESCE("Attempts",'null'::jsonb) NOT IN ('null','""','{}','[]','false','0')) AS started,
        count(DISTINCT "Subject") FILTER (WHERE "Subject" IN ('english','maths') AND "Status"='completed')=2 AS completed
 FROM enrolment."Bksb_Initial_Assessments" WHERE "Learner_kind"='apprenticeship' AND "Learner_id"=u.id
) bksb ON true
LEFT JOIN LATERAL (
 SELECT s.id,s.contract_id FROM enrolment."Contract_scopes" s
 JOIN enrolment."Contract_of_services" ct ON ct.id=s.contract_id
 WHERE s.learner_id=u.id AND s.status='active' AND s.programme_ref=pr.code
   AND ct.organisation_id=o.id AND ct.status=ANY(%s)
 ORDER BY s.created_at DESC LIMIT 1
) sc ON true
LEFT JOIN enrolment."Contract_of_services" c ON c.id=sc.contract_id
LEFT JOIN LATERAL (
 SELECT i.id,jsonb_build_object('pk',i.id,'expires_at',i.expires_at,'revoked_at',i.revoked_at,
    'used_at',i.used_at,'email_verified_at',i.email_verified_at) AS payload
 FROM enrolment."Contract_invitations" i WHERE i.contract_id=c.id ORDER BY i.created_at DESC LIMIT 1
) inv ON true
LEFT JOIN LATERAL (
 SELECT jsonb_build_object('occurred_at',e.occurred_at,'details',
     jsonb_build_object('sent',e.details->'sent','reason',e.details->>'reason')) AS payload
 FROM enrolment."Contract_events" e WHERE e.contract_id=c.id AND e.event_type='invitation_delivery'
   AND e.details->>'invitation_id'=inv.id::text ORDER BY e.occurred_at DESC LIMIT 1
) delivery ON true
LEFT JOIN LATERAL (
 SELECT jsonb_build_object('occurred_at',e.occurred_at) AS payload
 FROM enrolment."Contract_events" e WHERE e.contract_id=c.id AND e.event_type='invitation_delivery_attempted'
   AND e.details->>'invitation_id'=inv.id::text ORDER BY e.occurred_at DESC LIMIT 1
) attempted ON true
LEFT JOIN LATERAL (
 SELECT id,occurred_at FROM enrolment."Contract_events" e
 WHERE e.contract_id=c.id AND e.event_type='invitation_delivery_requested'
 ORDER BY e.occurred_at DESC LIMIT 1
) requested ON true
LEFT JOIN LATERAL (
 SELECT occurred_at FROM enrolment."Contract_events" e
 WHERE e.contract_id=c.id AND e.event_type='invitation_job_started'
   AND e.details->>'request_id'=requested.id::text ORDER BY e.occurred_at DESC LIMIT 1
) job_started ON true
LEFT JOIN LATERAL (
 SELECT occurred_at,details FROM enrolment."Contract_events" e
 WHERE e.contract_id=c.id AND e.event_type='invitation_job_completed'
   AND e.details->>'request_id'=requested.id::text ORDER BY e.occurred_at DESC LIMIT 1
) job_done ON true
LEFT JOIN LATERAL (
 SELECT v.id FROM enrolment."Document_Template_Versions" v
 WHERE v.template_id='contract-of-services' AND v.document_key='contract-of-services'
   AND v.content->>'legalStatus'='approved' AND v.content->'completeParts'='[1,2,3,4,5]'::jsonb
   AND COALESCE(v.content->>'legalApprovedBy','')<>'' AND COALESCE(v.content->>'legalApprovedAt','')<>''
   AND trim(v.approval_note)<>'' AND v.source_draft_snapshot_id IS NOT NULL
 ORDER BY v.published_at DESC LIMIT 1
) legal ON true
WHERE u.id=%s
'''


def snapshot(learner_id):
    aliases = {key.casefold(): key for key in PROGRAMMES}
    aliases.update({title.casefold(): key for key, title in PROGRAMMES.items()})
    mapping = json.dumps(aliases)
    query = SQL
    for placeholder, field in (('English_assessments','english_assessments'),
                               ('Maths_assessments','maths_assessments'), ('ICT_assessments','ict_assessments')):
        query = query.replace('u."'+placeholder+'"',
            'u.'+connections[DB].ops.quote_name(EnrolmentUser._meta.get_field(field).column))
    with connections[DB].cursor() as cursor:
        cursor.execute(query, [mapping, mapping, mapping, OrganisationContact.EMPLOYER_REPRESENTATIVE,
                           OrganisationContact.BOTH, list(STATUSES), int(learner_id)])
        row = cursor.fetchone()
        return dict(zip([column[0] for column in cursor.description], row)) if row else None


def _record(value):
    if not value:
        return None
    value = json.loads(value) if isinstance(value, str) else value
    return SimpleNamespace(**{key: parse_datetime(item) if item and key.endswith('_at') else item
                             for key, item in value.items()})


def status(learner_id):
    return render(snapshot(learner_id))


def render(data, *, allow_changed=False):
    from . import phase9_api as api
    if data and data.get('learner_type') in {'commercial','Commercial'}:
        return None
    if data and data['required'] is False:
        return api._present_status({'required': False, 'state': 'not_required', 'complete': True,
                                    'legalAvailable': True, 'assessmentLaunchAllowed': True})
    if not data or data['required'] is None or not data['contract_id'] or data['current_issue_id']:
        return None  # First preparation/issued-document evidence retains its full existing workflow.
    if data.get('onboarding_candidate') and not data['assessment_override']:
        return None  # An earlier signed scope still requires the full evidence check.
    if not allow_changed and (
            str(data.get('prepared_layout_version')) != str(data.get('current_layout_version')) or
            data.get('source_is_newer') or
            data.get('academic_updated_at') and data['academic_updated_at'] > data['updated_at']):
        return None  # Changed answers/allocations or a changed layout use canonical academic preparation.
    if not allow_changed and data['schedule_cohort'] and data['schedule_cohort'] != data['cohort']:
        return None
    draft = data['draft'] if isinstance(data['draft'], dict) else json.loads(data['draft'])
    source_fields = data['source_fields'] if isinstance(data['source_fields'], dict) else json.loads(data['source_fields'])
    answers = {'organisation': {key: data.get(key) for key in ('address_1','address_2','city','county','postcode','size','levy_status')},
               'representative': {key: data.get('representative_'+key) for key in ('name','email','phone','position')},
               'learner': {key: data.get('learner_'+key) for key in ('name','email','phone')},
               'programme': draft.get('programme') or {}}
    answers['organisation']['name'] = data['organisation_name']
    # A source change must use the established correction/refresh path. A read
    # does not silently overwrite employer answers or resurrect revoked links.
    for group in ('organisation','representative','learner'):
        for key, value in answers[group].items():
            value = value if value not in ('', [], {}) else None
            answers[group][key] = value
            previous = source_fields.get(f'{group}.{key}')
            saved = (draft.get(group) or {}).get(key)
            if previous and previous.get('source_entity') == 'approved_correction' or not previous and saved not in (None,''):
                answers[group][key] = saved
            elif saved != value and not allow_changed:
                return None
    missing = api._missing_information(answers, schedule_ready=data['schedule_ready'])
    if not data['legal_available']:
        missing.append('legal_unavailable')
    contract = SimpleNamespace(pk=data['contract_id'], status=data['status'], current_issue_id=None,
                               provider_signature_required=data['provider_signature_required'])
    invitation, delivery, attempted = (_record(data[key]) for key in ('invitation','delivery','attempted'))
    allowed = not data['required'] or data['assessment_override']
    result = {'required': bool(data['required']), 'contractId': str(data['contract_id']),
        'state': next((key for key in ('programme_missing','legal_unavailable','representative_missing',
            'cohort_incomplete','organisation_incomplete','learner_incomplete') if key in missing),
            api._state(contract,invitation,data['corrections_pending'])),
        'canInvite': not missing and not data['corrections_pending'] and data['status'] in {'draft','invited'},
        'missingInformation': missing,'message':' '.join(api._missing_messages(missing,answers)),
        'legalAvailable':data['legal_available'],'complete':False,'onboardingRequirementSatisfied':False,
        'fullyExecuted':False,'prerequisiteSatisfied':bool(allowed),
        'prerequisiteReason':'not_required' if not data['required'] else 'admin_assessment_exception' if allowed else 'contract_incomplete',
        'assessmentAccess':bool(allowed or data['assessment_started']),'assessmentLaunchAllowed':bool(allowed),
        'organisationName':answers['organisation'].get('name'),
        'representativeName':answers['representative'].get('name'),'representativeEmail':answers['representative'].get('email'),
        'programmeName':answers['programme'].get('title'),'programmeRef':data['programme_ref'],
        'invitationStatus':invitation_workflow.invitation_status(invitation) if invitation else 'none',
        'invitationId':str(invitation.pk) if invitation else None,
        'invitationExpiresAt':invitation.expires_at.isoformat() if invitation else None,
        'deliveryStatus':invitation_workflow.delivery_state(delivery,attempted) if invitation else None,
        'correctionPending':data['corrections_pending'],'providerApprovalPending':False,
        'employerSignedPdfAvailable':False,'completedPdfAvailable':False,'updatedAt':data['updated_at'].isoformat()}
    result['canCopyInvitation'] = bool(result['canInvite'] and (not invitation or
        invitation_workflow.invitation_status(invitation) not in {'verified','used'}))
    result = api._present_status(result,answers=answers,contract=contract,invitation=invitation,
        delivery=delivery,delivery_attempt=attempted,corrections_pending=data['corrections_pending'],
        opened=data['opened'],assessment_completed=data['assessment_completed'] if result['assessmentAccess'] else False)
    return with_job(result, data)


def with_job(result, data):
    if not data or not data.get('job_id'):
        return result
    state = data.get('job_state') or ('running' if data.get('job_started_at') else 'queued')
    stamp = data.get('job_finished_at') or data.get('job_started_at') or data['job_requested_at']
    result['deliveryJob'] = {'id': str(data['job_id']), 'state': state, 'updatedAt': stamp.isoformat()}
    delivery = _record(data.get('delivery'))
    if state not in {'queued','running'} and delivery and delivery.occurred_at > stamp:
        return result  # A later authorised synchronous delivery supersedes old job feedback.
    if state in {'queued','running'}:
        result['invitationDelivery']['delivery'] = 'queued'
        result['deliveryStatus'] = 'queued'
    elif state == 'unconfirmed':
        result['invitationDelivery']['delivery'] = 'unconfirmed'
        result['deliveryStatus'] = 'unconfirmed'
    elif state == 'not_sent':
        result['invitationDelivery']['delivery'] = 'retry_available'
        result['deliveryStatus'] = 'retry_available'
    return result
