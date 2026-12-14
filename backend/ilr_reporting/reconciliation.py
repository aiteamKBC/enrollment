"""Evidence-led proposals for draft learner ILR records.

The existing signed plan and approved suitability report remain authoritative.
This module never writes to those stores or silently refreshes a learner aim.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import DatabaseError, connection, transaction

from programme_suitability.models import SuitabilityRplReport
from programme_suitability.learner_ilr_models import (
    IlrAimHoursRecord, IlrLearnerEpisode, IlrLearnerEvent, IlrLearningDelivery,
)

from .learner_repository import LearnerIlrError, _aim_record, aim_data
from .rules import validate_aim


def _whole(value):
    try:
        amount = Decimal(str(value))
        if amount.is_finite() and 0 <= amount <= 99999999:
            return int(amount.quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    except (InvalidOperation, TypeError, ValueError):
        pass
    return None


def _module_hours(rows, key):
    result = {}
    for row in rows or []:
        if not isinstance(row, dict) or not row.get('moduleId'):
            return {}
        try:
            amount = Decimal(str(row.get(key)))
        except (InvalidOperation, TypeError, ValueError):
            return {}
        if not amount.is_finite() or amount < 0:
            return {}
        result[str(row['moduleId'])] = amount
    return result


def _json_value(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return None
    return value


def _candidate(code, amount, source, source_id, revision, current, *, eligible=True, explanation=''):
    current_amount = current['amount'] if current else None
    current_state = current['state'] if current else None
    return {'kind': 'hours', 'type': 'HRS', 'code': code, 'proposed': amount,
            'current': current_amount, 'current_state': current_state,
            'source': source, 'source_id': str(source_id),
            'source_revision': str(revision),
            'status': ('review_required' if not eligible else
                       'missing' if current is None else 'unchanged' if current_amount == amount else
                       'protected' if current_state != 'draft' else 'discrepancy'),
            'explanation': explanation}


def _approved_rpl_hours(approval, report, reductions):
    """Return the approved HRS4 amount from the same evidence used by preview."""
    if not report or approval.get('status') != 'approved':
        return None
    field = report.get if isinstance(report, dict) else lambda name: getattr(report, name)
    application = (field('source_versions') or {}).get('planApplication') or {}
    if (approval.get('reportVersion') != field('report_version') or
            application.get('planHash') != approval.get('planHash')):
        return None
    reduction = sum(reductions, Decimal('0'))
    return _whole(reduction) if reduction > 0 else None


def _signed_documents(learner_id):
    """Read existing unmanaged document tables without installing their app in isolation.

    The table names and column names are fixed here; values are parameterised.
    Both reads use the already identity-checked default connection only.
    """
    with connection.cursor() as cursor:
        cursor.execute('SELECT to_regclass(%s), to_regclass(%s)',
                       ['enrolment."Written_Agreements"', 'enrolment."Training_Plan_Documents"'])
        available = cursor.fetchone()
        if not all(available):
            return None, None, False
        lock = ' FOR UPDATE' if connection.in_atomic_block else ''
        cursor.execute('SELECT id, "Costs", "Updated_at" FROM enrolment."Written_Agreements" '
                       'WHERE "Learner_kind" = %s AND "Learner_id" = %s '
                       'AND "Status" = %s AND "Fully_signed" = true '
                       'ORDER BY "Created_at" DESC LIMIT 1' + lock,
                       ['apprenticeship', learner_id, 'active'])
        agreement_row = cursor.fetchone()
        cursor.execute('SELECT id, "Otjh", "Learning_plan", "Updated_at" '
                       'FROM enrolment."Training_Plan_Documents" '
                       'WHERE "Learner_kind" = %s AND "Learner_id" = %s '
                       'AND "Status" = %s AND "Fully_signed" = true '
                       'ORDER BY "Created_at" DESC LIMIT 1' + lock,
                       ['apprenticeship', learner_id, 'active'])
        plan_row = cursor.fetchone()
    agreement = {'id': agreement_row[0], 'costs': _json_value(agreement_row[1]),
                 'updated_at': agreement_row[2]} if agreement_row else None
    plan = {'id': plan_row[0], 'otjh': _json_value(plan_row[1]),
            'learning_plan': _json_value(plan_row[2]),
            'updated_at': plan_row[3]} if plan_row else None
    return agreement, plan, True


def _source_candidates(episode, aim):
    """Read only the approved apprenticeship evidence on this connection."""
    issues = []
    if aim.aim_type != '1' or (aim.funding_model, aim.programme_type) != ('36', '25'):
        return [], ['Hours reconciliation applies to the FM36 standard programme aim.']
    current = {row.hours_code: {'amount': row.amount, 'state': row.state}
               for row in IlrAimHoursRecord.objects.filter(aim=aim, hours_type='HRS')}
    try:
        agreement, plan, available = _signed_documents(episode.learner_id)
    except DatabaseError:
        return [], ['Signed document store is unavailable; no values were proposed.']
    if not available:
        return [], ['Signed document tables are absent from this isolated baseline; no values were proposed.']
    # The agreement currently freezes catalogue pricing; that is not proof of
    # independently agreed learner-specific TNP values.
    if agreement:
        issues.append('A signed Written Agreement exists, but its catalogue-derived pricing needs individual price approval before TNP can be proposed.')
    else:
        issues.append('No active fully signed Written Agreement; TNP requires approved learner-specific price evidence.')
    if not plan:
        issues.append('No active fully signed Training Plan; HRS1 cannot be proposed.')
    try:
        # The current approval is stored in the existing Assessment review.
        from programme_suitability.models import Assessment
        assessment_query = Assessment.objects.filter(pk=episode.source_assessment_id,
            learner_id=episode.learner_id)
        if connection.in_atomic_block:
            assessment_query = assessment_query.select_for_update()
        review = (assessment_query.values_list('review', flat=True).first() or {})
        approval = review.get('trainingPlanApproval') or {}
        report_query = SuitabilityRplReport.objects.filter(pk=approval.get('reportId'),
            learner_id=episode.learner_id, learner_kind='apprenticeship',
            status=SuitabilityRplReport.STATUS_FINALISED)
        if connection.in_atomic_block:
            report_query = report_query.select_for_update()
        report = (report_query.first() if approval.get('status') == 'approved'
                  and approval.get('reportId') else None)
    except (DatabaseError, ValueError, TypeError):
        report = None
        approval = {}
    candidates = []
    application = (report.source_versions or {}).get('planApplication') or {} if report else {}
    if (report and approval.get('reportVersion') == report.report_version
            and application.get('planHash') == approval.get('planHash')):
        reduction_query = report.reductions.order_by('pk')
        if connection.in_atomic_block:
            reduction_query = reduction_query.select_for_update()
        reductions = list(reduction_query.values_list('reduced_hours', flat=True))
        amount = _approved_rpl_hours(approval, report, reductions)
        if amount is not None:
            candidates.append(_candidate('4', amount, 'approved_rpl_report', report.pk,
                f'{report.report_version}:{report.revision}:{report.source_snapshot_hash}:'
                f'{hashlib.sha256(json.dumps([str(value) for value in reductions]).encode()).hexdigest()}',
                current.get('4'),
                explanation='Approved prior-learning hours removed from the programme; rounded to a whole hour.'))
        if plan:
            planned = (plan['otjh'] or {}).get('plannedTotal') if isinstance(plan['otjh'], dict) else None
            amount = _whole(planned)
            if amount is not None:
                signed_modules = _module_hours(plan['learning_plan'], 'plannedOtjHours')
                applied_modules = _module_hours(application.get('plan'), 'hours')
                matched = bool(signed_modules) and signed_modules == applied_modules
                candidates.append(_candidate('1', amount, 'signed_training_plan', plan['id'],
                    plan['updated_at'].isoformat(), current.get('1'),
                    eligible=matched, explanation=('Fully signed plan matches the approved learner plan.' if matched
                    else 'Signed plan modules or hours differ from the approved plan; staff review required.')))
            else:
                issues.append('Signed Training Plan has no usable whole-hour OTJ total.')
    else:
        issues.append('No current applied, finalised RPL/plan approval; HRS1 and HRS4 require review.')
    issues.extend(('HRS3 needs actual delivered-hours evidence; no plan value is used.',
                   'PMR needs payment evidence and RIP is never inferred from RPL hours.'))
    for index, item in enumerate(candidates):
        if item['status'] not in {'missing', 'discrepancy'}:
            continue
        record = _aim_record(aim)
        record['hours_records'] = [row for row in record['hours_records']
            if not (row['type'] == 'HRS' and row['code'] == item['code'])]
        record['hours_records'].append({'type': 'HRS', 'code': item['code'], 'amount': item['proposed']})
        errors = [issue for issue in validate_aim(record, stage='draft')['issues']
                  if issue['severity'] == 'error' and issue['path'].startswith('hours_records')]
        if errors:
            candidates[index] = {**item, 'status': 'invalid',
                                 'explanation': errors[0]['message']}
    return candidates, issues


def _digest(candidates, issues, episode_revision, aim_revision):
    payload = {'candidates': candidates, 'issues': issues,
               'episode_revision': episode_revision, 'aim_revision': aim_revision}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=False).encode('utf-8')).hexdigest()


def preview(learner_id, episode_id, aim_id):
    episode = IlrLearnerEpisode.objects.filter(pk=episode_id, learner_id=learner_id).first()
    aim = IlrLearningDelivery.objects.filter(pk=aim_id, episode=episode).first() if episode else None
    if aim is None:
        raise LearnerIlrError('aim_not_found', 'Learner aim was not found', 404)
    candidates, issues = _source_candidates(episode, aim)
    if episode.status != 'draft' or aim.previously_reported or aim.reported_at:
        candidates = [{**row, 'status': 'protected'} for row in candidates]
    return {'episode_revision': episode.revision, 'aim_revision': aim.revision,
            'candidates': candidates, 'issues': issues,
            'review_hash': _digest(candidates, issues, episode.revision, aim.revision)}


@transaction.atomic(using='default')
def apply_selected(learner_id, episode_id, aim_id, *, expected_revision, review_hash,
                   codes, request_key, actor, reason):
    if not reason or not reason.strip():
        raise LearnerIlrError('reason_required', 'Record why these source suggestions were applied', 400)
    if not codes or set(codes) - {'1', '4'} or len(codes) != len(set(codes)):
        raise LearnerIlrError('invalid_selection', 'Select HRS1 and/or HRS4 only', 400)
    episode = IlrLearnerEpisode.objects.select_for_update().filter(pk=episode_id, learner_id=learner_id).first()
    aim = IlrLearningDelivery.objects.select_for_update().filter(pk=aim_id, episode=episode).first() if episode else None
    if aim is None:
        raise LearnerIlrError('aim_not_found', 'Learner aim was not found', 404)
    replay = IlrLearnerEvent.objects.filter(episode=episode, event_type='source_reconciled',
        after__request_key=str(request_key)).first()
    if replay:
        if replay.aim_id != aim.id or replay.after.get('codes') != sorted(codes):
            raise LearnerIlrError('idempotency_conflict', 'This request key belongs to another reconciliation')
        return {'aim': aim_data(aim), 'episode_revision': episode.revision, 'replayed': True}
    if episode.status != 'draft' or aim.previously_reported or aim.reported_at:
        raise LearnerIlrError('reported_aim', 'Reported aims need a controlled historical correction')
    if aim.revision != expected_revision:
        raise LearnerIlrError('revision_conflict', 'Aim revision changed; reload the proposals')
    reviewed = preview(learner_id, episode_id, aim_id)
    if reviewed['review_hash'] != review_hash:
        raise LearnerIlrError('source_changed', 'Source evidence or ILR values changed; review the new proposals')
    selected = [row for row in reviewed['candidates'] if row['code'] in codes]
    if len(selected) != len(codes) or any(row['status'] not in {'missing', 'discrepancy'} for row in selected):
        raise LearnerIlrError('selection_not_eligible', 'Only missing or draft values may be reconciled')
    proposed = _aim_record(aim)
    proposed['hours_records'] = [row for row in proposed['hours_records']
        if not (row['type'] == 'HRS' and row['code'] in codes)]
    proposed['hours_records'].extend({'type': 'HRS', 'code': row['code'], 'amount': row['proposed']}
                                      for row in selected)
    errors = [issue for issue in validate_aim(proposed, stage='draft')['issues']
              if issue['severity'] == 'error']
    if errors:
        raise LearnerIlrError('invalid_proposal', errors[0]['message'], 422)
    before = aim_data(aim)
    for item in selected:
        provenance = f"{item['source']} {item['source_id']} revision {item['source_revision']}"
        if item['status'] == 'missing':
            IlrAimHoursRecord.objects.create(aim=aim, hours_type='HRS', hours_code=item['code'],
                amount=item['proposed'], source=item['source'], evidence=provenance,
                created_by=actor, updated_by=actor)
        else:
            row = IlrAimHoursRecord.objects.select_for_update().get(aim=aim, hours_type='HRS',
                                                                      hours_code=item['code'])
            if row.state != 'draft':
                raise LearnerIlrError('protected_child', 'Confirmed hours records cannot be reconciled in place')
            row.amount = item['proposed']
            row.source = item['source']
            row.evidence = provenance
            row.revision += 1
            row.updated_by = actor
            row.save(update_fields=('amount', 'source', 'evidence', 'revision', 'updated_by', 'updated_at'))
    aim.revision += 1
    aim.updated_by = actor
    aim.save(update_fields=('revision', 'updated_by', 'updated_at'))
    episode.revision += 1
    episode.save(update_fields=('revision', 'updated_at'))
    after = aim_data(aim)
    IlrLearnerEvent.objects.create(episode=episode, aim_id=aim.pk, event_type='source_reconciled',
        episode_revision=episode.revision, aim_revision=aim.revision, actor=actor, reason=reason.strip(),
        before=before, after={'aim': after, 'request_key': str(request_key), 'codes': sorted(codes),
                              'sources': selected, 'review_hash': review_hash})
    return {'aim': after, 'episode_revision': episode.revision, 'replayed': False}
