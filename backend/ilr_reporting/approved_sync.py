"""Populate editable ILR drafts from one applied, finalised learner decision.

This is a draft projection. It does not confirm actual commencement, create a
reporting revision, or alter any previously reported learning delivery.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import connections, transaction
from django.utils import timezone

from learner_api.models import EnrolmentUser, Organisation
from enrolment_api.eligibility_link import verified_application
from enrolment_api.postcode_lookup import formatted, is_valid
from programme_suitability.learner_ilr_models import (
    IlrAimFam, IlrAimFinancialRecord, IlrAimHoursRecord, IlrLearnerEpisode,
    IlrLearnerEvent, IlrLearningDelivery,
)
from programme_suitability.models import Assessment, SuitabilityRplReport
from programme_suitability.programme_dates import current as current_dates
from programme_suitability.learner_price import approved_quote

from .programme_settings import assessment_code, standard_code
from .template_repository import select_effective_version
from .template_rules import publication_snapshot


def _amount(value):
    try:
        number = Decimal(str(value))
        return int(number.quantize(Decimal('1'), rounding=ROUND_HALF_UP)) if number.is_finite() and number >= 0 else None
    except (InvalidOperation, TypeError, ValueError):
        return None


def _collection_year(start):
    first = start.year if start.month >= 8 else start.year - 1
    return f'{first}-{(first + 1) % 100:02d}'


def _approved_dates(state):
    """The legacy approved endDate is the practical end, never the EPA end."""
    try:
        start = date.fromisoformat(state['startDate'])
        end = date.fromisoformat(state.get('practicalTrainingEndDate') or state['endDate'])
    except (KeyError, TypeError, ValueError):
        return None
    return (start, end) if end > start else None


def _delivery_location(learner):
    """Choose a physical workplace default without inferring remote delivery."""
    learner_id = getattr(learner, 'pk', None)
    application = verified_application(learner_id) if learner_id is not None else None
    if application:
        arrangement = application.get('workplace_arrangement')
        if arrangement in {'different', 'same'}:
            postcode = application.get('main_workplace_postcode') or (
                application.get('employer_postcode') if arrangement == 'same' else None)
            if postcode and is_valid(postcode):
                return {'postcode': formatted(postcode), 'source': 'verified_workplace',
                        'reference_id': str(application['id'])}
        if arrangement != 'same':
            return None  # A different or mixed location must not fall back to the registered office.
    organisation_id = getattr(learner, 'organisation_id', None)
    organisation = Organisation.objects.filter(pk=organisation_id).first() if organisation_id else None
    postcode = getattr(organisation, 'post_code', None)
    if postcode and is_valid(postcode):
        return {'postcode': formatted(postcode), 'source': 'employer_organisation',
                'reference_id': str(organisation.pk)}
    return None


def _approved_sources(learner_id):
    assessment = Assessment.objects.filter(learner_id=learner_id, learner_kind='apprenticeship').first()
    learner = EnrolmentUser.all_learners.using('default').filter(pk=learner_id).first()
    if assessment is None or learner is None:
        return None
    review = assessment.review or {}
    plan = review.get('trainingPlanApproval') or {}
    price = review.get('learnerPriceApproval') or {}
    report = SuitabilityRplReport.objects.filter(
        pk=plan.get('reportId'), learner_id=learner_id, learner_kind='apprenticeship',
        status=SuitabilityRplReport.STATUS_FINALISED,
    ).first() if plan.get('status') == 'approved' and plan.get('reportId') else None
    if report is None or plan.get('reportVersion') != report.report_version:
        return None
    application = (report.source_versions or {}).get('planApplication') or {}
    if not plan.get('planHash') or application.get('planHash') != plan['planHash']:
        return None
    dates = current_dates(learner, review)
    quote = approved_quote(review)
    approved_dates = _approved_dates(dates) if dates['confirmed'] else None
    if (not dates['confirmed'] or not quote or price.get('reportId') != report.pk
            or price.get('reportVersion') != report.report_version
            or price.get('reportRevision') != report.revision
            or price.get('planHash') != plan['planHash'] or approved_dates is None):
        return None
    rpl = (report.source_versions or {}).get('rplAssessment') or {}
    reduction = sum((row.reduced_hours for row in report.reductions.all()), Decimal('0'))
    try:
        projected = Decimal(str(rpl['projectedDeliveryHours']))
        approved_reduction = Decimal(str(rpl['reductionHours']))
        price_reduction = Decimal(str(price['confirmedReduction']))
        if (not projected.is_finite() or projected <= 0
                or projected != Decimal(str(application['assignedHours']))
                or not approved_reduction.is_finite() or approved_reduction != reduction
                or not price_reduction.is_finite()
                or price_reduction != Decimal(str(rpl['confirmedDiscount']))
                or Decimal(str(quote['base_cost'])) + Decimal(str(quote['allocations']['epa']))
                   != Decimal(str(quote['total_cost']))):
            return None
    except (KeyError, InvalidOperation, TypeError, ValueError):
        return None
    return {
        'report': report, 'start': approved_dates[0], 'end': approved_dates[1],
        'delivery_location': _delivery_location(learner),
        'programme_id': str(quote['programme_id']),
        'hours': {'1': _amount(projected), '4': _amount(reduction) if reduction > 0 else None},
        'financial': {'TNP1': _amount(quote['base_cost']),
                      'TNP2': _amount(quote['allocations']['epa']),
                      'RIP1': _amount(price_reduction) if price_reduction > 0 else None},
    }


def _suppressed(aim, kind, key):
    return f'{kind}:{key}' in (aim.field_provenance or {}).get('approved_sync_suppressed', [])


def _set_aim_field(aim, field, value, source, report):
    provenance = aim.field_provenance or {}
    previous = provenance.get(field) if isinstance(provenance.get(field), dict) else {}
    if previous.get('source') in {'staff_correction', 'staff_entry', 'staff_confirmed',
                                  'staff_confirmed_episode_start'}:
        return False
    current = getattr(aim, field)
    if (current is not None and current != '' and current != value
            and previous.get('source') != source):
        return False
    if current == value:
        return False
    setattr(aim, field, value)
    aim.field_provenance = {**provenance, field: {
        'source': source, 'report_id': report.pk, 'report_revision': report.revision,
        'value': value.isoformat() if isinstance(value, date) else str(value),
    }}
    return True


def _sync_aim(aim, sources, actor):
    report = sources['report']
    changes = []
    for field, value in (('start_date', sources['start']), ('planned_end_date', sources['end'])):
        if _set_aim_field(aim, field, value, 'approved_programme_dates', report):
            changes.append(field)
    location = sources.get('delivery_location')
    postcode_source = (aim.field_provenance or {}).get('delivery_postcode') or {}
    if (location and not str(aim.delivery_postcode or '').strip()
            and postcode_source.get('source') not in {'staff_correction', 'staff_entry',
                                                     'staff_confirmed'}):
        aim.delivery_postcode = location['postcode']
        aim.field_provenance = {**(aim.field_provenance or {}), 'delivery_postcode': {
            'source': location['source'], 'reference_id': location['reference_id'],
            'value': location['postcode']}}
        changes.append('delivery_postcode')
    programme = aim.episode.catalogue_programme
    standard = standard_code(programme)
    if standard and _set_aim_field(aim, 'standard_code', standard, 'approved_programme', report):
        changes.append('standard_code')
    if aim.aim_type == '1':
        organisation = assessment_code(programme)
        if organisation and _set_aim_field(aim, 'assessment_organisation', organisation, 'approved_programme', report):
            changes.append('assessment_organisation')
    if changes:
        aim.revision += 1
        aim.updated_by = actor
        aim.save(update_fields=(*changes, 'field_provenance', 'revision', 'updated_by', 'updated_at'))
    return changes


def _sync_act(aim, sources):
    if aim.aim_type != '1' or _suppressed(aim, 'fam', 'ACT'):
        return False
    existing = list(IlrAimFam.objects.filter(aim=aim, fam_type='ACT'))
    if existing:
        if (len(existing) == 1 and existing[0].source == 'approved_programme'
                and existing[0].state == 'proposed'
                and existing[0].fam_code == '1' and existing[0].date_from != sources['start']):
            existing[0].date_from = sources['start']
            existing[0].revision += 1
            existing[0].save(update_fields=('date_from', 'revision', 'updated_at'))
            return True
        return False  # An existing arrangement, including a staff correction, is authoritative here.
    start = sources['start']
    year = _collection_year(start)
    version = select_effective_version(aim.episode.catalogue_programme_id, year, start)
    if version is None:
        return False
    try:
        snapshot, digest = publication_snapshot(version.snapshot)
    except (ValueError, KeyError, TypeError):
        return False
    if digest != version.snapshot_sha256:
        return False
    defaults = (snapshot.get('programme_aim') or {}).get('fam_defaults') or []
    if not any(row.get('type') == 'ACT' and row.get('code') == '1' for row in defaults):
        return False
    IlrAimFam.objects.create(aim=aim, fam_type='ACT', fam_code='1', date_from=start,
                             source='approved_programme', evidence=f'Published template {version.pk}; approved report {sources["report"].pk}')
    return True


def approved_source_conflicts(learner_id, year):
    """Expose authoritative ACT differences for an Admin to review, without rewriting them."""
    sources = _approved_sources(learner_id)
    if sources is None or _collection_year(sources['start']) != year:
        return []
    conflicts = []
    for aim in IlrLearningDelivery.objects.filter(
            episode__learner_id=learner_id, episode__status='draft',
            episode__collection_year=year, aim_type='1'):
        rows = list(IlrAimFam.objects.filter(aim=aim, fam_type='ACT'))
        if rows and (len(rows) != 1 or rows[0].fam_code != '1'
                     or rows[0].date_from != sources['start']):
            conflicts.append('Existing ACT arrangement differs from approved programme start or agreement; review the programme aim.')
    return conflicts


def _sync_children(aim, sources, actor):
    if aim.aim_type != '1':
        return []
    changed = []
    if _sync_act(aim, sources):
        changed.append('ACT1')
    report = sources['report']
    for code, amount in sources['hours'].items():
        if amount is None or _suppressed(aim, 'hours', f'HRS{code}'):
            continue
        rows = list(IlrAimHoursRecord.objects.filter(aim=aim, hours_type='HRS', hours_code=code))
        if rows:
            row = rows[0]
            expected_source = 'approved_training_plan' if code == '1' else 'finalised_rpl_report'
            if (len(rows) == 1 and row.state == 'draft' and row.source == expected_source
                    and row.amount != amount):
                row.amount = amount
                row.revision += 1
                row.updated_by = actor
                row.save(update_fields=('amount', 'revision', 'updated_by', 'updated_at'))
                changed.append(f'HRS{code}')
            continue
        IlrAimHoursRecord.objects.create(
            aim=aim, hours_type='HRS', hours_code=code, amount=amount,
            source='approved_training_plan' if code == '1' else 'finalised_rpl_report',
            evidence=f'Finalised report {report.pk} version {report.report_version} revision {report.revision}',
            created_by=actor, updated_by=actor,
        )
        changed.append(f'HRS{code}')
    for key, amount in sources['financial'].items():
        if amount is None or _suppressed(aim, 'financial', key):
            continue
        kind, code = key[:3], key[3:]
        rows = list(IlrAimFinancialRecord.objects.filter(aim=aim, financial_type=kind, financial_code=code))
        if rows:
            row = rows[0]
            expected_source = 'approved_learner_price' if kind == 'TNP' else 'finalised_rpl_report'
            if (len(rows) == 1 and row.state == 'draft' and row.source == expected_source
                    and (row.amount != amount or row.record_date != sources['start'])):
                row.amount = amount
                row.record_date = sources['start']
                row.revision += 1
                row.updated_by = actor
                row.save(update_fields=('amount', 'record_date', 'revision', 'updated_by', 'updated_at'))
                changed.append(key)
            continue
        IlrAimFinancialRecord.objects.create(
            aim=aim, financial_type=kind, financial_code=code, record_date=sources['start'],
            amount=amount, source='approved_learner_price' if kind == 'TNP' else 'finalised_rpl_report',
            evidence=f'Finalised report {report.pk} version {report.report_version} revision {report.revision}',
            created_by=actor, updated_by=actor,
        )
        changed.append(key)
    if changed:
        aim.revision += 1
        aim.updated_by = actor
        aim.save(update_fields=('revision', 'updated_by', 'updated_at'))
    return changed


@transaction.atomic(using='default')
def sync_approved_draft(learner_id, actor):
    """Seed only missing, editable draft values; return the changed aim IDs."""
    if IlrLearnerEpisode._meta.db_table not in connections['default'].introspection.table_names():
        return []
    sources = _approved_sources(learner_id)
    if sources is None:
        return []
    episodes = list(IlrLearnerEpisode.objects.select_for_update().filter(
        learner_id=learner_id, status='draft', catalogue_programme_id=sources['programme_id'],
        collection_year=_collection_year(sources['start'])))
    changed = []
    for episode in episodes:
        # An episode with a different confirmed commencement needs an explicit review.
        if episode.learning_start_date and episode.learning_start_date != sources['start']:
            continue
        aims = list(IlrLearningDelivery.objects.select_for_update().filter(episode=episode).order_by('aim_seq_number'))
        if not aims or any(aim.previously_reported or aim.reported_at for aim in aims):
            continue
        if len([aim for aim in aims if aim.aim_type == '1']) != 1:
            continue
        episode_changed = False
        for aim in aims:
            fields = _sync_aim(aim, sources, actor)
            children = _sync_children(aim, sources, actor)
            if fields or children:
                episode_changed = True
                changed.append(str(aim.pk))
                episode.revision += 1
                IlrLearnerEvent.objects.create(
                    episode=episode, aim_id=aim.pk, event_type='approved_source_synced',
                    episode_revision=episode.revision, aim_revision=aim.revision,
                    actor=str(actor), reason='Approved finalised Suitability and RPL sources',
                    after={'report_id': sources['report'].pk, 'report_revision': sources['report'].revision,
                           'fields': fields, 'records': children, 'at': timezone.now().isoformat()},
                )
        if episode_changed:
            episode.save(update_fields=('revision', 'updated_at'))
    return changed
