"""Frozen learner pricing from a finalised assessor decision or legacy approval."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from copy import deepcopy

from django.db import connections
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_protect

from learner_api.models import EnrolmentUser
from login.permissions import require_role

from .models import Assessment


def _money(value, *, positive=False):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError):
        raise ValueError('Enter valid GBP amounts for the total and each cost item.')
    if not amount.is_finite() or amount.as_tuple().exponent < -2 or amount < 0 or (positive and amount == 0):
        raise ValueError('Enter non-negative GBP amounts to two decimal places; the total and funding band must be positive.')
    return amount


def _quote(review, expected_status):
    marker = (review or {}).get('learnerPriceApproval') or {}
    quote = marker.get('pricingSnapshot') or {}
    if marker.get('status') != expected_status or not isinstance(quote, dict):
        return None
    report_source = marker.get('source') == 'finalised_rpl_report'
    if report_source:
        if (not marker.get('reportId') or not marker.get('reportVersion')
                or not marker.get('sourcePricingVersion') or not marker.get('approvedBy')
                or not marker.get('approvedAt') or marker.get('confirmedReduction') is None):
            return None
    elif (not marker.get('fundingYear') or not marker.get('fundingReviewReference')
            or not marker.get('employerAgreementReference') or not marker.get('approvedBy')
            or not marker.get('approvedAt')):
        return None
    plan = (review or {}).get('trainingPlanApproval') or {}
    if expected_status == 'approved' and marker.get('reportId') and (marker['reportId'] != plan.get('reportId')
                                  or marker.get('planHash') != plan.get('planHash')):
        return None
    try:
        amount = Decimal(str(marker['approvedTotal']))
        quoted = Decimal(str(quote['total_cost']))
        lines = [Decimal(str(quote['allocations'][key])) for key in (
            'kbc_training', 'distance_training', 'assessment', 'materials', 'epa')]
        epa = lines[-1]
        cap = Decimal(str(quote['funding_band_maximum']))
    except (KeyError, TypeError, InvalidOperation):
        return None
    if (not amount.is_finite() or amount <= 0 or amount != quoted or epa < 0
            or epa > amount or cap <= 0 or quote.get('currency') != 'GBP'
            or any(not line.is_finite() or line < 0 for line in lines)
            or sum(lines) != amount or quote.get('policy_version') != 1):
        return None
    if report_source:
        try:
            original = _money(marker['originalPrice'], positive=True)
            reduction = _money(marker['confirmedReduction'])
        except (KeyError, ValueError):
            return None
        try:
            master = _money(quote.get('master_total'), positive=True)
            base = _money(quote.get('base_cost'))
        except ValueError:
            return None
        if (original - reduction != amount or master != original
                or base + epa != amount
                or marker['sourcePricingVersion'] != quote.get('programme_updated_at')):
            return None
        percentages = quote.get('allocation_percentages') or {}
        if (set(percentages) != {'kbc_training', 'distance_training', 'assessment', 'materials'}
                or any(type(value) is not int or value < 0 for value in percentages.values())
                or sum(percentages.values()) != 100):
            return None
    # A cap is supplied for Admin review, not used here as an invented funding
    # formula. The recorded funding-year decision remains a separate gate.
    return quote


def approved_quote(review):
    return _quote(review, 'approved')


def reviewed_quote(review, report_id, report_revision):
    marker = (review or {}).get('learnerPriceApproval') or {}
    if marker.get('reportId') != report_id or marker.get('reportRevision') != report_revision:
        return None
    return _quote(review, 'reviewed')


def approve_finalised_report(report, actor):
    """Freeze the sole assessor-approved price in the existing review marker.

    Called in the report finalisation transaction after the plan has been
    applied. Historical approval markers are kept in history.
    """
    from .catalog_models import CatalogProgramme
    from .catalog_pricing import price_programme

    baseline = (report.source_snapshot.get('trainingPlan') or {}).get('pricing') or {}
    decision = (report.source_versions or {}).get('rplAssessment') or {}
    programme = CatalogProgramme.objects.select_for_update().get(pk=baseline['programmeId'])
    if (str(programme.pk) != str(baseline.get('programmeId'))
            or programme.updated_at.isoformat() != baseline.get('updatedAt')
            or str(programme.total_cost) != str(baseline.get('originalPrice'))
            or str(programme.epa_cost) != str(baseline.get('epaCost'))):
        raise ValueError('Programme Structure pricing changed. Refresh the report evidence and review it again.')
    original = _money(baseline['originalPrice'], positive=True)
    epa = _money(baseline['epaCost'])
    reducing = report.relevant_prior_learning and report.reduction_justified
    if reducing and decision.get('confirmedDiscount') is None:
        raise ValueError('Confirm the financial reduction in Programme cost adjustment before finalising.')
    reduction = _money(decision['confirmedDiscount']) if reducing else Decimal('0.00')
    if reduction > original - epa:
        raise ValueError('The confirmed reduction cannot exceed training cost excluding EPA.')
    total = original - reduction
    if reducing and _money(decision.get('adjustedPrice'), positive=True) != total:
        raise ValueError('The confirmed programme cost changed. Review the financial adjustment again.')
    quote = price_programme(programme, adjusted_total=total)
    if not quote.get('funding_band_maximum') or _money(quote['funding_band_maximum']) <= 0:
        raise ValueError('Set the Programme Structure funding band maximum before finalising this learner price.')
    if _money(quote['allocations']['epa']) != epa:
        raise ValueError('The approved EPA cost does not match Programme Structure.')
    row = Assessment.objects.select_for_update().get(learner_id=report.learner_id, learner_kind=report.learner_kind)
    review = row.review or {}
    plan = review.get('trainingPlanApproval') or {}
    if (plan.get('status') != 'approved' or plan.get('reportId') != report.pk or not plan.get('planHash')):
        raise ValueError('The approved Training Plan does not match this report.')
    previous = review.get('learnerPriceApproval') or {}
    marker = {'status': 'approved', 'source': 'finalised_rpl_report',
              'approvedTotal': quote['total_cost'], 'originalPrice': quote['master_total'],
              'confirmedReduction': format(reduction, '.2f'), 'pricingSnapshot': quote,
              'reportId': report.pk, 'reportVersion': report.report_version,
              'reportRevision': report.revision, 'planHash': plan['planHash'],
              'sourcePricingVersion': quote['programme_updated_at'],
              'sourceEvidenceHash': report.source_snapshot_hash,
              'approvedBy': actor, 'approvedAt': report.finalised_at.isoformat(),
              'history': [*(previous.get('history') or []),
                          *([deepcopy({k: v for k, v in previous.items() if k != 'history'})] if previous else [])]}
    row.review = {**review, 'learnerPriceApproval': marker}
    row.save(update_fields=['review'])
    seed_draft_tnp(report.learner_id, row.review, actor)
    return quote


def approved_tnp_amounts(review):
    """Whole-pound ILR TNP1/TNP2 amounts from the frozen approved quote."""
    quote = approved_quote(review)
    if not quote:
        return None
    try:
        training = _money(quote['base_cost'])
        epa = _money(quote['allocations']['epa'])
    except (KeyError, ValueError):
        return None
    if training + epa != _money(quote['total_cost'], positive=True):
        return None
    return {'1': int(training.quantize(Decimal('1'), rounding=ROUND_HALF_UP)),
            '2': int(epa.quantize(Decimal('1'), rounding=ROUND_HALF_UP))}


def seed_draft_tnp(learner_id, review, actor):
    """Add an approved price to untouched draft programme aims only.

    Staff-entered, confirmed and reported ILR prices are never overwritten.
    The funding return still requires the ordinary human review and reporting
    controls; this only seeds drafts from the approved assessor decision.
    """
    from .learner_ilr_models import IlrAimFinancialRecord, IlrLearnerEpisode, IlrLearnerEvent, IlrLearningDelivery

    if IlrLearnerEpisode._meta.db_table not in connections['default'].introspection.table_names():
        return 0  # The isolated lightweight suite and legacy installations have no ILR draft store.
    amounts = approved_tnp_amounts(review)
    quote = approved_quote(review)
    marker = (review or {}).get('learnerPriceApproval') or {}
    if not amounts or not quote:
        return 0
    seeded = 0
    episodes = IlrLearnerEpisode.objects.select_for_update().filter(
        learner_id=learner_id, status='draft', catalogue_programme_id=quote.get('programme_id'))
    for episode in episodes:
        aim = IlrLearningDelivery.objects.select_for_update().filter(episode=episode, aim_type='1').first()
        if (aim is None or not aim.start_date or aim.previously_reported or aim.reported_at
                or (aim.funding_model, aim.programme_type) != ('36', '25')
                or IlrAimFinancialRecord.objects.filter(aim=aim, financial_type='TNP').exists()):
            continue
        evidence = f"Approved Suitability and RPL report {marker.get('reportId')} version {marker.get('reportVersion')}; pricing {marker.get('sourcePricingVersion')}"
        for code, amount in amounts.items():
            IlrAimFinancialRecord.objects.create(
                aim=aim, financial_type='TNP', financial_code=code,
                record_date=aim.start_date, amount=amount, state='draft',
                source='rpl_approved_price', evidence=evidence,
                created_by=str(actor), updated_by=str(actor))
        aim.revision += 1
        aim.updated_by = str(actor)
        aim.save(update_fields=('revision', 'updated_by', 'updated_at'))
        episode.revision += 1
        episode.save(update_fields=('revision', 'updated_at'))
        IlrLearnerEvent.objects.create(
            episode=episode, aim_id=aim.pk, event_type='financial_seeded',
            episode_revision=episode.revision, aim_revision=aim.revision,
            actor=str(actor), reason='Approved learner-specific Suitability and RPL price',
            after={'reportId': marker.get('reportId'), 'amounts': amounts})
        seeded += 1
    return seeded


def price_state(review, draft=None):
    marker = (review or {}).get('learnerPriceApproval') or {}
    plan = (review or {}).get('trainingPlanApproval') or {}
    return {'approved': approved_quote(review) is not None, 'approval': marker,
            'reviewed': bool(draft and reviewed_quote(review, draft.pk, draft.revision)),
            'planApproved': plan.get('status') == 'approved',
            'reviewReady': bool(draft),
            'reportId': plan.get('reportId') or (draft.pk if draft else None),
            'reportRevision': draft.revision if draft else None,
            'planHash': plan.get('planHash')}


@require_role('admin')
@csrf_protect
def learner_price(request, kind, learner_id):
    """Read legacy and report-derived approvals; manual price writes are retired."""
    if kind != 'apprenticeship':
        return JsonResponse({'error': 'Learner pricing is for apprenticeships.'}, status=404)
    if request.method != 'GET':
        return JsonResponse({'error': 'The separate price approval form has been retired. Finalise the Suitability and RPL report instead.'}, status=405)
    if not EnrolmentUser.all_learners.using('default').filter(pk=learner_id).exists():
        return JsonResponse({'error': 'Learner not found.'}, status=404)
    row = Assessment.objects.using('default').filter(learner_id=learner_id, learner_kind=kind).first()
    from .programme_dates import reviewed_draft, preallocation_ready
    review = row.review if row else {}
    learner = EnrolmentUser.all_learners.using('default').get(pk=learner_id)
    draft = reviewed_draft(learner_id, kind)
    return JsonResponse(price_state(review, draft if preallocation_ready(learner, review, draft) else None))
