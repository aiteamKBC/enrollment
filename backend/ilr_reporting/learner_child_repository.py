"""Transactional learner aim child edits. No implicit approved-value import."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction

from programme_suitability.learner_ilr_models import (
    IlrAimFam, IlrAimFinancialRecord, IlrAimHoursRecord, IlrAimProviderMonitoring,
    IlrLearnerEpisode, IlrLearnerEvent, IlrLearningDelivery,
)

from .catalogue import code_status
from .learner_repository import LearnerIlrError, _aim_record, aim_data
from .rules import validate_aim


MODELS = {'financial': IlrAimFinancialRecord, 'hours': IlrAimHoursRecord,
          'fam': IlrAimFam, 'provider_monitoring': IlrAimProviderMonitoring}
FIELDS = {
    'financial': frozenset(('type', 'code', 'date', 'amount', 'evidence')),
    'hours': frozenset(('type', 'code', 'amount', 'evidence')),
    'fam': frozenset(('type', 'code', 'date_from', 'date_to', 'evidence')),
    'provider_monitoring': frozenset(('occurrence', 'value', 'evidence')),
}


def _fail(code, message, status=422):
    raise LearnerIlrError(code, message, status)


def _whole(value, field):
    try:
        decimal = Decimal(str(value))
        if not decimal.is_finite() or decimal != decimal.to_integral_value() or not 0 <= decimal <= 99999999:
            raise InvalidOperation
        return int(decimal)
    except (InvalidOperation, TypeError, ValueError):
        _fail('invalid_amount', f'{field} must be a non-negative whole number no greater than 99999999')


def _date(value, field, required=False):
    if value in (None, ''):
        if required:
            _fail('required_date', f'{field} is required')
        return None
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        _fail('invalid_date', f'{field} must be a YYYY-MM-DD date')


def _context(aim):
    return {'year': aim.episode.collection_year, 'start_date': aim.start_date.isoformat() if aim.start_date else None,
            'funding_model': aim.funding_model, 'programme_type': aim.programme_type,
            'aim_type': aim.aim_type, 'completion_status': aim.completion_status or None}


def _code(domain, code, aim, **extra):
    status = code_status(domain, code, **_context(aim), **extra)
    if status is None or not status['selectable']:
        _fail('invalid_code', f'{domain} {code} does not apply to this aim and date')


def _prepared(kind, fields, aim):
    if not isinstance(fields, dict) or not fields or set(fields) - FIELDS[kind]:
        _fail('invalid_payload', 'Supply only supported child-record fields', 400)
    evidence = fields.get('evidence', '')
    if not isinstance(evidence, str) or len(evidence) > 4000:
        _fail('invalid_evidence', 'Evidence must be text of at most 4000 characters', 400)
    entry = getattr(aim.episode, 'source_placement', {}).get('administrative_entry')
    values = {'evidence': evidence.strip()}
    if kind == 'financial':
        financial_type, code = str(fields.get('type') or ''), str(fields.get('code') or '')
        _code('financial_type', financial_type, aim)
        _code('financial_code', code, aim, financial_type=financial_type)
        values.update(financial_type=financial_type, financial_code=code,
                      record_date=_date(fields.get('date'), 'Financial record date', not entry),
                      amount=None if entry and fields.get('amount') in ('', None) else _whole(fields.get('amount'), 'Financial amount'))
        if aim.aim_type != '1' or (aim.funding_model, aim.programme_type) != ('36', '25'):
            _fail('not_applicable', 'Financial records belong on the FM36 standard programme aim')
        if financial_type == 'RIP' and values['amount'] is not None and not 5 <= values['amount'] <= 18000:
            _fail('invalid_rip', 'RIP1 must be between £5 and £18,000')
        if not entry and not evidence.strip():
            if financial_type == 'PMR':
                _fail('payment_evidence_required', 'A payment record needs receipt or transaction evidence')
            if financial_type == 'RIP':
                _fail('price_reduction_evidence_required', 'RIP1 needs an approved learner-specific price reduction decision')
            _fail('negotiated_price_evidence_required', 'TNP needs an approved learner-specific negotiated price decision')
    elif kind == 'hours':
        hours_type, code = str(fields.get('type') or ''), str(fields.get('code') or '')
        _code('hours_type', hours_type, aim)
        _code('hours_code', code, aim, hours_type=hours_type)
        if hours_type != 'HRS' or code not in {'1', '3', '4'}:
            _fail('not_applicable', 'This phase supports HRS1, HRS3 and HRS4 on funded standards')
        if aim.aim_type != '1' or (aim.funding_model, aim.programme_type) != ('36', '25'):
            _fail('not_applicable', 'Apprenticeship hours belong on the programme aim')
        if code == '3' and not entry and not evidence.strip():
            _fail('actual_hours_evidence_required', 'HRS3 needs actual delivered-hours evidence and practical-period completion context')
        values.update(hours_type=hours_type, hours_code=code,
                      amount=None if entry and fields.get('amount') in ('', None) else _whole(fields.get('amount'), 'Hours amount'))
    elif kind == 'fam':
        fam_type, code = str(fields.get('type') or ''), str(fields.get('code') or '')
        if fam_type not in {'SOF', 'ACT', 'RES', 'EEF', 'LSF', 'LDM'}:
            _fail('not_applicable', 'This FAM type is outside the Phase 3B operational scope')
        _code('fam_type', fam_type, aim)
        _code('fam_code', code, aim, fam_type=fam_type)
        if fam_type == 'ACT' and not (aim.aim_type == '1' or aim.english_maths_component):
            _fail('not_applicable', 'ACT applies to the programme aim or an English/maths component')
        date_from = _date(fields.get('date_from'), 'Date from', not entry and fam_type in {'ACT', 'LSF'})
        date_to = _date(fields.get('date_to'), 'Date to', not entry and fam_type == 'LSF')
        if date_from and date_to and date_to < date_from:
            _fail('date_order', 'Date to cannot precede date from')
        values.update(fam_type=fam_type, fam_code=code, date_from=date_from, date_to=date_to)
    else:
        occurrence = str(fields.get('occurrence') or '')
        _code('provider_monitoring_occurrence', occurrence, aim)
        value = fields.get('value')
        if not isinstance(value, str) or (not entry and not value.strip()) or len(value) > 20:
            _fail('invalid_value', 'Provider monitoring must contain 1–20 characters')
        values.update(occurrence=occurrence, value=value.strip())
    return values


def _validated_record(aim, kind, record_id, values, operation):
    record = _aim_record(aim)
    field = {'financial': 'financial_records', 'hours': 'hours_records', 'fam': 'fam_records'}.get(kind)
    if field:
        rows = [dict(row) for row in record[field] if str(row.get('id')) != str(record_id)]
        if operation != 'delete':
            if kind == 'financial':
                rows.append({'type': values['financial_type'], 'code': values['financial_code'],
                             'date': values['record_date'].isoformat(), 'amount': values['amount']})
            elif kind == 'hours':
                rows.append({'type': values['hours_type'], 'code': values['hours_code'], 'amount': values['amount']})
            else:
                rows.append({'type': values['fam_type'], 'code': values['fam_code'],
                             'date_from': values['date_from'].isoformat() if values['date_from'] else None,
                             'date_to': values['date_to'].isoformat() if values['date_to'] else None})
        record[field] = rows
    result = validate_aim(record, stage='draft')
    errors = [item for item in result['issues'] if item['severity'] == 'error']
    if errors:
        _fail('invalid_child', errors[0]['message'])
    return result


@transaction.atomic(using='default')
def mutate_child(learner_id: int, episode_id: uuid.UUID, aim_id: uuid.UUID, kind: str, *,
                 operation: str, fields: dict | None, record_id: uuid.UUID | None,
                 expected_revision: int, actor: str, reason: str) -> dict:
    if kind not in MODELS or operation not in {'add', 'edit', 'delete'}:
        _fail('invalid_route', 'Unknown child-record operation', 404)
    if not reason or not reason.strip():
        _fail('reason_required', 'A change reason is required', 400)
    episode = IlrLearnerEpisode.objects.select_for_update().filter(pk=episode_id, learner_id=learner_id).first()
    if episode is None:
        _fail('episode_not_found', 'Learner ILR episode was not found', 404)
    aim = IlrLearningDelivery.objects.select_for_update().filter(pk=aim_id, episode=episode).first()
    if aim is None:
        _fail('aim_not_found', 'Learning aim was not found', 404)
    if episode.status != 'draft' or aim.previously_reported or aim.reported_at:
        _fail('reported_aim', 'Reported ILR history needs a controlled audited correction')
    if aim.revision != expected_revision:
        _fail('revision_conflict', 'Aim revision changed; reload before editing', 409)
    model = MODELS[kind]
    row = model.objects.select_for_update().filter(pk=record_id, aim=aim).first() if record_id else None
    if operation != 'add' and row is None:
        _fail('child_not_found', 'Child record was not found on this aim', 404)
    if operation == 'add' and record_id is not None:
        _fail('invalid_payload', 'New records must not have an ID', 400)
    if row and row.state not in {'draft', 'proposed'}:
        _fail('protected_child', 'Confirmed and reported child records are read-only')
    before = aim_data(aim)
    values = {} if operation == 'delete' else _prepared(kind, fields, aim)
    if not episode.source_placement.get('administrative_entry'):
        _validated_record(aim, kind, record_id, values, operation)
    if operation == 'delete':
        if row.source in {'approved_programme', 'approved_training_plan',
                          'approved_learner_price', 'finalised_rpl_report', 'rpl_approved_price'}:
            key = (f'fam:{row.fam_type}' if kind == 'fam' else
                   f'hours:{row.hours_type}{row.hours_code}' if kind == 'hours' else
                   f'financial:{row.financial_type}{row.financial_code}' if kind == 'financial' else '')
            if key:
                provenance = aim.field_provenance or {}
                aim.field_provenance = {**provenance, 'approved_sync_suppressed':
                    sorted(set(provenance.get('approved_sync_suppressed', [])) | {key})}
        row.delete()
    elif operation == 'add':
        row = model.objects.create(aim=aim, created_by=actor, updated_by=actor, **values) if kind != 'fam' else model.objects.create(aim=aim, source='staff_entry', **values)
    else:
        for field, value in values.items():
            setattr(row, field, value)
        row.source = 'staff_correction'
        if kind != 'fam':
            row.updated_by = actor
        row.revision += 1
        row.save()
    aim.revision += 1
    aim.updated_by = actor
    aim.save(update_fields=('field_provenance', 'revision', 'updated_by', 'updated_at'))
    episode.revision += 1
    episode.save(update_fields=('revision', 'updated_at'))
    after = aim_data(aim)
    IlrLearnerEvent.objects.create(episode=episode, aim_id=aim.id,
                                   event_type=f'{kind}_{operation}', episode_revision=episode.revision,
                                   aim_revision=aim.revision, actor=actor, reason=reason.strip(),
                                   before=before, after=after)
    return {'aim': after, 'episode_revision': episode.revision}
