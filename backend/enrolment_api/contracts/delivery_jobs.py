"""Durable invitation delivery using the existing contract audit ledger.

No message bodies, link secrets or OTPs are stored in jobs. A committed provider
attempt without a result is deliberately not retried: sendMail has no idempotency
key and a timeout may mean it accepted the message.
"""
import json
import logging
import os
import time
import traceback
from datetime import timedelta

from django.db import connections, transaction
from django.db.models import Exists, OuterRef, CharField
from django.db.models.functions import Cast
from django.db.models.fields.json import KeyTextTransform
from django.utils import timezone

from . import invitation_workflow as flow
from .domain import ContractConflict
from .models import Contract, ContractEvent, ContractScope, ContractCorrection
from .request_reads import scope as read_scope

DB = 'enrolment'
CHANNEL = 'contract_invitation_delivery'
REQUESTED = 'invitation_delivery_requested'
STARTED = 'invitation_job_started'
COMPLETED = 'invitation_job_completed'
LEASE = timedelta(minutes=5)
logger = logging.getLogger(__name__)


def enabled():
    # An opt-in keeps installations without the dedicated worker compatible.
    return os.environ.get('CONTRACT_EMAIL_ASYNC_ENABLED') == '1'


def pending(*, job_id=None):
    done = ContractEvent.objects.using(DB).annotate(request_key=KeyTextTransform('request_id','details')).filter(
        event_type=COMPLETED, contract_id=OuterRef('contract_id'), request_key=Cast(OuterRef('pk'), CharField()))
    rows = ContractEvent.objects.using(DB).filter(event_type=REQUESTED).annotate(done=Exists(done)).filter(done=False)
    return rows.filter(pk=job_id) if job_id is not None else rows


def enqueue(data, *, learner_id, actor_account_id, resend=False):
    """Accept work durably under the same contract lock used by invitation sends."""
    flow._frontend_url()
    if not resend and data['deliveryStatus'] == 'sent' and data.get('invitationStatus') == 'pending':
        return None
    now = timezone.now()
    with transaction.atomic(using=DB):
        contract = Contract.objects.using(DB).select_for_update().only(
            'id', 'revision', 'updated_at', 'status', 'current_issue_id').get(pk=data['contract_id'])
        if (contract.revision != data['revision'] or contract.updated_at != data['updated_at'] or
                contract.current_issue_id or contract.status not in {'draft', 'invited'}):
            raise ContractConflict('Contract details changed. Refresh status before sending.')
        with connections[DB].cursor() as cursor:
            cursor.execute('''SELECT (
                SELECT jsonb_build_object('id',e.id::text,'state','queued','updatedAt',e.occurred_at)
                FROM enrolment."Contract_events" e WHERE e.contract_id=%s AND e.event_type=%s
                  AND NOT EXISTS (SELECT 1 FROM enrolment."Contract_events" done
                    WHERE done.contract_id=e.contract_id AND done.event_type=%s
                      AND done.details->>'request_id'=e.id::text)
                ORDER BY e.occurred_at DESC LIMIT 1),
                (SELECT count(*) FROM enrolment."Contract_events"
                 WHERE contract_id=%s AND event_type=%s AND occurred_at>=%s)''',
                [contract.pk, REQUESTED, COMPLETED, contract.pk, REQUESTED, now-timedelta(days=1)])
            previous, recent = cursor.fetchone()
        if previous:
            return json.loads(previous) if isinstance(previous,str) else previous
        if data['deliveryStatus'] in {'queued', 'unconfirmed'}:
            raise ContractConflict('An earlier delivery must be checked before sending again.')
        if recent >= flow.MAX_INVITATIONS_PER_DAY:
            raise ContractConflict('Invitation rate limit reached.')
        # The transactional notification is a wake-up only. The row is the
        # durable queue, recovered on worker startup even if a notification is lost.
        details = json.dumps({'learner_id': int(learner_id), 'resend': bool(resend)})
        with connections[DB].cursor() as cursor:
            cursor.execute('''WITH inserted AS (
                INSERT INTO enrolment."Contract_events"
                    (contract_id,event_type,actor_account_id,details,occurred_at)
                VALUES (%s,%s,%s,%s::jsonb,%s) RETURNING id,occurred_at
            ) SELECT id,occurred_at,pg_notify(%s,id::text) FROM inserted''',
                [contract.pk, REQUESTED, actor_account_id, details, now, CHANNEL])
            job_id, stamp, _ = cursor.fetchone()
    return {'id': str(job_id), 'state': 'queued', 'updatedAt': stamp.isoformat()}


def _event(job, event_type, **details):
    return ContractEvent.objects.using(DB).create(contract_id=job.contract_id, event_type=event_type,
        actor_account_id=job.actor_account_id, details={'request_id': str(job.pk), **details})


def _latest(job, event_type):
    return ContractEvent.objects.using(DB).filter(contract_id=job.contract_id, event_type=event_type,
        details__request_id=str(job.pk)).order_by('-occurred_at').first()


def process(job_id):
    """Claim once, revalidate before delivery, and recover without duplicate mail."""
    from . import http_api, phase9_api as api, prerequisite, services
    from .template import approved_terms
    from enrolment_api.document_templates.models import TemplateVersion
    if not enabled() or os.environ.get('CONTRACT_EMAIL_DELIVERY_ENABLED') != '1':
        raise ContractConflict('Asynchronous contract delivery is disabled.')
    with read_scope():
        if not http_api.runtime_database() or not prerequisite.enabled():
            raise ContractConflict('Contract onboarding is unavailable.')
        job = ContractEvent.objects.using(DB).get(pk=job_id, event_type=REQUESTED)
        with transaction.atomic(using=DB):
            Contract.objects.using(DB).select_for_update().only('id').get(pk=job.contract_id)
            completed = _latest(job, COMPLETED)
            if completed:
                return completed.details['state']
            started = _latest(job, STARTED)
            if started and timezone.now()-started.occurred_at < LEASE:
                return 'running'
            delivery = _latest(job, 'invitation_delivery')
            attempt = _latest(job, 'invitation_delivery_attempted')
            if delivery or attempt:
                state = ('sent' if delivery.details.get('sent') else 'unconfirmed'
                    if delivery.details.get('reason') == 'delivery_unconfirmed' else 'not_sent') if delivery else 'unconfirmed'
                _event(job, COMPLETED, state=state, stage='recovery', reason='persisted_provider_evidence')
                return state
            _event(job, STARTED)
        stage, reason, timings = 'authorisation', 'authorisation_revalidation_failed', {}
        started_at = time.perf_counter()
        mark = started_at
        def timing(name):
            nonlocal mark
            current = time.perf_counter()
            timings[name] = round((current-mark)*1000, 3)
            mark = current
        try:
            learner_id = job.details['learner_id']
            flow._actor(job.actor_account_id, learner_id)  # Account may have been deactivated since enqueue.
            requirement = prerequisite.requirement_for(learner_id)
            if requirement is None or not requirement.required:
                raise ContractConflict('Contract is no longer required.')
            timing('authorisation_ms')
            stage = 'readiness'
            reason = 'invitation_readiness_changed'
            learner = flow.EnrolmentUser.all_learners.using(DB).only('id','learner_type').get(pk=learner_id)
            if learner.learner_type in {'commercial','Commercial'}:
                raise ContractConflict('This learner does not use an apprenticeship contract.')
            prepared = api.prepare_prefill(learner_id)
            if api._missing_information(prepared['answers']) or api._version() is None:
                raise ContractConflict('Current invitation prerequisites are incomplete.')
            current_scope = ContractScope.objects.using(DB).filter(contract_id=job.contract_id,
                learner_id=learner_id, status='active',
                programme_ref=prepared['answers']['programme']['programme_ref']).exists()
            contract = Contract.objects.using(DB).get(pk=job.contract_id)
            if not current_scope or str(contract.organisation_id) != str(prepared['source']['organisation']['id']):
                reason = 'contract_scope_changed'
                raise ContractConflict('Learner contract scope changed.')
            reason = 'legal_approval_unavailable'
            approved_terms(TemplateVersion.objects.using(DB).get(pk=contract.template_version_id))
            reason = 'contract_no_longer_invitable'
            contract = services.refresh_unissued_draft(contract.pk, prepared)
            if (contract.current_issue_id or contract.status not in {'draft','invited'} or
                    ContractCorrection.objects.using(DB).filter(contract=contract,
                        status__in=['pending','approved','stale']).exists()):
                raise ContractConflict('The contract is not ready for an invitation.')
            timing('readiness_ms')
            stage = 'delivery'
            reason = 'delivery_interrupted'
            result = flow.send(contract.pk, learner_id=learner_id, actor_account_id=job.actor_account_id,
                resend=job.details.get('resend', False), request_id=job.pk)
            timing('delivery_ms')
            state = result['delivery'] if result['delivery'] in {'sent','not_sent','unconfirmed'} else 'unconfirmed'
            _event(job, COMPLETED, state=state, stage='completed', timings=timings)
            return state
        except Exception as exc:
            # No arbitrary exception strings/provider bodies: they may contain
            # recipient information, OTPs or token-bearing URLs.
            attempted = _latest(job, 'invitation_delivery_attempted')
            delivery = _latest(job, 'invitation_delivery')
            state = 'sent' if delivery and delivery.details.get('sent') else 'unconfirmed' if attempted else 'not_sent'
            safe = {'state': state, 'stage': stage, 'reason': reason, 'error_type': type(exc).__name__, 'timings': timings,
                **({key:delivery.details[key] for key in ('http_status','provider_error_code')
                    if key in delivery.details} if delivery else {}),
                'traceback': [{'file': os.path.basename(f.filename), 'line': f.lineno, 'function': f.name}
                              for f in traceback.extract_tb(exc.__traceback__)[-5:]]}
            _event(job, COMPLETED, **safe)
            logger.warning('Contract invitation job %s ended: stage=%s state=%s error_type=%s',
                job.pk, stage, state, type(exc).__name__)
            return state


def drain(*, job_id=None, limit=20):
    processed = 0
    # Bounded, targeted scalar retrieval. Running leases remain durable and are
    # reconsidered at their deadline; no queue is loaded into application memory.
    leased = ContractEvent.objects.using(DB).annotate(request_key=KeyTextTransform('request_id','details')).filter(event_type=STARTED,
        contract_id=OuterRef('contract_id'), request_key=Cast(OuterRef('pk'), CharField()),
        occurred_at__gte=timezone.now()-LEASE)
    ids = list(pending(job_id=job_id).annotate(leased=Exists(leased)).filter(leased=False)
        .order_by('occurred_at').values_list('pk', flat=True)[:limit])
    for identity in ids:
        process(identity)
        processed += 1
    return processed
