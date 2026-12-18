"""Read-only sources for future document derivation; never rewrites issued rows."""
import re
from django.db import connection
from learner_api.mappers import _s


def document_dates(learner):
    """The learner's own period only; programme/cohort dates are not substitutes."""
    from learner_api.apprenticeship_agreement import _to_date
    supplied = [_s(getattr(learner, key, '')) for key in ('learner_start_date', 'learner_end_date')]
    start, end = [_to_date(raw) for raw in supplied]
    return start, end, 'learner-specific'


def _approved_learner_end(learner, field, marker_key):
    """Use a finalised learner-specific date only when its approval still matches.

    Issued documents hold their own immutable snapshot; this affects new drafts.
    Cohort-stamped legacy columns without an approval marker remain LMS-sourced.
    """
    from learner_api.apprenticeship_agreement import _to_date
    from programme_suitability.models import Assessment
    learner_id = getattr(learner, 'pk', None) or getattr(learner, 'id', None)
    saved_start = _s(getattr(learner, 'learner_start_date', ''))
    saved = _s(getattr(learner, field, ''))
    if not learner_id or not saved_start or not saved:
        return None
    review = Assessment.objects.filter(learner_id=learner_id, learner_kind='apprenticeship').values_list(
        'review', flat=True).first() or {}
    marker = review.get('programmeDatesApproval') or {}
    if marker.get('status') != 'approved':
        return None
    if marker.get(marker_key) == saved and marker.get('startDate') == saved_start:
        return _to_date(saved)
    return None


def lms_cohort_end(learner):
    """Approved personal practical end, otherwise saved home LMS cohort end.

    An unapproved local End_date or cohort-stamped practical end is never a
    substitute for the LMS date. Issued documents keep their frozen snapshots.
    """
    approved = _approved_learner_end(learner, 'practical_period_end_date', 'practicalTrainingEndDate')
    if approved:
        return approved, ''
    from enrollment_service import lms_readonly
    from programme_suitability.lms_placement import curriculum_programme_id, saved_cohort
    from learner_api.programme_meetings import day
    pid = curriculum_programme_id(name=_s(learner.programme))
    if not pid or not _s(learner.cohort):
        return None, 'saved_programme_or_cohort_unavailable'
    try:
        cohort, reason = saved_cohort(pid, None, learner.cohort)
        if cohort is None:
            return None, reason
        end = day(cohort.get('end_date'))
        return (end, '') if end else (None, 'lms_cohort_end_not_recorded')
    except lms_readonly.LmsReadUnavailable as error:
        return None, error.code


def lms_apprenticeship_end(learner):
    """Approved personal EPA-inclusive end, otherwise the saved LMS cohort end.

    The local override is trusted only with a matching Admin approval marker.
    Otherwise reuse the unique intake-name adapter without substituting an
    unapproved local End_date or EPA period.
    """
    approved = _approved_learner_end(learner, 'apprenticeship_end_date', 'apprenticeshipEndDate')
    if approved:
        return approved, ''
    from enrollment_service import lms_readonly
    from programme_suitability.lms_placement import curriculum_programme_id, saved_cohort
    from learner_api.programme_meetings import day
    pid = curriculum_programme_id(name=_s(learner.programme))
    if not pid or not _s(learner.cohort):
        return None, 'saved_programme_or_cohort_unavailable'
    try:
        cohort, reason = saved_cohort(pid, None, learner.cohort)
        if cohort is None:
            return None, reason
        end = day(lms_readonly.get_cohort_apprenticeship_end(pid, cohort['cohort_id']))
        return (end, '') if end else (None, 'lms_apprenticeship_end_not_recorded')
    except lms_readonly.LmsReadUnavailable as error:
        return None, error.code


def date_warnings(learner):
    from learner_api.apprenticeship_agreement import _to_date
    start, end, _ = document_dates(learner)
    warnings = []
    for key, resolved in (('learner_start_date', start), ('learner_end_date', end)):
        raw = _s(getattr(learner, key, ''))
        if raw and _to_date(raw) is None:
            warnings.append({'field': key, 'code': 'invalid_date', 'message': 'The saved learner date is invalid; it was not replaced with a cohort date.'})
        elif resolved is None:
            warnings.append({'field': key, 'code': 'missing_date', 'message': 'The learner-specific date is missing. Enter it on the learner record; programme and cohort dates are not used.'})
    if start and end and start > end:
        warnings.append({'field': 'enrolment.period', 'code': 'conflicting_dates', 'message': 'The apprenticeship start date is after its end date. Correct the learner record before issuance.'})
    if str(getattr(learner, 'learner_type', '') or '').strip().casefold() == 'apprenticeship':
        from programme_suitability.models import Assessment
        review = Assessment.objects.filter(learner_id=learner.pk, learner_kind='apprenticeship').values_list(
            'review', flat=True).first() or {}
        if not (review.get('trainingPlanApproval') or {}):
            return warnings
        from coach_api.models import CoachCalendarEvent
        appointment = CoachCalendarEvent.objects.filter(
            learner_id=learner.pk, event_type='first-session',
            status=CoachCalendarEvent.STATUS_SCHEDULED,
            sync_state=CoachCalendarEvent.SYNC_SYNCED,
        ).order_by('-sequence').values_list('scheduled_date', flat=True).first()
        if appointment and start and appointment != start:
            warnings.append({'field': 'learner_start_date', 'code': 'provisional_start_differs',
                             'message': 'The confirmed learner Start Date differs from the verified First Learning Session appointment. Review the decision before issuing a new document.'})
    return warnings


def programme_level(learner):
    # Use the officially assigned catalogue programme, not assessment scores or
    # the recommendation (which can differ from the confirmed selection).
    from learner_api.placement_links import placement_ids
    identifier = placement_ids(learner)['programme_id']
    with connection.cursor() as cursor:
        cursor.execute('SELECT level FROM curriculum.programmes WHERE ' +
                       ('programme_id = %s' if identifier else 'lower(trim(name)) = lower(%s)'),
                       [identifier or _s(learner.programme)])
        rows = cursor.fetchall()
    if len(rows) != 1:
        return ''
    match = re.fullmatch(r'(?:level|lvl)?[-\s]*(\d+)', _s(rows[0][0]), re.I)
    return match[1] if match else ''


def plan_modules(learner, *, saved_only=False):
    from learner_api import learning_plan as source
    from learner_api.models import EnrolmentUser
    from programme_suitability.approved_plan import profile_status, state
    if isinstance(learner, EnrolmentUser):
        approval = (profile_status(learner) or {}) if saved_only else state(learner.pk)
        if approval.get('status') == 'awaiting_assessment':
            return []
        if approval.get('status') == 'approved':
            # Keep exact approved IDs, dates and partial hours. Legacy live
            # curriculum/preset hydration must not replace this agreement.
            return source.stored_training_plan(learner) or []
    if saved_only:
        # Training Plans must not inherit unapproved group/Aptem modules.
        # Other document types retain their existing legacy behaviour.
        return source.stored_training_plan(learner) or []
    catalogue = {m['moduleId']: m for m in source.learner_programme_modules(learner)}
    # Reuse the existing assignment rules: an explicitly emptied plan stays
    # empty, while non-explicit saved plans inherit newly assigned group modules.
    entries = source.effective_training_plan(learner)
    saved = source._saved_modules(learner)
    if not any(m.get('assignmentMode') == 'explicit' for m in (saved or [])):
        represented = {_s(m.get('moduleId')) for m in entries}
        entries += [m for key, m in source._aptem_subject_modules(learner).items() if key not in represented]
    extra = source._modules_by_id(_s(m.get('moduleId')) for m in entries if _s(m.get('moduleId')) not in catalogue)
    return [catalogue.get(_s(m.get('moduleId'))) or extra.get(_s(m.get('moduleId'))) or source._orphan_module(m)
            for m in entries if _s(m.get('moduleId'))]


def employment_details(learner):
    from learner_api.ilr_document import _wizard_ilr_details
    return _wizard_ilr_details(learner.pk)


def working_hours_per_week(details):
    """The wizard's saved working-hours value, without changing its meaning."""
    return _s(getattr(details, 'working_hours_per_week', None))


def employer_postcode(learner, employer_answers):
    # The contact's personal address is not the employing company's address.
    from enrolment_api.ilr_employer_details import organisation_for_learner

    organisation = organisation_for_learner(learner)
    if organisation is not None:
        return _s(organisation.post_code)
    return _s(employer_answers.get('postcode'))
