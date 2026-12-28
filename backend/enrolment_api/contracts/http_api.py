"""Default-off contract HTTP surface with an explicit standard-runtime gate.

This module does not expose signing or account provisioning. The external
representative has only a contract-scoped, email-verified cookie.
"""
import hashlib
import json
import logging
import os
from functools import wraps

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import DatabaseError, connections, transaction
from django.db.models import Case, CharField, Exists, IntegerField, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Cast
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from django.utils import timezone

from learner_api.constants import ACCESS_ENROLMENT, ACCESS_SUPER_ADMIN
from learner_api.models import EnrolmentUser, Organisation, OrganisationContact
from enrolment_api.auth import _accesses_of
from enrolment_api.document_templates.models import TemplateDraft, TemplateDraftRevision, TemplateVersion
from enrolment_api.document_templates.registry import PROGRAMMES
from . import invitation_workflow as invitations, services, template_management as templates
from .domain import ContractConflict, issuance_missing
from .models import (Contract, ContractCorrection, ContractEvent, ContractInvitation,
                     ContractScope, ContractSignature, ContractRequirement,
                     EmployerMembership, ManagerAssignment)
from .template import approved_terms, require_provider_terms
from .pdf import provider_fields
from .request_reads import once, scope as read_scope, bound_version

DB = 'enrolment'
logger = logging.getLogger(__name__)
COOKIE = 'contract_verified_session'
MARKER = 'contract-phase7-isolated-v1'


def response(payload, status=200):
    result = JsonResponse(payload, status=status)
    result['Cache-Control'] = 'private, no-store'
    result['Referrer-Policy'] = 'no-referrer'
    result['X-Content-Type-Options'] = 'nosniff'
    return result


def error(message, status):
    return response({'error': str(message)}, status)


def body(request, *, max_bytes=65536):
    if len(request.body) > max_bytes:
        raise ValueError('Request is too large.')
    try:
        value = json.loads(request.body)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError('Provide valid JSON.') from exc
    if not isinstance(value, dict):
        raise ValueError('Provide a JSON object.')
    return value


@once
def isolated_database():
    """Refuse a shared or unexpected target even if someone enables the route."""
    if os.environ.get('CONTRACT_PHASE7_API_ENABLED') != '1' or not getattr(settings, 'CONTRACT_PHASE7_ISOLATED', False):
        return False
    config = connections[DB].settings_dict
    if (config.get('ENGINE') != 'django.db.backends.postgresql'
            or config.get('HOST') not in {'127.0.0.1', 'localhost'}
            or str(config.get('PORT')) != '55477'
            or config.get('NAME') != 'contract_phase7_isolated'):
        return False
    try:
        with connections[DB].cursor() as cursor:
            cursor.execute('SELECT marker FROM public.contract_phase7_marker LIMIT 1')
            row = cursor.fetchone()
        return bool(row and row[0] == MARKER)
    except DatabaseError:
        return False


@once
def standard_database():
    """Permit a reviewed installation only after explicit configuration and schema checks."""
    if (getattr(settings, 'CONTRACT_PHASE7_ISOLATED', False)
            or os.environ.get('CONTRACT_STANDARD_RUNTIME_ENABLED') != '1'
            or os.environ.get('CONTRACT_STANDARD_SCHEMA_APPROVED') != '1'):
        return False
    if connections[DB].settings_dict.get('ENGINE') != 'django.db.backends.postgresql':
        return False
    models = (Contract, ContractScope, EmployerMembership, ManagerAssignment,
              ContractInvitation, ContractCorrection, ContractSignature,
              ContractRequirement, ContractEvent, Organisation, OrganisationContact,
              TemplateDraft, TemplateDraftRevision, TemplateVersion)
    table_names = [model._meta.db_table.rsplit('"', 1)[-1] for model in models]
    try:
        with connections[DB].cursor() as cursor:
            cursor.execute('''SELECT c.relname, a.attname
                              FROM pg_catalog.pg_class c
                              JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                              JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid
                              WHERE n.nspname = %s AND c.relname = ANY(%s)
                                AND a.attnum > 0 AND NOT a.attisdropped''',
                           ['enrolment', table_names])
            actual = {}
            for table, column in cursor.fetchall():
                actual.setdefault(table, set()).add(column)
            return all({field.column for field in model._meta.concrete_fields}
                       <= actual.get(model._meta.db_table.rsplit('"', 1)[-1], set())
                       for model in models)
    except DatabaseError:
        return False


def runtime_database():
    return isolated_database() or standard_database()


def admin_account(request):
    account = getattr(request, 'login_account', None)
    if (not account or not account.is_active or account.role != 'admin'
            or account.subject_type != 'staff'):
        return None
    return account if _accesses_of(account) & {ACCESS_ENROLMENT, ACCESS_SUPER_ADMIN} else None


def guarded(*, admin=False, renew_session=False):
    def decorate(view):
        @csrf_protect
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            with read_scope():
                return checked(request, *args, **kwargs)

        def checked(request, *args, **kwargs):
            if not runtime_database():
                return error('Contract API is unavailable.', 503)
            if admin and not admin_account(request):
                return error('Not found.', 404)
            try:
                result = view(request, *args, **kwargs)
                if renew_session and 200 <= result.status_code < 300:
                    renewal = invitations.renew_direct_session(_external_token(request))
                    if renewal:
                        token, max_age = renewal
                        _set_session_cookie(result, token, max_age=max_age)
                return result
            except ContractConflict as exc:
                status = 401 if not admin and str(exc).startswith('Verified contract session') else 409
                return error(exc, status)
            except (ValueError, TypeError, KeyError) as exc:
                return error(exc, 400)
            except (ObjectDoesNotExist, ValidationError) as exc:
                return error('Not found.', 404)
            except DatabaseError:
                logger.exception('Contract database operation failed')
                return error('Contract data is temporarily unavailable.', 503)
        return wrapped
    return decorate


def method(request, *allowed):
    if request.method not in allowed:
        return error('Method not allowed.', 405)
    return None


def builder_write_gate():
    if os.environ.get('CONTRACT_BUILDER_HISTORY_WRITES_ENABLED') != '1':
        return error('Contract Builder editing is temporarily paused.', 503)
    return None


def _scope(contract):
    scopes = ContractScope.objects.using(DB).filter(contract=contract)
    scope = scopes.filter(status='active').first()
    if scope is None and contract.status in {'cancelled', 'superseded', 'completed'}:
        scope = scopes.order_by('-created_at').first()
    if scope is None:
        raise ContractConflict('Contract scope is unavailable.')
    learner = EnrolmentUser.all_learners.using(DB).only('id', 'organisation_id', 'username', 'email').get(pk=scope.learner_id)
    if learner.organisation_id != contract.organisation_id and contract.status not in {'cancelled', 'superseded', 'completed'}:
        reviewed_change = ContractCorrection.objects.using(DB).filter(contract=contract,
            target_kind='organisation', field_key='legal_entity', status='approved').exists()
        if not reviewed_change:
            raise ContractConflict('Learner organisation no longer matches the contract.')
    return scope, learner


def _contract(contract_id):
    contract = Contract.objects.using(DB).get(pk=contract_id)
    _scope(contract)
    return contract


def _correction(row, contract):
    path = f'{row.target_kind}.{row.field_key}'
    source = ((contract.draft_source or {}).get('fields') or {}).get(path) or {}
    if path == 'organisation.legal_entity':
        source = {'source_entity': 'learner', 'source_field': 'Organisation_id',
                  'source_record_id': str(row.target_id)}
    return {'id': str(row.pk), 'field': path, 'targetKind': row.target_kind,
            'targetId': row.target_id, 'original': row.original_value,
            'proposed': row.proposed_value, 'reason': row.reason,
            'status': row.status, 'sensitive': row.sensitive,
            'requestedAt': row.requested_at.isoformat(),
            'requestedBy': row.requested_by_email,
            'decisionNote': row.decision_reason,
            'decidedAt': row.decided_at.isoformat() if row.decided_at else None,
            'appliedAt': row.applied_at.isoformat() if row.applied_at else None,
            'source': source.get('original_source') or {key: source.get(key) for key in
                ('source_entity', 'source_field', 'source_record_id')}}


def _legal(contract):
    provider = (contract.draft_source or {}).get('learningProvider')
    provider_details = [{'label': label, 'value': value} for label, value in provider_fields(provider)]
    incomplete = {'status': 'incomplete', 'version': None, 'sections': [], 'provider': provider_details}
    if not contract.template_version_id:
        return incomplete
    try:
        version = bound_version(contract.template_version_id)
    except TemplateVersion.DoesNotExist:
        return incomplete
    try:
        approved = approved_terms(version)
    except ContractConflict:
        return incomplete
    try:
        require_provider_terms(version, provider)
    except ContractConflict as exc:
        return {**incomplete, 'missingClauses': [str(exc)]}
    # HttpContractApi echoes templateHash as an opaque response-reuse binding.
    # Provider details are contract-specific, so a matching published-template
    # hash alone must not reuse stale provider data. Hash only this small
    # projection; the immutable published content/PDF checksums stay unchanged.
    binding = hashlib.sha256(json.dumps({
        'template': approved['template_hash'],
        'providerId': (provider or {}).get('id'), 'provider': provider_details,
    }, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')).hexdigest()
    return {'status': 'approved', 'version': approved['terms_version'],
            'provider': provider_details,
            'sections': [{'number': part['number'], 'heading': part['heading'], 'body': part['body']}
                         for part in version.content['termsParts']],
            'declarations': version.content.get('contractDeclarations', []),
            'privacyStatement': (version.content.get('sourceStatements') or {}).get('dataProcessing', ''),
            'formLayout': services._contract_layout(contract),
            'templateHash': binding,
            'templateContentHash': approved['template_hash'],
            'signatureRequirements': version.content.get('signatureRequirements', {})}


def _draft(contract, *, admin=False, known_template_hash=None):
    scope, learner = _scope(contract)
    source = contract.draft_source or {}
    corrections = [_correction(row, contract) for row in ContractCorrection.objects.using(DB).filter(contract=contract).order_by('requested_at')]
    verified = ContractInvitation.objects.using(DB).filter(contract=contract,
        email_verified_at__isnull=False, revoked_at__isnull=True, used_at__isnull=True,
        expires_at__gt=timezone.now()).exists()
    if not verified:
        verified = any(invitations.has_direct_link_access(invitation) for invitation in
            ContractInvitation.objects.using(DB).filter(contract=contract,
                revoked_at__isnull=True, used_at__isnull=True, expires_at__gt=timezone.now()))
    legal = _legal(contract)
    outstanding = issuance_missing(contract.draft_answers, False, verified_email=verified,
                                   form_layout=legal.get('formLayout'))
    if services._programme_source_mismatch(contract):
        outstanding.append('programme_source_mismatch_requires_review')
    outstanding += services._missing_section_confirmations(contract)
    if any(row['status'] in {'pending', 'approved', 'stale'} for row in corrections):
        outstanding.append('pending_corrections')
    if any(row['field'] == 'organisation.legal_entity' and row['status'] == 'approved' for row in corrections):
        outstanding.append('legal_employer_replacement_required')
    if legal['status'] != 'approved':
        outstanding.append('approved_template_missing')
    from .input_rules import presentation_rules
    result = {'id': str(contract.pk), 'revision': contract.revision, 'status': contract.status,
              'fieldRules': presentation_rules(),
              'answers': contract.draft_answers, 'fields': source.get('fields') or {},
              'conflicts': source.get('conflicts') or [],
              'sectionConfirmations': {key: True for key in (source.get('section_confirmations') or {})},
              'existingManager': source.get('existing_manager'),
              'corrections': corrections, 'legal': legal,
              'progress': source.get('representative_progress') or {'lastSection': 0, 'maxReached': 0, 'correctionDrafts': {}},
              'outstanding': list(dict.fromkeys(outstanding))}
    if contract.current_issue_id:
        from enrolment_api.document_templates.models import IssuedTemplate
        issue = IssuedTemplate.objects.using(DB).get(pk=contract.current_issue_id)
        result['document'] = {'issueId': str(issue.pk),
            'sha256': issue.template_snapshot.get('pdfSha256'),
            'issuedAt': issue.issued_at.isoformat(),
            'termsVersion': issue.template_snapshot.get('termsVersion')}
    if contract.current_issue_id and contract.status in {'awaiting_provider_signature', 'completed'}:
        from enrolment_api.document_templates.models import RenderHistory
        kind = 'completed_signed_pdf' if contract.status == 'completed' else 'employer_signed_pdf'
        signed_hash = RenderHistory.objects.using(DB).filter(issue_id=contract.current_issue_id, payload__kind=kind).values_list('payload__sha256', flat=True).first()
        if signed_hash:
            result['signedDocument'] = {'issueId': str(contract.current_issue_id), 'sha256': signed_hash,
                'termsVersion': result['document']['termsVersion'], 'kind': kind}
    if known_template_hash and legal.get('templateHash') == known_template_hash and legal['status'] == 'approved':
        result.pop('legal')
        result['legalBinding'] = known_template_hash
    if admin:
        from .models import ContractSignature
        from . import prerequisite
        from enrolment_api.document_templates.models import RenderHistory
        organisation = Organisation.objects.using(DB).get(pk=contract.organisation_id)
        delivery_events = list(ContractEvent.objects.using(DB).filter(contract=contract,
            event_type='invitation_delivery').order_by('-occurred_at'))
        delivery_by_invitation = {}
        for event in delivery_events:
            key = event.details.get('invitation_id')
            delivery_by_invitation.setdefault(key, []).append(event)
        eligible, eligibility_reason, _eligible_scope = prerequisite.check(scope.learner_id)
        result.update(onboarding={'bksbEligible': eligible, 'reason': eligibility_reason,
                                  'fullyExecuted': contract.status == 'completed',
                                  'assessmentStarted': prerequisite.assessment_started(scope.learner_id, learner)},
                      learner={'id': scope.learner_id, 'name': learner.username,
                               'email': learner.email},
                      organisation={'id': organisation.pk, 'name': organisation.name},
                       programme={'ref': scope.programme_ref,
                                  'name': (scope.programme_snapshot or {}).get('title')
                                      or PROGRAMMES.get(scope.programme_ref) or scope.programme_ref,
                                  'source': scope.programme_source},
                      invitations=[{'id': str(item.pk), 'email': item.recipient_email,
                                    'status': invitations.invitation_status(item),
                                    'createdAt': item.created_at.isoformat(),
                                    'expiresAt': item.expires_at.isoformat(),
                                    'attempts': len(delivery_by_invitation.get(str(item.pk), [])),
                                    'delivery': ('sent' if any(event.details.get('sent') for event in delivery_by_invitation.get(str(item.pk), []))
                                                 else 'not_sent' if delivery_by_invitation.get(str(item.pk)) else 'not_attempted'),
                                    'lastSentAt': next((event.occurred_at.isoformat() for event in delivery_by_invitation.get(str(item.pk), [])
                                                        if event.details.get('sent')), None)}
                                   for item in ContractInvitation.objects.using(DB).filter(contract=contract).order_by('-created_at')],
                      audit=[{'id': event.pk, 'type': event.event_type,
                              'at': event.occurred_at.isoformat(), 'actorEmail': event.actor_email,
                              'actorAccountId': event.actor_account_id, 'details': event.details}
                             for event in ContractEvent.objects.using(DB).filter(contract=contract).order_by('-occurred_at')[:200]])
        if contract.current_issue_id:
            result['signatures'] = [{'party': row.signer_party, 'name': row.signer_name,
                'verifiedEmail': row.verified_email, 'signedAt': row.signed_at.isoformat(),
                'pdfSha256': row.pdf_sha256, 'termsVersion': row.consent_version}
                for row in ContractSignature.objects.using(DB).filter(issue_id=contract.current_issue_id)]
            final = RenderHistory.objects.using(DB).filter(issue_id=contract.current_issue_id,
                payload__kind='completed_signed_pdf').first()
            result['finalSha256'] = final.payload.get('sha256') if final else None
    return result


@guarded(admin=True)
def admin_contracts(request):
    if problem := method(request, 'GET', 'POST'):
        return problem
    if request.method == 'POST':
        data = body(request)
        learner_id = int(data['learnerId'])
        version = TemplateVersion.objects.using(DB).get(pk=data['templateVersionId'], document_key=templates.KEY)
        approved_terms(version)
        contract, _scope_row = services.create_prefilled_draft(learner_id=learner_id,
            template_version_id=version.pk,
            provider_signature_required=version.content['signatureRequirements']['provider'])
        return response(_draft(contract, admin=True), 201)
    status = request.GET.get('status', '').strip()
    search = request.GET.get('q', '').strip()
    learner_filter = request.GET.get('learnerId', '').strip()
    if len(search) > 120:
        raise ValueError('Search is too long.')
    if learner_filter and (not learner_filter.isdecimal() or len(learner_filter) > 15):
        raise ValueError('Invalid learner filter.')
    page = int(request.GET.get('page', '1'))
    page_size = int(request.GET.get('pageSize', '25'))
    if page < 1 or page > 1000000 or page_size < 1 or page_size > 100:
        raise ValueError('Invalid page or page size.')
    needs_review = request.GET.get('needsReview', 'false') == 'true'
    if status and status not in {'draft', 'invited', 'ready_to_issue', 'awaiting_employer_signature',
                                 'awaiting_provider_signature', 'correction_pending', 'completed',
                                 'cancelled', 'superseded'}:
        raise ValueError('Invalid contract status.')
    unresolved = ContractCorrection.objects.using(DB).filter(contract_id=OuterRef('pk'),
        status__in=['pending', 'approved', 'stale'])
    all_contracts = Contract.objects.using(DB).annotate(has_pending_correction=Exists(unresolved))
    review_statuses = ['correction_pending', 'awaiting_provider_signature']
    summary = {'total': all_contracts.count(),
               'needsReview': all_contracts.filter(Q(status__in=review_statuses) | Q(has_pending_correction=True)).count(),
               'completed': all_contracts.filter(status='completed').count()}
    scopes = (ContractScope.objects.using(DB).filter(contract_id=OuterRef('pk'))
              .annotate(priority=Case(When(status='active', then=Value(0)),
                                      default=Value(1), output_field=IntegerField()))
              .order_by('priority', '-created_at'))
    query = all_contracts.annotate(
        learner_id_value=Subquery(scopes.values('learner_id')[:1]),
        programme_ref_value=Subquery(scopes.values('programme_ref')[:1]),
        programme_title_value=Subquery(scopes.values('programme_snapshot__title')[:1]),
        contract_id_text=Cast('id', output_field=CharField()),
    )
    learners = EnrolmentUser.all_learners.using(DB).filter(pk=OuterRef('learner_id_value'))
    organisations = Organisation.objects.using(DB).filter(pk=OuterRef('organisation_id'))
    query = query.annotate(learner_name=Subquery(learners.values('username')[:1]),
                           learner_email=Subquery(learners.values('email')[:1]),
                           organisation_name=Subquery(organisations.values('name')[:1]))
    if status:
        query = query.filter(status=status)
    if needs_review:
        query = query.filter(Q(status__in=review_statuses) | Q(has_pending_correction=True))
    if learner_filter:
        query = query.filter(learner_id_value=int(learner_filter))
    if search:
        matching_programmes = [ref for ref, name in PROGRAMMES.items() if search.casefold() in name.casefold()]
        query = query.filter(Q(contract_id_text__icontains=search) | Q(learner_name__icontains=search)
                             | Q(learner_email__icontains=search) | Q(organisation_name__icontains=search)
                             | Q(programme_ref_value__icontains=search) | Q(programme_title_value__icontains=search)
                             | Q(programme_ref_value__in=matching_programmes))
    query = query.filter(learner_id_value__isnull=False)
    total_filtered = query.count()
    rows = [{'id': str(row.pk), 'status': row.status, 'revision': row.revision,
             'learner': {'id': row.learner_id_value, 'name': row.learner_name or 'Unnamed learner'},
             'organisation': {'id': row.organisation_id, 'name': row.organisation_name or 'Unknown organisation'},
             'programmeRef': row.programme_ref_value,
             'programmeName': row.programme_title_value or PROGRAMMES.get(row.programme_ref_value) or row.programme_ref_value,
             'updatedAt': row.updated_at.isoformat()}
            for row in query.order_by('-updated_at', '-created_at')[(page - 1) * page_size:page * page_size]]
    return response({'results': rows, 'summary': summary, 'count': total_filtered,
                     'page': page, 'pageSize': page_size,
                     'pages': (total_filtered + page_size - 1) // page_size,
                     'statuses': list(all_contracts.order_by().values_list('status', flat=True).distinct())})


@guarded(admin=True)
def admin_learner_search(request):
    if problem := method(request, 'GET'):
        return problem
    search = request.GET.get('q', '').strip()
    if len(search) < 2 or len(search) > 100:
        return response({'results': []}) if len(search) < 2 else error('Search is too long.', 400)
    organisations = Organisation.objects.using(DB).filter(pk=OuterRef('organisation_id'))
    learners = EnrolmentUser.objects.using(DB).annotate(
        id_text=Cast('id', output_field=CharField()),
        organisation_name=Subquery(organisations.values('name')[:1]))
    learners = learners.filter(Q(username__icontains=search) | Q(reference_number__icontains=search)
        | Q(aptem_id__icontains=search) | Q(email__icontains=search) | Q(id_text__icontains=search))
    rows = [{'id': learner.pk, 'name': learner.username or 'Unnamed learner',
             'reference': learner.reference_number or learner.aptem_id or str(learner.pk),
             'organisation': learner.organisation_name or 'No linked organisation',
             'programme': learner.target_programme or learner.programme or 'Programme pending'}
            for learner in learners.order_by('username', 'id')[:12]]
    return response({'results': rows})


@guarded(admin=True)
def admin_learner_review(request, learner_id):
    if problem := method(request, 'GET'):
        return problem
    learner = EnrolmentUser.objects.using(DB).get(pk=learner_id)
    from .prefill import prepare_prefill
    try:
        prepared = prepare_prefill(learner.pk)
        programme = prepared['answers'].get('programme') or {}
        organisation = prepared['answers'].get('organisation') or {}
        programme_ref = programme.get('programme_ref')
        reason = None if programme_ref else 'A verified intended programme is required before creating a contract.'
    except ContractConflict as exc:
        organisation = Organisation.objects.using(DB).filter(pk=learner.organisation_id).first()
        programme_ref = None
        programme = {}
        reason = str(exc)
    return response({'id': learner.pk, 'name': learner.username or 'Unnamed learner',
                     'reference': learner.reference_number or learner.aptem_id or str(learner.pk),
                     'organisation': organisation.get('name') if isinstance(organisation, dict)
                         else organisation.name if organisation else 'No linked organisation',
                     'programme': programme.get('title') or PROGRAMMES.get(programme_ref)
                         or programme_ref or 'Programme pending',
                     'programmeRef': programme_ref, 'ready': reason is None, 'reason': reason})


@guarded(admin=True)
def admin_contract(request, contract_id):
    if problem := method(request, 'GET'):
        return problem
    return response(_draft(_contract(contract_id), admin=True))


@guarded(admin=True)
def admin_amendment(request, contract_id):
    if problem := method(request, 'POST'):
        return problem
    note = str(body(request).get('note') or '').strip()
    if not note or len(note) > 2000:
        raise ValueError('A written amendment reason is required.')
    actor = admin_account(request)
    with transaction.atomic(using=DB):
        original = Contract.objects.using(DB).select_for_update().get(pk=contract_id)
        scope, _learner = _scope(original)
        if original.status != 'completed' or not original.current_issue_id:
            raise ContractConflict('Only a completed issued contract can start an amendment.')
        if original.superseded_by_id:
            replacement = Contract.objects.using(DB).get(pk=original.superseded_by_id)
            return response({'amendmentContractId': str(replacement.pk), 'existing': True})
        replacement, replacement_scope = services.create_prefilled_draft(
            learner_id=scope.learner_id, template_version_id=original.template_version_id,
            provider_signature_required=original.provider_signature_required)
        if replacement.pk == original.pk:
            raise ContractConflict('A separate amendment draft is required.')
        original.superseded_by_id = replacement.pk
        original.save(using=DB, update_fields=['superseded_by_id', 'updated_at'])
        ContractEvent.objects.using(DB).create(contract=original, scope=scope,
            event_type='amendment_started', actor_account_id=actor.pk,
            details={'amendment_contract_id': str(replacement.pk), 'reason': note,
                     'original_status': 'completed', 'original_issue_id': str(original.current_issue_id)})
        ContractEvent.objects.using(DB).create(contract=replacement, scope=replacement_scope,
            event_type='amendment_of_completed_contract', actor_account_id=actor.pk,
            details={'original_contract_id': str(original.pk), 'reason': note})
    return response({'amendmentContractId': str(replacement.pk), 'originalContractId': str(original.pk)}, 201)


@guarded(admin=True)
def admin_invitation(request, contract_id):
    if problem := method(request, 'POST'):
        return problem
    contract = _contract(contract_id)
    scope, _learner = _scope(contract)
    data = body(request)
    action = data.get('action')
    actor = admin_account(request)
    if action in {'send', 'resend'}:
        result = invitations.send(contract.pk, learner_id=scope.learner_id,
                                  actor_account_id=actor.pk, resend=action == 'resend')
    elif action == 'regenerate':
        result = invitations.regenerate(contract.pk, learner_id=scope.learner_id, actor_account_id=actor.pk)
    elif action == 'revoke':
        if not data.get('invitationId'):
            raise ValueError('Invitation ID is required.')
        invitation = invitations.revoke(contract.pk, data['invitationId'], learner_id=scope.learner_id, actor_account_id=actor.pk)
        result = {'invitation_id': str(invitation.pk), 'status': invitations.invitation_status(invitation)}
    else:
        raise ValueError('Unknown invitation action.')
    return response(result)


@guarded(admin=True)
def admin_corrections(request, contract_id):
    if problem := method(request, 'GET'):
        return problem
    contract = _contract(contract_id)
    return response({'results': [_correction(row, contract) for row in
        ContractCorrection.objects.using(DB).filter(contract=contract).order_by('-requested_at')]})


@guarded(admin=True)
def admin_correction(request, contract_id, correction_id):
    if problem := method(request, 'POST'):
        return problem
    contract = Contract.objects.using(DB).get(pk=contract_id)
    row = ContractCorrection.objects.using(DB).get(pk=correction_id, contract=contract)
    data = body(request)
    action = data.get('action')
    note = data.get('note', '')
    actor = admin_account(request)
    if action in {'approve-and-send', 'edit-and-resend', 'apply-and-send'}:
        with transaction.atomic(using=DB):
            if action == 'edit-and-resend':
                services.edit_correction_proposal(row.pk, approver_account_id=actor.pk,
                    proposed_value=data['proposed'], reason=note)
            if action != 'apply-and-send':
                updated = services.decide_correction(row.pk, approver_account_id=actor.pk,
                    approve=True, reason=note)
            else:
                updated = ContractCorrection.objects.using(DB).get(pk=row.pk)
            if updated.status != 'approved':
                return response({'status': updated.status, 'delivery': 'not_sent',
                                 'message': 'The source changed; this request needs fresh review.'})
            try:
                updated = services.confirm_correction_applied(row.pk, approver_account_id=actor.pk)
            except ContractConflict as exc:
                return response({'status': 'approved_pending_source_update', 'delivery': 'not_sent',
                                 'message': str(exc), 'correction': _correction(updated, contract)})
            current = Contract.objects.using(DB).get(pk=contract.pk)
            if current.status == 'correction_pending' and not ContractCorrection.objects.using(DB).filter(
                    contract=current, sensitive=True, status__in=['pending', 'approved', 'stale']).exists():
                services.resume_after_corrections(current.pk)
            ContractEvent.objects.using(DB).create(contract_id=contract.pk, event_type='correction_revision_ready',
                actor_account_id=actor.pk, details={'correction_id': str(row.pk),
                    'revision': Contract.objects.using(DB).get(pk=contract.pk).revision})
        current = Contract.objects.using(DB).get(pk=contract.pk)
        if current.status == 'correction_pending':
            return response({'status': 'awaiting_other_corrections', 'delivery': 'not_sent',
                             'message': 'Other blocking corrections still need review.'})
        result = invitations.send(current.pk, learner_id=_scope(current)[0].learner_id,
                                  actor_account_id=actor.pk, resend=True)
        current.refresh_from_db(using=DB)
        return response({**result, 'status': current.status, 'revision': current.revision})
    if action in {'approve', 'reject'}:
        updated = services.decide_correction(row.pk, approver_account_id=actor.pk,
            approve=action == 'approve', reason=note)
        if action == 'reject' and contract.status == 'correction_pending' and not ContractCorrection.objects.using(DB).filter(
                contract=contract, sensitive=True, status__in=['pending', 'approved', 'stale']).exists():
            services.resume_after_corrections(contract.pk)
    elif action == 'apply':
        updated = services.confirm_correction_applied(row.pk, approver_account_id=actor.pk)
    elif action == 'close-stale':
        updated = services.close_stale_correction(row.pk, approver_account_id=actor.pk, reason=note)
    elif action == 'replace-legal-employer':
        replacement = services.replace_after_legal_employer_change(row.pk,
            approver_account_id=actor.pk, reason=note)
        return response({'replacementContractId': str(replacement.pk), 'oldContractId': str(contract.pk)})
    else:
        raise ValueError('Unknown correction action.')
    if action in {'apply', 'close-stale'} and contract.status == 'correction_pending' and not ContractCorrection.objects.using(DB).filter(
            contract=contract, sensitive=True, status__in=['pending', 'approved', 'stale']).exists():
        services.resume_after_corrections(contract.pk)
    return response(_correction(updated, Contract.objects.using(DB).get(pk=contract.pk)))


@guarded(admin=True)
def admin_resume(request, contract_id):
    if problem := method(request, 'POST'):
        return problem
    contract = _contract(contract_id)
    note = str(body(request).get('note') or '').strip()
    if not note:
        raise ValueError('A written review note is required.')
    with transaction.atomic(using=DB):
        resumed = services.resume_after_corrections(contract.pk)
        ContractEvent.objects.using(DB).create(contract=resumed, event_type='correction_review_resumed',
            actor_account_id=admin_account(request).pk, details={'note': note})
    return response(_draft(resumed, admin=True))


@guarded(admin=True)
def admin_manager_review(request, contract_id):
    if problem := method(request, 'POST'):
        return problem
    contract = _contract(contract_id)
    data = body(request)
    event = services.review_manager_change(contract.pk, approver_account_id=admin_account(request).pk,
        expected_revision=data.get('revision'), reason=str(data.get('note') or ''))
    return response({'reviewed': True, 'eventId': event.pk})


@guarded(admin=True)
def admin_source_review(request, contract_id):
    if problem := method(request, 'POST'):
        return problem
    contract = _contract(contract_id)
    data = body(request)
    event = services.review_source_identity(contract.pk, approver_account_id=admin_account(request).pk,
        expected_revision=data.get('revision'), reason=str(data.get('note') or ''))
    return response({'reviewed': True, 'eventId': event.pk})


@guarded(admin=True)
def admin_templates(request):
    if problem := method(request, 'GET', 'POST', 'PUT'):
        return problem
    actor = admin_account(request)
    if request.method == 'GET':
        return response(templates.overview())
    if problem := builder_write_gate():
        return problem
    if request.method == 'POST':
        return response({'draft': templates.create_draft(actor=actor.email)}, 201)
    data = body(request, max_bytes=524288)
    return response({'draft': templates.save_draft(data['content'], revision=data['revision'],
        base_version=data['baseVersion'], content_hash=data.get('contentHash'), actor=actor.email)})


@guarded(admin=True)
def admin_template_revisions(request):
    if problem := method(request, 'GET'):
        return problem
    return response(templates.revision_history(
        limit=int(request.GET.get('limit', '50')), offset=int(request.GET.get('offset', '0'))))


@guarded(admin=True)
def admin_template_revision(request, snapshot_id):
    if problem := method(request, 'GET'):
        return problem
    return response(templates.revision_detail(snapshot_id))


@guarded(admin=True)
def admin_template_revision_compare(request):
    if problem := method(request, 'GET'):
        return problem
    import uuid
    return response(templates.compare_revisions(
        uuid.UUID(request.GET['left']), uuid.UUID(request.GET['right'])))


@guarded(admin=True)
def admin_template_fork(request):
    if problem := method(request, 'POST'):
        return problem
    if problem := builder_write_gate():
        return problem
    data = body(request)
    return response({'draft': templates.fork_working_revision(
        revision=data['revision'], content_hash=data.get('contentHash'),
        actor=admin_account(request).email)}, 201)


@guarded(admin=True)
def admin_template_restore(request, snapshot_id):
    if problem := method(request, 'POST'):
        return problem
    if problem := builder_write_gate():
        return problem
    data = body(request)
    return response({'draft': templates.restore_revision(snapshot_id,
        revision=data['revision'], content_hash=data.get('contentHash'),
        actor=admin_account(request).email)}, 201)


@guarded(admin=True)
def admin_template_placeholders(request):
    if problem := method(request, 'GET'):
        return problem
    return response({'keys': sorted(templates.PLACEHOLDERS)})


@guarded(admin=True)
def admin_template_preview(request):
    if problem := method(request, 'POST'):
        return problem
    return response(templates.preview_draft(revision=body(request)['revision']))


@guarded(admin=True)
def admin_template_pdf_preview(request):
    if problem := method(request, 'POST'):
        return problem
    import hashlib
    from .pdf import render_builder_preview
    from .phase8_api import _pdf_response
    content = templates.validate_content(body(request, max_bytes=524288)['content'])
    raw = render_builder_preview(content)
    result = _pdf_response(raw, filename='contract-template-fictional-preview.pdf',
                           sha256=hashlib.sha256(raw).hexdigest(), binary_transport=True)
    import fitz
    with fitz.open(stream=raw, filetype='pdf') as document:
        result['X-Contract-Preview-Pages'] = str(document.page_count)
    return result


@guarded(admin=True)
def admin_template_from_version(request, version_id):
    if problem := method(request, 'POST'):
        return problem
    if problem := builder_write_gate():
        return problem
    return response({'draft': templates.create_draft_from_version(version_id,
        actor=admin_account(request).email)}, 201)


@guarded(admin=True)
def admin_template_publish(request):
    if problem := method(request, 'POST'):
        return problem
    if problem := builder_write_gate():
        return problem
    data = body(request)
    if 'publicationConfirmed' in data and data['publicationConfirmed'] is not True:
        raise ValueError('Explicit publication confirmation is required.')
    if 'publicationConfirmed' not in data and data.get('legalReviewConfirmed') is not True:
        raise ValueError('Explicit legal review confirmation is required.')
    actor = admin_account(request)
    return response({'published': templates.publish_draft(revision=data['revision'],
        content_hash=data.get('contentHash'), approval_note=data.get('approvalNote'),
        actor=actor.email, actor_account_id=actor.pk,
        accept_review_findings=data.get('acceptReviewFindings') is True,
        reviewed_parts=data.get('reviewedParts'),
        publication_confirmed=data.get('publicationConfirmed') is True)}, 201)


@guarded(admin=True)
def admin_template_version(request, version_id):
    if problem := method(request, 'GET'):
        return problem
    return response(templates.version_detail(version_id))


def _external_token(request):
    return request.COOKIES.get(COOKIE) or ''


def _set_session_cookie(result, token, *, max_age=invitations.SESSION_SECONDS):
    result.set_cookie(COOKIE, token, max_age=max_age,
        secure=True, httponly=True, samesite='Strict', path='/enrolment_api/contracts/external/')


def _session_response(payload, token):
    result = response(payload)
    _set_session_cookie(result, token)
    return result


@guarded()
def external_link_access(request, invitation_id):
    if problem := method(request, 'POST'):
        return problem
    key = 'contract-link-attempt:' + hashlib.sha256(
        f'{invitation_id}:{request.META.get("REMOTE_ADDR", "")}'.encode()).hexdigest()
    if cache.add(key, 1, timeout=60):
        attempts = 1
    else:
        try:
            attempts = cache.incr(key)
        except ValueError:
            cache.set(key, 1, timeout=60)
            attempts = 1
    if attempts > 30:
        return error('Too many invitation attempts. Please wait and retry.', 429)
    data = body(request)
    if set(data) != {'token'}:
        raise ValueError('Provide the invitation token.')
    token = invitations.open_direct_link(invitation_id, token=data['token'])
    return _session_response({'opened': True}, token)


@guarded()
@ensure_csrf_cookie
def external_csrf(request):
    if problem := method(request, 'GET'):
        return problem
    return response({'ready': True})


@guarded()
def external_otp(request, invitation_id):
    if problem := method(request, 'POST'):
        return problem
    data = body(request)
    action = data.get('action')
    if action == 'request':
        result = invitations.request_otp(invitation_id, token=str(data.get('token') or ''))
    elif action == 'verify':
        token = invitations.verify_otp(invitation_id, token=str(data.get('token') or ''), code=data.get('code'))
        return _session_response({'verified': True}, token)
    elif action == 'resume-request':
        result = invitations.request_resume_otp(invitation_id)
    elif action == 'resume-verify':
        token = invitations.verify_resume_otp(invitation_id, code=data.get('code'))
        return _session_response({'verified': True}, token)
    else:
        raise ValueError('Unknown verification action.')
    return response(result)


@guarded(renew_session=True)
def external_draft(request):
    if problem := method(request, 'GET', 'PATCH'):
        return problem
    token = _external_token(request)
    if request.method == 'PATCH':
        data = body(request)
        # The transactional service authenticates and rechecks the scoped session
        # under the contract/invitation locks. Do not load the same context three times.
        contract = invitations.save_verified_draft(token, None, data.get('answers'),
            expected_revision=data.get('revision'), progress=data.get('progress'),
            advance_from=data.get('advanceFrom'), return_contract=True)
    else:
        contract, _invitation = invitations._verified_context(token, read_signed=True)
    return response(_draft(contract, known_template_hash=data.get('knownTemplateHash') if request.method == 'PATCH' else None))


@guarded()
def external_session(request):
    if problem := method(request, 'DELETE'):
        return problem
    with transaction.atomic(using=DB):
        contract, invitation = invitations._verified_context(_external_token(request), lock=True)
        payload = invitations.session_payload(_external_token(request))
        if payload.get('access') == 'link':
            ContractEvent.objects.using(DB).create(contract=contract, event_type='direct_link_session_ended',
                actor_email=invitation.recipient_email,
                details={'invitation_id': str(invitation.pk), 'session_id': payload['session_id']})
        else:
            # Preserve the legacy OTP session's original single-use logout rule.
            invitation.token_hash = invitations._token_hash(invitations.secrets.token_urlsafe(32))
            invitation.email_verified_at = None
            invitation.save(using=DB, update_fields=['token_hash', 'email_verified_at'])
        ContractEvent.objects.using(DB).create(contract=contract, event_type='verified_session_ended',
            actor_email=invitation.recipient_email, details={'invitation_id': str(invitation.pk)})
    result = response({'ended': True})
    result.delete_cookie(COOKIE, path='/enrolment_api/contracts/external/', samesite='Strict')
    return result


@guarded(renew_session=True)
def external_confirm(request):
    if problem := method(request, 'POST'):
        return problem
    token = _external_token(request)
    data = body(request)
    with transaction.atomic(using=DB):
        contract, _invitation = invitations._verified_context(token, lock=True)
        services.confirm_section(contract.pk, data.get('section'), expected_revision=data.get('revision'))
    return response(_draft(Contract.objects.using(DB).get(pk=contract.pk), known_template_hash=data.get('knownTemplateHash')))


@guarded(renew_session=True)
def external_correction(request):
    if problem := method(request, 'POST'):
        return problem
    token = _external_token(request)
    data = body(request)
    with transaction.atomic(using=DB):
        contract, invitation = invitations._verified_context(token, lock=True)
        scope, _learner = _scope(contract)
        if 'corrections' in data:
            from .input_rules import INLINE_CORRECTIONS
            changes = data['corrections']
            if (set(data) != {'corrections','revision'} or not isinstance(changes,list) or
                    not 1 <= len(changes) <= len(INLINE_CORRECTIONS) or
                    any(not isinstance(item,dict) or set(item) != {'field','proposed','reason'}
                        or not isinstance(item['field'],str) or item['field'] not in INLINE_CORRECTIONS
                        or not isinstance(item['proposed'],str) or len(item['proposed'])>2000
                        or not isinstance(item['reason'],str) or len(item['reason'])>2000 for item in changes) or
                    len({item['field'] for item in changes}) != len(changes)):
                raise ValueError('Choose valid fields for this change request.')
            if contract.current_issue_id or contract.revision != data['revision']:
                raise ContractConflict('Contract draft changed; reload before requesting changes.')
            visible = {item['path'] for section in services._contract_layout(contract)
                       if section.get('visible',True) for item in section['fields'] if item['visible']}
            for item in changes:
                if item['field'] not in visible:
                    raise ContractConflict('This field is not available in the contract version.')
                definition = services.BY_PATH[item['field']]
                if definition.required and item['proposed'] in (None,''):
                    raise ValueError('Required information cannot be left blank.')
                _request_external_correction(contract,scope,invitation,item)
            contract = Contract.objects.using(DB).get(pk=contract.pk)
            return response(_draft(contract),201)
        row = _request_external_correction(contract,scope,invitation,data)
    return response(_correction(row, contract), 201)


def _request_external_correction(contract, scope, invitation, data):
    """Shared single/batched correction path; provenance and approvals are unchanged."""
    field = str(data.get('field') or '')
    if '.' not in field:
        raise ValueError('Choose a prefilled field.')
    target_kind, field_key = field.split('.', 1)
    if target_kind not in {'organisation', 'learner', 'representative', 'programme'}:
        raise ValueError('Choose a prefilled field.')
    # The caller holds the contract lock, serialising both single and batch
    # submissions. Approved-but-unapplied/stale requests still need resolution.
    if ContractCorrection.objects.using(DB).filter(contract=contract,
            target_kind=target_kind,field_key=field_key,
            status__in=['pending','approved','stale']).exists():
        raise ContractConflict('Changes to this information are already being reviewed.')
    source = ((contract.draft_source or {}).get('fields') or {}).get(field)
    if field == 'organisation.legal_entity':
        proposal = str(data.get('proposed') or '').strip()
        if not proposal or len(proposal) > 200:
            raise ValueError('Provide the proposed legal employer name.')
        target_id = str(scope.learner_id)
        original_value = contract.organisation_id
    elif not source:
        raise ContractConflict('The field has no prefilled source to correct.')
    elif target_kind == 'organisation':
        target_id = str(contract.organisation_id)
    elif target_kind in {'learner', 'programme'}:
        target_id = str(scope.learner_id)
    else:
        provenance = services.source_provenance(source)
        entity = provenance.get('source_entity')
        if entity == 'eligibility_application':
            target_id = f'application:{provenance.get("source_record_id")}'
        elif entity == 'organisation_contact':
            target_id = f'contact:{provenance.get("source_record_id")}'
        elif entity == 'organisation':
            target_id = f'organisation:{contract.organisation_id}'
        else:
            raise ContractConflict('Representative source needs staff review.')
    return services.request_correction(contract.pk, scope.pk, target_kind=target_kind,
        target_id=target_id, field_key=field_key, original_value=original_value if field == 'organisation.legal_entity' else source.get('value'),
        proposed_value=data.get('proposed'), reason=str(data.get('reason') or ''),
        requester_email=invitation.recipient_email)
