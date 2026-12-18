"""Explicit Admin confirmation of the learner's programme dates.

The first-session event is only a proposal. Existing date columns remain the
document and ILR sources; this marker records who confirmed their exact values.
"""
import json
from datetime import date
from zoneinfo import ZoneInfo

from django.db import DatabaseError, transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_protect

from learner_api.models import EnrolmentUser
from login.permissions import require_role

from .catalog_models import CatalogCohort
from .duration import DurationError, calculate_dates
from .models import Assessment, ExternalFirstSessionBooking, SuitabilityRplReport


KEY = 'programmeDatesApproval'


def external_booking_status(learner_id):
    booking = ExternalFirstSessionBooking.objects.using('default').select_related('staff').filter(learner_id=learner_id).first()
    if booking is None:
        return {'externalBookingStatus': 'not-booked', 'provisionalStartDate': None, 'externalBooking': None}
    from learner_api.external_first_session import _public_state
    state = _public_state(booking)
    return {'externalBookingStatus': booking.status,
            'provisionalStartDate': state['provisionalStartDate'],
            'externalBooking': {**state, 'skillsCoach': booking.staff.username}}


def current(learner, review):
    marker = (review or {}).get(KEY) or {}
    start = str(learner.learner_start_date or '').strip()
    end = str(learner.learner_end_date or '').strip()
    practical = str(learner.practical_period_end_date or '').strip()
    apprenticeship = str(learner.apprenticeship_end_date or '').strip()
    confirmed = (marker.get('status') == 'approved' and marker.get('startDate') == start
                 and marker.get('endDate') == end
                 and (not marker.get('practicalTrainingEndDate') or marker['practicalTrainingEndDate'] == practical)
                 and (not marker.get('apprenticeshipEndDate') or marker['apprenticeshipEndDate'] == apprenticeship))
    return {'startDate': start, 'endDate': end,
            'practicalTrainingEndDate': practical if confirmed else '',
            'apprenticeshipEndDate': apprenticeship if confirmed else '', 'approval': marker,
            'confirmed': bool(confirmed),
            'planApproved': ((review or {}).get('trainingPlanApproval') or {}).get('status') == 'approved'}


def preview_for_report(report, start_date, *, reductions=None, selections=None, using='default'):
    """Read-only projection shared by the header and the finalisation transaction."""
    plan = (report.source_snapshot or {}).get('trainingPlan') or {}
    home_id = (plan.get('homeCohort') or {}).get('id')
    cohort = CatalogCohort.objects.using(using).filter(pk=home_id, archived_at__isnull=True).first() if home_id else None
    if cohort is None:
        raise DurationError('The frozen Home Cohort is unavailable.')
    if reductions is None:
        reductions = list(report.reductions.using(using).values('module_id', 'reduced_hours'))
        reductions = [{'moduleId': row['module_id'], 'reducedHours': row['reduced_hours']} for row in reductions]
    if selections is None:
        selections = ((report.source_versions or {}).get('rplAssessment') or {}).get('deliverySelections') or []
    from .rpl_review import calculate
    assessment = calculate(report.source_snapshot, reductions, selections)
    from enrolment_api.document_templates.learner_sources import employment_details, working_hours_per_week
    learner = EnrolmentUser.all_learners.using(using).filter(pk=report.learner_id).first()
    weekly_hours = working_hours_per_week(employment_details(learner)) if learner is not None else None
    return calculate_dates(plan, cohort, start_date=start_date, reductions=reductions,
                           selections=selections, projected_hours=assessment['projectedDeliveryHours'],
                           weekly_hours=weekly_hours)


def confirm_during_finalisation(report, learner, decision, actor, *, using='default'):
    """Approve and mirror all three date meanings inside the report transaction."""
    if not isinstance(decision, dict):
        raise DurationError('Select and confirm the official Start Date before finalising.')
    selected = str(decision.get('startDate') or '').strip()
    source = decision.get('source')
    if source not in {'verified_booking', 'admin_selected'}:
        raise DurationError('Choose the verified booking date or another Official Start Date.')
    if source == 'verified_booking':
        booking = ExternalFirstSessionBooking.objects.using(using).select_for_update().filter(
            learner_id=learner.pk, status='confirmed').first()
        if not booking or not booking.appointment_id or not booking.start_at:
            raise DurationError('The First Learning Session booking is not verified. Choose another Start Date or check booking status.')
        booked_day = booking.start_at.astimezone(ZoneInfo('Europe/London')).date().isoformat()
        if selected != booked_day or decision.get('bookingAppointmentId') != booking.appointment_id:
            raise DurationError('The verified booking changed. Reload its date before finalising.')
    projected = preview_for_report(report, selected, using=using)
    row = Assessment.objects.using(using).select_for_update().get(
        learner_id=learner.pk, learner_kind='apprenticeship')
    previous = (row.review or {}).get(KEY) or {}
    if previous.get('status') == 'approved' and (
            previous.get('startDate') != selected or previous.get('endDate') != projected['practicalTrainingEndDate']):
        raise DurationError('Previously approved programme dates differ. Review the existing approval and documents before amending them.')
    for field, value in (('learner_start_date', selected),
                         ('learner_end_date', projected['practicalTrainingEndDate'])):
        recorded = str(getattr(learner, field) or '').strip()
        if recorded and recorded != value and not previous.get('status') == 'approved':
            raise DurationError('Existing learner-specific dates differ. Review their source before replacing them through report finalisation.')
    learner.learner_start_date = selected
    learner.learner_end_date = projected['practicalTrainingEndDate']
    learner.practical_period_end_date = projected['practicalTrainingEndDate']
    learner.apprenticeship_end_date = projected['apprenticeshipEndDate']
    learner.save(using=using, update_fields=['learner_start_date', 'learner_end_date',
                                            'practical_period_end_date', 'apprenticeship_end_date'])
    from learner_api.models import LearnerProfile
    LearnerProfile.objects.using(using).filter(enrolment_id=learner.pk).update(
        learner_start_date=selected, learner_end_date=projected['practicalTrainingEndDate'])
    marker = {'status': 'approved', 'startDate': selected,
              'endDate': projected['practicalTrainingEndDate'],
              'practicalTrainingEndDate': projected['practicalTrainingEndDate'],
              'apprenticeshipEndDate': projected['apprenticeshipEndDate'],
              'startSource': source, 'bookingAppointmentId': decision.get('bookingAppointmentId') if source == 'verified_booking' else None,
              'calculation': projected,
              'approvedBy': actor, 'approvedAt': timezone.now().isoformat(),
              'history': [*(previous.get('history') or []),
                          *([{key: value for key, value in previous.items() if key != 'history'}] if previous else [])]}
    row.review = {**(row.review or {}), KEY: marker}
    row.save(using=using, update_fields=['review'])
    report.source_versions = {**(report.source_versions or {}), 'programmeDates': marker}
    report.save(using=using, update_fields=['source_versions'])
    return projected


def reviewed_draft(learner_id, kind):
    drafts = list(SuitabilityRplReport.objects.using('default').filter(
        learner_id=learner_id, learner_kind=kind,
        status=SuitabilityRplReport.STATUS_DRAFT).order_by('-updated_at')[:2])
    if len(drafts) != 1:
        return None
    report = drafts[0]
    return report if (report.suitability_outcome == SuitabilityRplReport.SUITABILITY_SUITABLE
                      and report.suitability_reviewed_at and report.rpl_reviewed_at) else None


def preallocation_ready(learner, review, draft):
    return bool(draft and str(learner.onboarding_status or '').casefold() in {'submitted', 'completed'}
                and ((review or {}).get('trainingPlanApproval') or {}).get('status') == 'awaiting_assessment')


@require_role('admin')
@csrf_protect
def programme_dates(request, kind, learner_id):
    if kind != 'apprenticeship':
        return JsonResponse({'error': 'Programme date confirmation is for apprenticeships.'}, status=404)
    if request.method not in ('GET', 'POST'):
        return JsonResponse({'error': 'Method not allowed.'}, status=405)
    try:
        if request.method == 'GET':
            learner = EnrolmentUser.all_learners.using('default').filter(pk=learner_id).first()
            row = Assessment.objects.using('default').filter(
                learner_id=learner_id, learner_kind=kind).first()
            if learner is None or row is None:
                return JsonResponse({'error': 'Learner assessment not found.'}, status=404)
            state = current(learner, row.review)
            booking_state = external_booking_status(learner_id)
            draft = reviewed_draft(learner_id, kind)
            suggested_start = (request.GET.get('startDate') or state['startDate']
                               or booking_state['provisionalStartDate'])
            preview, preview_error = None, ''
            if draft and suggested_start:
                try:
                    preview = preview_for_report(draft, suggested_start)
                except (DurationError, ValueError) as exc:
                    preview_error = str(exc)
            return JsonResponse({**state, **booking_state, 'preview': preview,
                                 'previewError': preview_error,
                                 'reviewReady': preallocation_ready(
                                     learner, row.review, draft)})
        try:
            body = json.loads(request.body or b'{}')
        except (ValueError, TypeError):
            return JsonResponse({'error': 'Provide valid JSON.'}, status=400)
        if isinstance(body, dict) and body.get('preview') is True:
            draft = reviewed_draft(learner_id, kind)
            if draft is None or body.get('reportId') != str(draft.pk) or body.get('revision') != draft.revision:
                return JsonResponse({'error': 'The reviewed report changed. Reload before calculating dates.'}, status=409)
            try:
                result = preview_for_report(draft, body.get('startDate'),
                    reductions=body.get('reductions'), selections=body.get('deliverySelections'))
            except (DurationError, ValueError, TypeError) as exc:
                return JsonResponse({'error': str(exc)}, status=400)
            return JsonResponse({'preview': result})
        if not isinstance(body, dict) or body.get('confirm') is not True:
            return JsonResponse({'error': 'Confirm the recorded programme dates explicitly.'}, status=400)
        reason = str(body.get('reason') or '').strip()
        if not reason or len(reason) > 2000:
            return JsonResponse({'error': 'Record a short reason for the date confirmation.'}, status=400)
        with transaction.atomic(using='default'):
            row = Assessment.objects.using('default').select_for_update().filter(
                learner_id=learner_id, learner_kind=kind).first()
            learner = EnrolmentUser.all_learners.using('default').select_for_update().filter(pk=learner_id).first()
            if learner is None or row is None:
                return JsonResponse({'error': 'Learner assessment not found.'}, status=404)
            state = current(learner, row.review)
            draft = reviewed_draft(learner_id, kind)
            if not state['planApproved'] and not preallocation_ready(learner, row.review, draft):
                return JsonResponse({'error': 'Save and review a suitable Suitability and RPL draft before confirming programme dates.'}, status=409)
            try:
                start = date.fromisoformat(state['startDate'])
                end = date.fromisoformat(state['endDate'])
            except ValueError:
                return JsonResponse({'error': 'Save valid learner-specific Start and End Dates first.'}, status=409)
            if end < start:
                return JsonResponse({'error': 'The End Date must be on or after the Start Date.'}, status=409)
            if (body.get('startDate') != state['startDate'] or body.get('endDate') != state['endDate']):
                return JsonResponse({'error': 'The dates changed. Reload before confirming.'}, status=409)
            account = getattr(request, 'login_account', None)
            previous = state['approval']
            marker = {'status': 'approved', 'startDate': state['startDate'],
                      'endDate': state['endDate'], 'reason': reason,
                      'approvedAt': timezone.now().isoformat(),
                      'approvedBy': getattr(account, 'pk', None),
                      'history': [*(previous.get('history') or []),
                                  *([{k: v for k, v in previous.items() if k != 'history'}] if previous else [])]}
            row.review = {**(row.review or {}), KEY: marker}
            row.save(using='default', update_fields=['review'])
            from learner_api.learner_progression import advance_learner
            advance_learner(learner)
            return JsonResponse({**current(learner, row.review), **external_booking_status(learner_id),
                                 'reviewReady': preallocation_ready(learner, row.review, draft)})
    except DatabaseError:
        return JsonResponse({'error': 'Programme dates could not be confirmed. Retry after checking the learner record.'}, status=503)
