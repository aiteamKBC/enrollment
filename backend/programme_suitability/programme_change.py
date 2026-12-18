"""Controlled pre-academic programme changes; never applies an academic plan.

All archives use existing assessment/calendar history. No new schema, LMS
adapter, module assignment algorithm or RPL amendment mechanism is introduced.
"""
from copy import deepcopy
import json
from uuid import UUID
from zoneinfo import ZoneInfo

from django.core import signing
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connections, transaction
from django.utils import timezone

from enrolment_api.models import ExtendedIlr, WizardSkillsRadar, WizardKsbAssessment, WizardCvJob
from learner_api.models import EnrolmentUser
from . import enrolment_catalogue
from .models import Assessment, SuitabilityRplReport, CohortGroupAllocation
from .programme_assignment import assignment_database, _existing_profile, sync_confirmed_programme_to_learner
from .selection import allowed_selections, validate_selection, selection_source, recommended_programme
from .rpl_review import digest

SALT = 'learner-programme-change-v1'
REVIEW_MESSAGE = 'An authorised administrator must review this programme change. Existing academic decisions, assignments and documents have been preserved.'


class ChangeError(ValueError):
    def __init__(self, message, code='PROGRAMME_CHANGE_CONFLICT', status=409):
        super().__init__(message)
        self.code, self.status = code, status


def serializable(value):
    return json.loads(json.dumps(value, cls=DjangoJSONEncoder))


def _scope(row):
    return {'learner_kind': row.learner_kind, 'learner_id': row.learner_id}


def _layout(row, using):
    from enrolment_api.wizard_layout import effective_layout, ASSIGNMENT_TABLE
    with connections[using].cursor() as cursor:
        cursor.execute(f'SELECT "Submitted_version" FROM enrolment."{ASSIGNMENT_TABLE}" '
                       'WHERE "Learner_kind"=%s AND "Learner_id"=%s', [row.learner_kind, row.learner_id])
        submission = cursor.fetchone()
        published = effective_layout(cursor, row.learner_kind, row.learner_id)
    return (published[1] if published else {}), bool(submission and submission[0] is not None)


def dependent_custom_fields(layout):
    """Explicit programme conditions and fields hosted in dependent steps."""
    result, items_by_key = set(), {}
    dependent = {'skills-radar', 'your-modules'}
    def walk(items, inherited=False):
        for item in items or []:
            condition = json.dumps(item.get('condition') or {}).lower()
            affected = inherited or any(token in condition for token in ('programme', 'skillsradar', 'yourmodules', 'pathway'))
            key = item.get('key', '')
            if key:
                items_by_key[key] = item
            label = ' '.join(str(item.get('label') or '').casefold().split())
            affected = affected or any(phrase in label for phrase in (
                'understanding of the programme', 'how will this programme help', 'job role relates to the apprenticeship programme'))
            if affected and item.get('builtin') is False and key:
                result.add(key)
            walk(item.get('items') or item.get('children'), affected)
    for step in layout.get('steps', []):
        walk(step.get('items'), step.get('slug') in dependent)
    while True:
        dependent_children = {key for key, item in items_by_key.items() if not item.get('builtin')
                              and (item.get('condition') or {}).get('field') in result}
        if dependent_children <= result:
            break
        result |= dependent_children
    return sorted(result)


def protections(row, source, profile, draft, layout, locked_submission, using):
    """Fail closed on protected academic state; these records are only read."""
    from .learning_plan_storage import protected_plan
    definition = next((p for p in row.configuration['programmes'] if p['id'] == row.selected_programme), None)
    programme = enrolment_catalogue.programme_for(definition, using) if definition else None
    if programme is None or str(source.programme or '').strip() != programme.name or (
            profile and ((profile.programme and profile.programme != programme.name)
                         or profile.programme_id and str(profile.programme_id) not in {str(programme.pk), programme.external_id})):
        return ['The confirmed programme and saved placement differ. Admissions must review the existing placement.']
    if locked_submission or str(source.onboarding_status or '').lower() in {'submitted', 'completed'} or (row.review or {}).get('learnerFinishCompleted'):
        return ['The enrolment submission is locked.']
    if (str(source.programme_status or '').casefold() not in {'', 'fresh user', 'onboarding'}
            or row.review_status == 'REVIEW_COMPLETED'
            or profile and (str(profile.lifecycle_status or '').casefold() == 'active'
                or str(profile.programme_status or '').casefold() in {'active', 'delivery', 'ready to enrol'})):
        return ['The learner is already in an authorised academic lifecycle.']
    if SuitabilityRplReport.objects.using(using).filter(**_scope(row), status='finalised').exists():
        return ['A Suitability & RPL Report is finalised, including reports awaiting signatures or application.']
    if any((row.review or {}).get(key) for key in ('trainingPlanApproval', 'fixedLearningPlan', 'yourModulesProposal')) or protected_plan(source, [profile] if profile else []):
        return ['An authoritative or explicitly saved module assignment/Training Plan exists.']
    from learner_api.models import LearnerTrainingPlanModule, LearnerKsbAssignment
    if profile and (LearnerTrainingPlanModule.objects.using(using).filter(learner_id=profile.pk).exists()
                    or LearnerKsbAssignment.objects.using(using).filter(learner_id=profile.pk).exists()):
        return ['Authoritative module or KSB assignments exist.']
    if (CohortGroupAllocation.objects.using(using).filter(learner_id=row.learner_id).exists()
            or source.group or profile and (profile.group_id or profile.group_name)):
        return ['A group placement already exists and requires authorised reassignment.']
    assignment = (row.review or {}).get('programmeAssignment') or {}
    if source.cohort and (assignment.get('source') != 'programme_catalogue'
            or assignment.get('cohortName') != source.cohort
            or profile and ((profile.cohort and profile.cohort != source.cohort)
                or profile.cohort_id and str(profile.cohort_id) != str(assignment.get('cohortId')))):
        return ['The cohort is not a verified provisional automatic placement.']
    from learner_api.models import ApprenticeshipAgreement, TrainingPlanDocument, WrittenAgreement, IlrDocument
    from enrolment_api.document_templates.models import IssuedTemplate
    from enrolment_api.contracts.models import ContractScope
    if any(model.objects.using(using).filter(**_scope(row)).exists()
           for model in (ApprenticeshipAgreement, TrainingPlanDocument, WrittenAgreement, IlrDocument)):
        return ['An issued programme-dependent agreement or Training Plan document exists.']
    if (IssuedTemplate.objects.using(using).filter(**_scope(row)).exclude(document_key__in=('uln-privacy', 'review-uln')).exists()
            or ContractScope.objects.using(using).filter(learner_id=row.learner_id, status='active').exists()):
        return ['Issued programme-dependent evidence or an active contract scope requires administrator review.']
    if any(issue.template_snapshot.get('programmes') for issue in IssuedTemplate.objects.using(using).filter(
            **_scope(row), document_key__in=('uln-privacy', 'review-uln')).only('template_snapshot')):
        return ['A programme-specific variant of an issued document requires administrator review.']
    answers = draft.answers if draft else {}
    if draft and (draft.learner_signed or draft.provider_signed
                  or any((answers or {}).get(key, {}).get('signatureUrl') for key in ('learnerSignature', 'providerSignature'))):
        return ['The Extended ILR contains signed programme-specific declarations.']
    custom = (draft.wizard_draft or {}).get('custom', {}) if draft else {}
    for key in dependent_custom_fields(layout):
        value = custom.get(key)
        if isinstance(value, dict) and any(value.get(k) for k in ('signature', 'signatureUrl', 'signedAt')):
            return ['A programme-dependent custom declaration is signed.']
    return []


def _state(row, source, profile, draft, using):
    from personal_calendar.models import LearningCalendar
    calendar = LearningCalendar.objects.using(using).filter(**_scope(row)).first()
    return {'learnerId': row.learner_id, 'kind': row.learner_kind, 'assessment': row.revision, 'programme': row.selected_programme, 'modules': row.modules_revision,
            'draftUpdatedAt': draft.updated_at.isoformat() if draft else None,
            'calendarRevision': calendar.revision if calendar else None,
            'placement': [source.programme, source.cohort, source.group,
                          *([profile.programme_id, profile.cohort_id, profile.group_id, profile.cohort] if profile else [])]}


def preview(row, source, profile, draft, using):
    layout, locked = _layout(row, using)
    reasons = protections(row, source, profile, draft, layout, locked, using)
    if not row.confirmed_at or not row.selection_confirmed_at:
        reasons.append('Confirm the original programme selection first.')
    if not enrolment_catalogue.enabled():
        reasons.append('Controlled programme changes require Programme Structure catalogue placement. Contact admissions.')
    definitions = enrolment_catalogue.assessment_configuration(row.configuration)
    allowed = set(allowed_selections(row.configuration, row.pathway, row.result))
    options = []
    for definition in definitions['programmes']:
        if definition['id'] not in allowed:
            continue
        programme = enrolment_catalogue.programme_for(definition, using)
        cohort, target = enrolment_catalogue.cohort_for(programme, row.confirmed_at.astimezone(ZoneInfo('Europe/London')).date(), using) if programme and row.confirmed_at else (None, None)
        options.append({'id': definition['id'], 'name': programme.name if programme else definition['title'],
                        'level': definition['level'], 'available': programme is not None,
                        'cohort': {'id': str(cohort.pk), 'name': cohort.name} if cohort else None,
                        'targetIntake': target, 'cohortPending': programme is not None and cohort is None})
    state = _state(row, source, profile, draft, using)
    return {'allowed': not reasons, 'reasons': reasons, 'message': REVIEW_MESSAGE if reasons else '',
            'revision': row.revision, 'currentProgramme': row.selected_programme,
            'recommendedProgramme': row.result.get('recommendedProgramme'), 'options': options,
            'assessmentSubmittedAt': row.confirmed_at.isoformat() if row.confirmed_at else None,
            'token': signing.dumps(digest(state), salt=SALT),
            'requiresReview': ['Skills Radar', 'Your Modules', 'Monthly Coaching Meetings', 'Progress Reviews',
                               'Programme understanding and job-role relevance', 'Programme-field qualifications'],
            'dependentCustomFields': dependent_custom_fields(layout)}


def load(kind, learner_id):
    row = Assessment.objects.filter(learner_kind=kind, learner_id=learner_id).first()
    if not row:
        raise ChangeError('Complete Programme Suitability first.', status=400)
    using = assignment_database(row)
    source = EnrolmentUser.all_learners.using(using).filter(pk=learner_id).first()
    if source is None or (source.learner_type or 'apprenticeship') != kind:
        raise ChangeError('Learner not found.', status=404)
    # _existing_profile also detects ambiguous legacy links. A GET needs no row lock.
    with transaction.atomic(using=using):
        profile = _existing_profile(source, using)
        draft = ExtendedIlr.objects.using(using).filter(**_scope(row)).first()
        return preview(row, source, profile, draft, using)


def _archive_calendar(row, using, actor, receipt):
    from personal_calendar.models import LearningCalendar, LearningCalendarRevision
    from personal_calendar import occurrences
    calendar = LearningCalendar.objects.using(using).select_for_update().filter(**_scope(row)).first()
    if calendar is None:
        return None
    preferences = occurrences.read(calendar)
    archive = serializable({'snapshot': calendar.academic_snapshot, 'preferences': preferences,
                            'monthlyDay': calendar.monthly_day, 'monthlyTime': calendar.monthly_time, 'revision': calendar.revision})
    calendar.revision += 1
    revision = LearningCalendarRevision.objects.using(using).create(calendar=calendar, number=calendar.revision,
        academic_snapshot=calendar.academic_snapshot, preferences=preferences,
        summary={'event': 'PROGRAMME_CHANGE_ARCHIVE', **receipt, 'monthlyDay': calendar.monthly_day, 'monthlyTime': calendar.monthly_time}, actor=actor)
    calendar.academic_snapshot, calendar.academic_fingerprint, calendar.preferences = {}, '', {}
    calendar.monthly_day, calendar.monthly_time, calendar.revealed_at = None, '', None
    calendar.save(using=using)
    occurrences.archive_programme_change(calendar, revision)
    return archive


def change(kind, learner_id, body, actor):
    if not isinstance(body, dict) or set(body) - {'revision', 'currentProgramme', 'selectedProgramme', 'acknowledged', 'token', 'requestId', 'alternativeSelectionReason'}:
        raise ChangeError('Provide only programme-change confirmation fields.', status=400)
    if type(body.get('revision')) is not int:
        raise ChangeError('Provide the current assessment revision.', status=400)
    try:
        UUID(body.get('requestId', ''))
    except (ValueError, TypeError, AttributeError):
        raise ChangeError('Provide a unique programme-change request identifier.', status=400)
    with transaction.atomic(using='default'):
        row = Assessment.objects.select_for_update().filter(learner_kind=kind, learner_id=learner_id).first()
        if row is None:
            raise ChangeError('Complete Programme Suitability first.', status=400)
        using = assignment_database(row)
        source = EnrolmentUser.all_learners.using(using).select_for_update().filter(pk=learner_id).first()
        if source is None or (source.learner_type or 'apprenticeship') != kind:
            raise ChangeError('Learner not found.', status=404)
        profile = _existing_profile(source, using)
        draft = ExtendedIlr.objects.using(using).select_for_update().filter(**_scope(row)).first()
        previous = (row.review or {}).get('programmeChange') or {}
        if previous.get('requestId') == body['requestId']:
            if previous.get('toProgramme') == body.get('selectedProgramme') and previous.get('fromProgramme') == body.get('currentProgramme') and row.selected_programme == body.get('selectedProgramme'):
                return row, True
            raise ChangeError('This request identifier was already used for another change.')
        if row.revision != body['revision'] or row.selected_programme != body.get('currentProgramme'):
            raise ChangeError('The confirmed programme changed in another tab. Reload before continuing.')
        if body.get('selectedProgramme') == row.selected_programme:
            return row, False
        current = preview(row, source, profile, draft, using)
        if not current['allowed']:
            raise ChangeError(' '.join([*current['reasons'], REVIEW_MESSAGE]), 'PROGRAMME_CHANGE_REVIEW_REQUIRED')
        if body.get('acknowledged') is not True:
            raise ChangeError('Acknowledge the programme-dependent steps that must be completed again.', status=400)
        if not isinstance(body.get('token'), str):
            raise ChangeError('Provide the programme-change confirmation token.', status=400)
        try:
            signed = signing.loads(body.get('token', ''), salt=SALT, max_age=900)
        except signing.BadSignature:
            raise ChangeError('The confirmation expired. Reopen Change Programme before continuing.') from None
        if signed != digest(_state(row, source, profile, draft, using)):
            raise ChangeError('Saved answers, module choices or meeting preferences changed. Reopen Change Programme to review the latest state.')
        target = validate_selection(row.configuration, row.pathway, row.result, body.get('selectedProgramme'))
        if not target or not any(p['id'] == target and p['available'] for p in current['options']):
            raise ChangeError('Choose an eligible available programme.', status=400)
        recommended = recommended_programme(row.configuration, row.pathway, row.result)
        reason = None
        if recommended and target != recommended['id']:
            reason = body.get('alternativeSelectionReason')
            if not isinstance(reason, str) or not reason.strip() or len(reason.encode('utf-16-le', 'surrogatepass')) // 2 > 1000:
                raise ChangeError('Explain why you are choosing the alternative programme (up to 1000 characters).', status=400)
            reason = reason.strip()
        at = timezone.now().isoformat()
        receipt = {'fromProgramme': row.selected_programme, 'toProgramme': target, 'at': at,
                   'actor': actor, 'requestId': body['requestId'], 'assessmentSubmittedAt': row.confirmed_at.isoformat()}
        old_draft = deepcopy(draft.wizard_draft or {}) if draft else {}
        archive = serializable({'draft': old_draft, 'answers': draft.answers if draft else {},
            'radarProjection': list(WizardKsbAssessment.objects.using(using).filter(**_scope(row)).values()),
            'modulesConfiguration': row.modules_configuration, 'modulesConfigurationVersion': row.modules_configuration_version,
            'modulesSelection': row.modules_selection, 'modulesRevision': row.modules_revision,
            'review': row.review, 'alternativeSelectionReason': row.alternative_selection_reason,
            'selectionConfirmedAt': row.selection_confirmed_at,
            'programmeSelectionSource': row.programme_selection_source,
            'placement': _state(row, source, profile, draft, using)['placement']})
        archive['calendar'] = _archive_calendar(row, using, actor, receipt)
        # Clear only pre-academic automatic placement caches before reusing the
        # unchanged programme/cohort service. Protected/manual placements blocked above.
        assignment = (row.review or {}).get('programmeAssignment') or {}
        if source.cohort and (assignment.get('source') != 'programme_catalogue'
                or assignment.get('cohortName') != source.cohort):
            raise ChangeError('The saved cohort is not a verified provisional automatic placement. ' + REVIEW_MESSAGE,
                              'PROGRAMME_CHANGE_REVIEW_REQUIRED')
        source.cohort = ''
        source.save(using=using, update_fields=['cohort'])
        if profile:
            profile.cohort, profile.cohort_id = '', None
            profile.save(using=using, update_fields=['cohort', 'cohort_id', 'updated_at'])
        row.review = {key: value for key, value in (row.review or {}).items()
                      if key not in {'programmeAssignment', 'allocationStatus', 'cohortReview'}}
        row.review['programmeChange'] = receipt
        row.selected_programme, row.selection_confirmed_at = target, timezone.now()
        row.programme_selection_source = selection_source(row.result, target)
        row.alternative_selection_reason = reason
        # Pin the existing published academic configuration for the new context.
        # Old pins/choices were archived above. No plan/assignment service runs.
        from .modules_service import published_modules
        row.modules_configuration_version, row.modules_configuration = published_modules()
        row.modules_selection = None
        row.modules_revision += 1
        row.revision += 1
        row.history = [*row.history, {'action': 'PROGRAMME_CHANGED', **receipt, 'archive': archive, 'revision': row.revision}]
        row.save(using=using)
        sync_confirmed_programme_to_learner(row, actor=actor)
        placement = row.review.get('programmeAssignment') or {}
        row.review['cohortReview'] = {'status': 'pending', 'reason': 'programme_changed',
            'previous': {'cohortId': assignment.get('cohortId'), 'cohortName': assignment.get('cohortName'), 'programme': receipt['fromProgramme']},
            'current': {'cohortId': placement.get('cohortId'), 'cohortName': placement.get('cohortName'), 'programme': target},
            'skillsRadarReviewed': False, 'yourModulesReviewed': False, 'at': at}
        row.save(using=using, update_fields=['review'])
        new_draft = {key: value for key, value in old_draft.items()
                     if key not in {'skillsRadar', 'programmeModules', 'programmeModulesCompletion', 'yourModulesProposal', 'yourModulesSelectionRequired'}}
        # A controlled programme change invalidates reviews of programme-dependent
        # content while preserving reviews of unaffected enrolment steps.
        if isinstance(new_draft.get('completedContentSteps'), dict):
            new_draft['completedContentSteps'] = {key: value for key, value in new_draft['completedContentSteps'].items()
                                                   if key not in {'programme-suitability', 'skills-radar', 'your-modules'}}
        new_draft.update(skillsRadar={'standardId': '', 'assessments': {}}, yourModulesProposal=None,
                         yourModulesSelectionRequired=False, programmeChangeRevision=row.revision)
        cv = new_draft.get('cvJob')
        if isinstance(cv, dict):
            cv.update(hasFieldQualification=None, highestFieldQualification='')
        if isinstance(new_draft.get('custom'), dict):
            new_draft['custom'] = {key: value for key, value in new_draft['custom'].items() if key not in current['dependentCustomFields']}
        if current['dependentCustomFields']:
            from enrolment_api.wizard_layout import custom_fields, TABLE_RE, COLUMN_RE, _q
            layout, _ = _layout(row, using)
            indexed = custom_fields(layout)
            with connections[using].cursor() as cursor:
                for key in current['dependentCustomFields']:
                    item = indexed.get(key, ({}, None))[0]
                    table, column = item.get('table'), item.get('column')
                    if table and column:
                        cursor.execute(f'UPDATE enrolment.{_q(table, TABLE_RE)} SET {_q(column, COLUMN_RE)}=NULL '
                                       'WHERE "Learner_kind"=%s AND "Learner_id"=%s', [kind, learner_id])
        answers = deepcopy(draft.answers or {}) if draft else {}
        for section, field in [('understanding', 'programmeUnderstanding'), ('understanding', 'careerProgression'), ('additionalInformation', 'jobRoleRelevance')]:
            if isinstance(answers.get(section), dict):
                answers[section][field] = ''
        if isinstance(answers.get('declarations'), dict) and 'epaoDetails' in answers['declarations']:
            answers['declarations']['epaoDetails'] = None
        if draft is None:
            draft = ExtendedIlr(**_scope(row), learner_name=source.username or '')
        draft.wizard_draft, draft.answers = new_draft, answers
        draft.save(using=using)
        WizardSkillsRadar.objects.using(using).filter(**_scope(row)).update(standard_id='')
        # Archive above preserves original projection evidence. These mutable
        # projection rows no longer contain active answers for the old programme.
        WizardKsbAssessment.objects.using(using).filter(**_scope(row)).update(
            level=None, score=None, note=None, action_text=None, action=None, goal=None, due_date=None, evidence_files=[])
        WizardCvJob.objects.using(using).filter(**_scope(row)).update(has_field_qualification=None, highest_field_qualification='')
        return row, True


def stale_draft_message(kind, learner_id, incoming, *, stored=None):
    """Called after the existing learner lock, before any wizard write."""
    if stored is None:
        scope = {'learner_kind': kind, 'learner_id': learner_id}
        stored = ExtendedIlr.objects.filter(**scope).values_list('wizard_draft', flat=True).first() or {}
    expected = stored.get('programmeChangeRevision')
    if type(expected) is int and (not isinstance(incoming, dict) or incoming.get('programmeChangeRevision') != expected):
        return 'Your programme changed. Reload the enrolment wizard before saving; the previous programme answers have not been restored.'
    return None


def module_choices(kind, learner_id, data=None):
    """Reuse the existing PCP preference/credit rules, without assigning modules.

    Catalogue module allocation remains paused. This opt-in surface only edits
    the existing assessment.modules_selection following a controlled change.
    """
    from .pathway_catalogue import pcp
    from .modules_service import published_modules, save_selection, saved_choices, selection_complete
    existing = Assessment.objects.filter(learner_kind=kind, learner_id=learner_id).first()
    if existing and (pcp(existing.modules_configuration).get('catalogueSnapshot') or pcp(published_modules()[1]).get('catalogueSnapshot')):
        from .pathway_choices import choices
        return choices(kind, learner_id, data)
    with transaction.atomic():
        row = Assessment.objects.select_for_update().get(learner_kind=kind, learner_id=learner_id)
        using = assignment_database(row)
        if not (row.review or {}).get('programmeChange') or row.selected_programme != 'PCP_L6':
            raise ChangeError('This programme does not require new PCP pathway preferences.', status=400)
        source = EnrolmentUser.all_learners.using(using).select_for_update().get(pk=learner_id)
        profile = _existing_profile(source, using)
        draft = ExtendedIlr.objects.using(using).filter(**_scope(row)).first()
        layout, locked = _layout(row, using)
        reasons = protections(row, source, profile, draft, layout, locked, using)
        if reasons:
            raise ChangeError(' '.join([*reasons, REVIEW_MESSAGE]), 'PROGRAMME_CHANGE_REVIEW_REQUIRED')
        generation = (draft.wizard_draft or {}).get('programmeChangeRevision') if draft else None
        if data is not None:
            if data.get('programmeChangeRevision') != generation:
                raise ChangeError('Your programme changed. Reload the pathway choices before saving.')
            return save_selection(kind, learner_id, {key: value for key, value in data.items() if key != 'programmeChangeRevision'})
        version, configuration = (row.modules_configuration_version, row.modules_configuration) if row.modules_configuration is not None else published_modules()
        return {'configuration': configuration, 'configurationVersion': version,
                'savedSelection': saved_choices(kind, learner_id, row), 'selectionRevision': row.modules_revision,
                'selectionComplete': selection_complete(row, row.modules_selection), 'programmeChangeRevision': generation}
