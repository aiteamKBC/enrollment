"""Explicit learner ILR draft creation and corrections; no onboarding writes."""
from __future__ import annotations

import uuid
from datetime import date

from django.db import DatabaseError, IntegrityError, connections, transaction
from django.db.models import F, Max, Prefetch
from django.utils import timezone

from programme_suitability.catalog_models import CatalogCohort
from programme_suitability.enrolment_catalogue import programme_for
from programme_suitability.ilr_template_models import IlrTemplateAim
from programme_suitability.learner_ilr_models import (IlrAimFam, IlrAimFinancialRecord, IlrAimHoursRecord,
    IlrAimProviderMonitoring, IlrLearnerEpisode, IlrLearnerEvent, IlrLearningDelivery)
from programme_suitability.models import Assessment, CohortGroupAllocation

from .rules import validate_aim
from .template_repository import select_effective_version
from .template_rules import publication_snapshot


AIM_EDIT_FIELDS = frozenset({
    'learn_aim_ref', 'start_date', 'original_start_date', 'planned_end_date',
    'delivery_postcode', 'assessment_organisation', 'completion_status',
    'actual_end_date', 'outcome', 'outcome_grade', 'withdrawal_reason',
    'achievement_date', 'source_of_funding', 'restart_indicator', 'monitoring',
})
DATE_FIELDS = frozenset({'start_date', 'original_start_date', 'planned_end_date',
                         'actual_end_date', 'achievement_date'})


class LearnerIlrError(ValueError):
    def __init__(self, code: str, message: str, status: int = 409):
        self.code, self.status = code, status
        super().__init__(message)


def _fail(code: str, message: str, status: int = 409):
    raise LearnerIlrError(code, message, status)


def _identity(learner_id: int) -> dict:
    """Read only the existing enrolment identity, through its configured alias."""
    alias = 'enrolment' if 'enrolment' in connections else 'default'
    try:
        with connections[alias].cursor() as cursor:
            cursor.execute('SELECT id, uuid, "Learner_type", "Programme", "Cohort" '
                           'FROM enrolment."Created_users" WHERE id = %s', [learner_id])
            row = cursor.fetchone()
    except DatabaseError as exc:
        raise LearnerIlrError('identity_unavailable', 'Existing learner identity is unavailable', 503) from exc
    if row is None:
        _fail('learner_not_found', 'Learner was not found', 404)
    if str(row[2] or '').casefold() != 'apprenticeship':
        _fail('learner_kind', 'Only apprenticeship learners are in the Phase 3A reporting scope')
    if row[1] is None:
        _fail('learner_uuid', 'The learner needs a stable existing UUID before reporting')
    return {'id': row[0], 'uuid': uuid.UUID(str(row[1])), 'programme': str(row[3] or ''),
            'cohort': str(row[4] or '')}


def _confirmed_placement(learner_id: int, identity: dict, *, lock: bool = True) -> tuple[Assessment, CatalogCohort]:
    assessments = Assessment.objects.select_for_update() if lock else Assessment.objects
    assessment = assessments.filter(
        learner_id=learner_id, learner_kind='apprenticeship',
        confirmed_at__isnull=False, selection_confirmed_at__isnull=False,
    ).first()
    if assessment is None:
        _fail('programme_unconfirmed', 'Confirm the learner programme before creating an ILR episode')
    definitions = assessment.configuration.get('programmes', []) if isinstance(assessment.configuration, dict) else []
    definition = next((row for row in definitions if isinstance(row, dict)
                       and row.get('id') == assessment.selected_programme), None)
    if definition is None:
        _fail('programme_unresolved', 'The confirmed programme is missing from the assessment configuration')
    try:
        programme = programme_for(definition)
    except (KeyError, TypeError, ValueError):
        programme = None
    if programme is None:
        _fail('programme_unresolved', 'The confirmed programme does not resolve to one catalogue programme')
    if identity['programme'] and identity['programme'].strip().casefold() != programme.name.strip().casefold():
        _fail('programme_mismatch', 'The learner programme differs from the confirmed catalogue programme')
    assignment = assessment.review.get('programmeAssignment', {}) if isinstance(assessment.review, dict) else {}
    cohort_id = assignment.get('cohortId') if isinstance(assignment, dict) and assignment.get('status') == 'APPLIED' else None
    allocated = CohortGroupAllocation.objects.select_related('pool').filter(
        learner_id=learner_id, status='assigned', managed_by_auto_allocation=True,
    ).first()
    if allocated:
        cohort_id = allocated.pool.cohort_id
    if not cohort_id:
        _fail('placement_unconfirmed', 'A confirmed cohort placement is required before ILR instantiation')
    cohort = CatalogCohort.objects.select_related('programme').filter(
        programme=programme, archived_at__isnull=True,
    ).filter(id=cohort_id).first() if _is_uuid(cohort_id) else None
    if cohort is None:
        matches = list(CatalogCohort.objects.select_related('programme').filter(
            programme=programme, archived_at__isnull=True, external_id=str(cohort_id),
        )[:2])
        cohort = matches[0] if len(matches) == 1 else None
    if cohort is None:
        _fail('cohort_unresolved', 'The confirmed placement does not resolve to one current catalogue cohort')
    if identity['cohort'] and identity['cohort'].strip().casefold() != cohort.name.strip().casefold():
        _fail('cohort_mismatch', 'The learner cohort differs from the confirmed placement')
    return assessment, cohort


def _is_uuid(value) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, TypeError, AttributeError):
        return False


def _date(value, label: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except (ValueError, TypeError) as exc:
        raise LearnerIlrError('invalid_date', f'{label} must be a valid YYYY-MM-DD date', 400) from exc


def _children(aim, relation, *order):
    cached = getattr(aim, '_prefetched_objects_cache', {})
    return cached[relation] if relation in cached else getattr(aim, relation).order_by(*order)


def _fam_for(aim: IlrLearningDelivery) -> list[dict]:
    return [{'id': str(row.pk), 'type': row.fam_type, 'code': row.fam_code,
             'date_from': row.date_from.isoformat() if row.date_from else None,
             'date_to': row.date_to.isoformat() if row.date_to else None,
             'state': row.state, 'evidence': row.evidence, 'source': row.source,
             'revision': row.revision}
            for row in _children(aim, 'fam_records', 'fam_type', 'date_from', 'fam_code', 'id')]


def aim_data(aim: IlrLearningDelivery) -> dict:
    fields = ('learn_aim_ref', 'aim_type', 'aim_seq_number', 'funding_model', 'programme_type',
              'standard_code', 'delivery_postcode', 'assessment_organisation',
              'completion_status', 'outcome', 'outcome_grade', 'withdrawal_reason',
              'english_maths_component', 'previously_reported', 'revision', 'field_provenance')
    result = {field: getattr(aim, field) for field in fields}
    for field in ('start_date', 'original_start_date', 'planned_end_date', 'actual_end_date',
                  'achievement_date', 'reported_at'):
        value = getattr(aim, field)
        result[field] = value.isoformat() if value else None
    fam_records = _fam_for(aim)
    financial_records = [{'id': str(row.pk), 'type': row.financial_type, 'code': row.financial_code,
                          'date': row.record_date.isoformat() if row.record_date else None, 'amount': row.amount, 'state': row.state,
                          'source': row.source, 'evidence': row.evidence, 'revision': row.revision}
                         for row in _children(aim, 'financial_records', 'record_date', 'financial_type', 'financial_code', 'id')]
    hours_records = [{'id': str(row.pk), 'type': row.hours_type, 'code': row.hours_code,
                      'amount': row.amount, 'state': row.state, 'source': row.source,
                      'evidence': row.evidence, 'revision': row.revision}
                     for row in _children(aim, 'hours_records', 'hours_code', 'id')]
    provider_monitoring_records = [{'id': str(row.pk), 'occurrence': row.occurrence, 'value': row.value,
                                    'state': row.state, 'source': row.source, 'evidence': row.evidence,
                                    'revision': row.revision}
                                   for row in _children(aim, 'provider_monitoring_records', 'occurrence')]
    from .catalogue import code_status
    context = {'year': aim.episode.collection_year, 'start_date': aim.start_date.isoformat() if aim.start_date else None,
               'funding_model': aim.funding_model, 'programme_type': aim.programme_type,
               'aim_type': aim.aim_type}
    def label(field, code, **extra):
        item = code_status(field, code, **context, **extra)
        return item['label'] if item else f'Historical code {code}'
    for row in financial_records:
        row['type_label'] = label('financial_type', row['type'])
        row['code_label'] = label('financial_code', row['code'], financial_type=row['type'])
    for row in hours_records:
        row['type_label'] = label('hours_type', row['type'])
        row['code_label'] = label('hours_code', row['code'], hours_type=row['type'])
    for row in fam_records:
        row['type_label'] = label('fam_type', row['type'])
        row['code_label'] = label('fam_code', row['code'], fam_type=row['type'])
    for row in provider_monitoring_records:
        row['code_label'] = label('provider_monitoring_occurrence', row['occurrence'])
    result.update(id=str(aim.pk), swsup_aim_id=str(aim.pk), episode_id=str(aim.episode_id),
                  parent_aim_id=str(aim.parent_aim_id) if aim.parent_aim_id else None,
                  source_template_aim_id=str(aim.source_template_aim_id) if aim.source_template_aim_id else None,
                  fam_records=fam_records, financial_records=financial_records,
                  hours_records=hours_records, provider_monitoring_records=provider_monitoring_records,
                  source_of_funding=next((row['code'] for row in fam_records if row['type'] == 'SOF'), ''),
                  restart_indicator=any(row['type'] == 'RES' and row['code'] == '1' for row in fam_records),
                  monitoring=[{'code': row['code'], 'evidence': row['evidence']}
                              for row in fam_records if row['type'] == 'LDM'])
    from .lars import aims as lars_aims
    lars_aim = lars_aims().get(aim.learn_aim_ref)
    result['learn_aim_title'] = lars_aim.title if lars_aim else ''
    return result


def _with_aim_records(aims):
    return aims.order_by('aim_seq_number').prefetch_related(
        Prefetch('fam_records', queryset=IlrAimFam.objects.order_by('fam_type','date_from','fam_code','id')),
        Prefetch('financial_records', queryset=IlrAimFinancialRecord.objects.order_by('record_date','financial_type','financial_code','id')),
        Prefetch('hours_records', queryset=IlrAimHoursRecord.objects.order_by('hours_code','id')),
        Prefetch('provider_monitoring_records', queryset=IlrAimProviderMonitoring.objects.order_by('occurrence')))


def reporting_episodes(learner_id, year):
    # Omit editor history and draft requiredness. Submission validation runs once
    # against all the learner's aims, with one read per child collection.
    episodes = IlrLearnerEpisode.objects.filter(learner_id=learner_id, collection_year=year).order_by(
        'episode_number').prefetch_related(Prefetch('aims', queryset=_with_aim_records(IlrLearningDelivery.objects.all())))
    return [{'episode_id': str(ep.pk), 'episode_number': ep.episode_number,
             'learning_start_date': ep.learning_start_date,
             'aims': [{**aim_data(aim), 'logical_aim_id': str(aim.pk)} for aim in ep.aims.all()]}
            for ep in episodes]


def episode_data(episode: IlrLearnerEpisode) -> dict:
    aims = list(_with_aim_records(episode.aims))
    history = list(IlrLearnerEvent.objects.filter(episode=episode).order_by('-occurred_at').values(
        'event_type', 'actor', 'reason', 'episode_revision', 'aim_revision', 'occurred_at'))
    for event in history:
        event['occurred_at'] = event['occurred_at'].isoformat()
    from .rules import validate_aim
    aim_rows = []
    for aim in aims:
        row = aim_data(aim)
        row['requiredness'] = validate_aim({**row, 'collection_year': episode.collection_year}, stage='draft')['requiredness']
        aim_rows.append(row)
    return {'id': str(episode.pk), 'learner_id': episode.learner_id,
            'catalogue_programme_id': str(episode.catalogue_programme_id) if episode.catalogue_programme_id else None,
            'confirmed_cohort_id': str(episode.confirmed_cohort_id) if episode.confirmed_cohort_id else None,
            'template_version_id': str(episode.template_version_id) if episode.template_version_id else None,
            'template_version_number': episode.template_version.number if episode.template_version_id else None,
            'template_version_published_at': episode.template_version.published_at.isoformat() if episode.template_version_id else None,
            'collection_year': episode.collection_year,
            'learning_start_date': episode.learning_start_date.isoformat() if episode.learning_start_date else None,
            'episode_number': episode.episode_number, 'status': episode.status,
            'revision': episode.revision, 'source_placement': episode.source_placement,
            'aims': aim_rows, 'history': history}


def load_episode(learner_id: int, episode_id: uuid.UUID) -> dict:
    episode = IlrLearnerEpisode.objects.filter(pk=episode_id, learner_id=learner_id).first()
    if episode is None:
        _fail('episode_not_found', 'Learner ILR episode was not found', 404)
    return episode_data(episode)


def list_episodes(learner_id: int) -> list[dict]:
    return [episode_data(row) for row in IlrLearnerEpisode.objects.filter(learner_id=learner_id)
            .select_related('template_version').order_by('-episode_number')]


def _next_sequence(learner_id: int, count: int) -> int:
    top = IlrLearningDelivery.objects.filter(learner_id=learner_id).aggregate(Max('aim_seq_number'))['aim_seq_number__max'] or 0
    if top + count > 98:
        _fail('aim_sequence_exhausted', 'Aim sequence numbers 1–98 are exhausted for this learner')
    return top + 1


def _create_template_aim(episode, source, template_aim, snapshot_aim, parent, sequence, actor):
    aim = IlrLearningDelivery.objects.create(
        episode=episode, learner_id=episode.learner_id, parent_aim=parent,
        source_template_aim=template_aim, aim_type=snapshot_aim['aim_type'],
        english_maths_component=snapshot_aim.get('english_maths_component') is True,
        aim_seq_number=sequence, learn_aim_ref=snapshot_aim['learn_aim_ref'],
        funding_model=source['funding_model'], programme_type=source['programme_type'],
        standard_code=source['standard_code'], start_date=episode.learning_start_date,
        field_provenance={'learn_aim_ref': {'source': 'published_template', 'version_id': str(episode.template_version_id) if episode.template_version_id else None},
                          'start_date': {'source': 'staff_confirmed_episode_start', 'actor': actor},
                          'funding_model': {'source': 'published_template'},
                          'programme_type': {'source': 'published_template'},
                          'standard_code': {'source': 'published_template'}},
        created_by=actor, updated_by=actor,
    )
    IlrAimFam.objects.create(aim=aim, fam_type='SOF', fam_code=source['source_of_funding'],
                             source_template_aim=template_aim)
    for fam in snapshot_aim['fam_defaults']:
        IlrAimFam.objects.create(aim=aim, fam_type=fam['type'], fam_code=fam['code'],
                                 date_from=episode.learning_start_date if fam['type'] == 'ACT' else None,
                                 source_template_aim=template_aim)
    for monitoring in source['delivery_monitoring_defaults']:
        if monitoring['scope'] in ('all_aims', 'programme' if parent is None else 'components'):
            IlrAimFam.objects.create(aim=aim, fam_type='LDM', fam_code=monitoring['code'],
                                     evidence=monitoring['initiative_evidence'], source_template_aim=template_aim)
    return aim


@transaction.atomic(using='default')
def instantiate_episode(learner_id: int, *, collection_year: str, learning_start_date: str,
                        idempotency_key: uuid.UUID, history_basis: str, history_note: str,
                        actual_commencement_confirmed: bool,
                        actor: str, template_version_id: uuid.UUID | None = None) -> dict:
    start = _date(learning_start_date, 'Learning start date')
    if actual_commencement_confirmed is not True:
        _fail('commencement_required', 'Confirm that learning actually commenced before creating a reportable episode', 422)
    if start > timezone.localdate():
        _fail('commencement_future', 'An actual learning start date cannot be in the future', 422)
    if history_basis != 'no_prior_return_confirmed' or not history_note.strip():
        _fail('history_review_required', 'Confirm and describe the no-prior-return check before allocating aim numbers')
    replay = IlrLearnerEpisode.objects.filter(idempotency_key=idempotency_key).first()
    if replay:
        if (replay.learner_id, replay.collection_year, replay.learning_start_date) != (learner_id, collection_year, start):
            _fail('idempotency_conflict', 'This request key belongs to another learner episode')
        return episode_data(replay)
    identity = _identity(learner_id)
    assessment, cohort = _confirmed_placement(learner_id, identity)
    programme = cohort.programme
    version = select_effective_version(programme.pk, collection_year, start)
    if version is None:
        _fail('template_missing', 'No eligible published ILR template covers this learner start date')
    if template_version_id and version.pk != template_version_id:
        _fail('template_version_changed', 'The selected template version is not the eligible published version')
    try:
        snapshot, digest = publication_snapshot(version.snapshot)
    except ValueError as exc:
        raise LearnerIlrError('template_invalid', 'The published template cannot be reconstructed') from exc
    if digest != version.snapshot_sha256:
        _fail('template_hash', 'The published template snapshot hash does not match')
    existing = IlrLearnerEpisode.objects.filter(
        learner_id=learner_id, catalogue_programme=programme, learning_start_date=start,
    ).first()
    if existing:
        if existing.template_version_id != version.pk:
            _fail('episode_template_conflict', 'An episode for this placement already pins another template version')
        return episode_data(existing)
    source_aims = list(IlrTemplateAim.objects.filter(version=version).order_by('display_order'))
    if (len(source_aims) != 1 + len(snapshot['component_aims']) or source_aims[0].aim_type != '1'
            or any(row.aim_type != '3' or row.parent_aim_id != source_aims[0].pk for row in source_aims[1:])):
        _fail('template_membership', 'Published template aim membership is inconsistent')
    pending = IlrLearnerEpisode.objects.select_for_update().filter(
        learner_id=learner_id, collection_year=collection_year, learning_start_date__isnull=True).first()
    if pending:
        if (pending.learner_uuid != identity['uuid'] or pending.catalogue_programme_id not in (None, programme.pk)
                or pending.status != 'draft'):
            _fail('placement_changed', 'The recorded ILR programme differs from the confirmed placement.')
        if pending.aims.filter(aim_type='1', start_date__isnull=False).exclude(start_date=start).exists():
            _fail('start_conflict', 'Review the programme aim start before confirming commencement.')
        from .programme_settings import standard_code
        standard = standard_code(programme)
        if not standard or standard != snapshot['standard_code'] or pending.aims.exclude(standard_code__in=['', standard]).exists():
            _fail('standard_conflict', 'Review the Programme Structure standard and ILR settings before confirming commencement.')
        pending.aims.filter(standard_code='').update(standard_code=standard, updated_by=actor, revision=F('revision') + 1)
        pending.catalogue_programme, pending.confirmed_cohort, pending.template_version = programme, cohort, version
        pending.learning_start_date, pending.idempotency_key = start, idempotency_key
        pending.source_assessment_id, pending.source_assessment_revision = assessment.pk, assessment.revision
        pending.source_confirmation_at = assessment.selection_confirmed_at
        pending.source_placement = {**pending.source_placement, 'assessment_id': assessment.pk,
            'cohort_id': str(cohort.pk), 'history_basis': history_basis, 'history_note': history_note.strip(),
            'actual_commencement_confirmed': True, 'actual_commencement_confirmed_by': actor,
            'actual_commencement_confirmed_at': timezone.now().isoformat()}
        pending.revision += 1
        pending.save()
        pending.aims.filter(aim_type='1', start_date__isnull=True).update(
            start_date=start, updated_by=actor, revision=F('revision') + 1)
        IlrLearnerEvent.objects.create(episode=pending, event_type='commencement_confirmed',
            episode_revision=pending.revision, actor=actor, reason=history_note.strip(), after=pending.source_placement)
        from programme_suitability.learner_price import seed_draft_tnp
        seed_draft_tnp(learner_id, assessment.review or {}, actor)
        return episode_data(pending)
    first_sequence = _next_sequence(learner_id, len(source_aims))
    episode_number = (IlrLearnerEpisode.objects.filter(learner_id=learner_id)
                      .aggregate(Max('episode_number'))['episode_number__max'] or 0) + 1
    try:
        episode = IlrLearnerEpisode.objects.create(
            learner_id=learner_id, learner_uuid=identity['uuid'], catalogue_programme=programme,
            confirmed_cohort=cohort, template_version=version, collection_year=collection_year,
            learning_start_date=start, episode_number=episode_number,
            idempotency_key=idempotency_key, source_assessment_id=assessment.pk,
            source_assessment_revision=assessment.revision,
            source_confirmation_at=assessment.selection_confirmed_at,
            source_placement={'assessment_id': assessment.pk, 'cohort_id': str(cohort.pk),
                              'history_basis': history_basis, 'history_note': history_note.strip(),
                              'actual_commencement_confirmed': True,
                              'actual_commencement_confirmed_by': actor,
                              'actual_commencement_confirmed_at': timezone.now().isoformat()},
            created_by=actor,
        )
        parent = _create_template_aim(episode, snapshot, source_aims[0], snapshot['programme_aim'],
                                      None, first_sequence, actor)
        for index, (source_aim, component) in enumerate(zip(source_aims[1:], snapshot['component_aims']), start=1):
            _create_template_aim(episode, snapshot, source_aim, component, parent, first_sequence + index, actor)
        IlrLearnerEvent.objects.create(
            episode=episode, event_type='episode_instantiated', episode_revision=1, actor=actor,
            reason=history_note.strip(), after={'template_version_id': str(version.pk),
                                                'aim_count': len(source_aims), 'history_basis': history_basis,
                                                'actual_commencement_confirmed': True},
        )
        from programme_suitability.learner_price import seed_draft_tnp
        seed_draft_tnp(learner_id, assessment.review or {}, actor)
    except IntegrityError as exc:
        # A second request may have won a unique constraint before this transaction.
        raise LearnerIlrError('concurrent_creation', 'Another request created this learner episode; reload it') from exc
    return episode_data(episode)


def _aim_record(aim: IlrLearningDelivery, changes: dict | None = None) -> dict:
    current = aim_data(aim)
    values = {**current, **(changes or {})}
    record = {'collection_year': aim.episode.collection_year,
              'aim_type': aim.aim_type, 'english_maths_component': aim.english_maths_component,
              'financial_records': current['financial_records'], 'hours_records': current['hours_records']}
    for name in AIM_EDIT_FIELDS | {'funding_model', 'programme_type', 'standard_code'}:
        if name not in {'source_of_funding', 'restart_indicator', 'monitoring'}:
            record[name] = values.get(name) or ''
    fam = [dict(row) for row in current['fam_records']]
    if changes and 'source_of_funding' in changes:
        fam = [row for row in fam if row['type'] != 'SOF']
        if changes['source_of_funding']:
            fam.append({'type': 'SOF', 'code': str(changes['source_of_funding'])})
    if changes and 'restart_indicator' in changes:
        fam = [row for row in fam if row['type'] != 'RES']
        if changes['restart_indicator']:
            fam.append({'type': 'RES', 'code': '1'})
    if changes and 'monitoring' in changes:
        fam = [row for row in fam if row['type'] != 'LDM']
        fam.extend({'type': 'LDM', 'code': str(row['code'])} for row in changes['monitoring'])
    if changes and 'start_date' in changes:
        for row in fam:
            if row['type'] == 'ACT' and row.get('state') == 'proposed':
                row['date_from'] = changes['start_date']
    record['fam_records'] = fam
    return record


def _entry_validation(validation):
    for item in validation['issues']:
        if item['severity'] == 'error' and item['code'] in {
                'programme_aim_ref', 'component_aim_ref', 'invalid_date', 'date_order',
                'invalid_code', 'max_occurs', 'not_applicable', 'OutGrade_04', 'OutGrade_05',
                'OutGrade_06', 'WithdrawReason_06'}:
            _fail('invalid_aim', item['message'], 422)
    return validation


def _validate_changes(aim: IlrLearningDelivery, changes: dict) -> dict:
    allowed = AIM_EDIT_FIELDS
    unknown = set(changes) - allowed
    if unknown:
        _fail('protected_field', f'Cannot edit protected aim fields: {", ".join(sorted(unknown))}', 400)
    if 'restart_indicator' in changes and type(changes['restart_indicator']) is not bool:
        _fail('invalid_restart', 'Restart indicator must be true or false', 400)
    if 'monitoring' in changes:
        rows = changes['monitoring']
        if (not isinstance(rows, list) or len(rows) > 6 or
                any(not isinstance(row, dict) or set(row) != {'code', 'evidence'} or
                    not isinstance(row['evidence'], str) or not row['evidence'].strip() for row in rows)):
            _fail('invalid_monitoring', 'Provide up to six monitoring codes with eligibility evidence', 400)
        if len({str(row['code']) for row in rows}) != len(rows):
            _fail('duplicate_monitoring', 'Monitoring codes must be unique', 400)
    if 'source_of_funding' in changes and changes['source_of_funding'] not in ('', '105'):
        _fail('invalid_sof', 'FM36 apprenticeship aims require source of funding 105', 422)
    for name in DATE_FIELDS & changes.keys():
        if changes[name] not in ('', None):
            _date(changes[name], name)
    if (aim.aim_type == '1' and 'start_date' in changes and aim.episode.learning_start_date
            and aim.episode.source_placement.get('administrative_entry')
            and changes['start_date'] != aim.episode.learning_start_date.isoformat()):
        _fail('start_conflict', 'The programme start must match confirmed commencement.', 422)
    if 'start_date' in changes and not changes['start_date'] and aim.episode.learning_start_date:
        _fail('start_required', 'Learning start date cannot be cleared', 400)
    record = _aim_record(aim, changes)
    try:
        validation = validate_aim(record, stage='draft')
    except (TypeError, ValueError) as exc:
        raise LearnerIlrError('invalid_aim', str(exc), 400) from exc
    if aim.episode.source_placement.get('administrative_entry'):
        from .lars import aims
        ref = changes.get('learn_aim_ref')
        if ref and ref not in aims():
            _fail('invalid_reference', 'Select a recognised learning aim.', 422)
        if aim.aim_type == '3' and changes.get('assessment_organisation'):
            _fail('not_applicable', 'Assessment organisation belongs on the programme aim.', 422)
        return _entry_validation(validation)
    errors = [row for row in validation['issues'] if row['severity'] == 'error']
    if errors:
        _fail('invalid_aim', errors[0]['message'], 422)
    return validation


def _replace_proposed_fam(aim: IlrLearningDelivery, changes: dict, actor: str):
    for field, fam_type in (('source_of_funding', 'SOF'), ('restart_indicator', 'RES'), ('monitoring', 'LDM')):
        if field not in changes:
            continue
        existing = list(IlrAimFam.objects.filter(aim=aim, fam_type=fam_type).order_by('created_at', 'id'))
        if any(row.state != 'proposed' for row in existing):
            _fail('reported_fam', f'Confirmed or reported {fam_type} needs an authorised child-record correction')
        requested = ([{'code': str(changes[field])}] if changes[field] else []) if fam_type == 'SOF' else (
            [{'code': '1'}] if changes[field] else []) if fam_type == 'RES' else changes[field]
        matched = set()
        for item in requested:
            code = str(item['code'])
            row = next((old for old in existing if old.fam_code == code and old.pk not in matched), None)
            evidence = item.get('evidence', '').strip()
            if row is None:
                row = IlrAimFam.objects.create(aim=aim, fam_type=fam_type, fam_code=code,
                                               evidence=evidence, source='staff_entry')
            else:
                if row.evidence != evidence:
                    row.evidence = evidence
                    row.source = 'staff_correction'
                    row.revision += 1
                    row.save(update_fields=('evidence', 'source', 'revision', 'updated_at'))
            matched.add(row.pk)
        for row in existing:
            if row.pk not in matched:
                row.delete()
    if 'start_date' in changes and not aim.episode.source_placement.get('administrative_entry'):
        for fam in IlrAimFam.objects.filter(aim=aim, fam_type='ACT', state='proposed'):
            fam.date_from = _date(changes['start_date'], 'start_date')
            fam.source = 'staff_correction'
            fam.revision += 1
            fam.save(update_fields=('date_from', 'source', 'revision', 'updated_at'))


@transaction.atomic(using='default')
def edit_draft_aim(learner_id: int, episode_id: uuid.UUID, aim_id: uuid.UUID, *,
                   expected_revision: int, changes: dict, actor: str, reason: str) -> dict:
    if not isinstance(changes, dict):
        _fail('invalid_payload', 'Aim changes must be an object', 400)
    if not reason.strip():
        _fail('reason_required', 'A reason is required for a staff aim correction', 400)
    episode = IlrLearnerEpisode.objects.select_for_update().filter(pk=episode_id, learner_id=learner_id).first()
    if episode is None:
        _fail('episode_not_found', 'Learner ILR episode was not found', 404)
    aim = IlrLearningDelivery.objects.select_for_update().filter(pk=aim_id, episode=episode).first()
    if aim is None:
        _fail('aim_not_found', 'Learner aim was not found', 404)
    if episode.status != 'draft' or aim.previously_reported or aim.reported_at:
        _fail('reported_aim', 'Previously reported aims require a controlled historical correction')
    if aim.revision != expected_revision:
        _fail('revision_conflict', 'Aim revision has changed; reload before editing')
    before = aim_data(aim)
    validation = _validate_changes(aim, changes)
    for field, value in changes.items():
        if field in {'source_of_funding', 'restart_indicator', 'monitoring'}:
            continue
        setattr(aim, field, _date(value, field) if field in DATE_FIELDS and value else
                None if field in DATE_FIELDS else str(value or ''))
        aim.field_provenance = {**aim.field_provenance,
                                field: {'source': 'staff_correction', 'actor': actor,
                                        'reason': reason.strip(), 'at': timezone.now().isoformat()}}
    _replace_proposed_fam(aim, changes, actor)
    aim.revision += 1
    aim.updated_by = actor
    aim.save()
    episode.revision += 1
    episode.save(update_fields=('revision', 'updated_at'))
    after = aim_data(aim)
    IlrLearnerEvent.objects.create(episode=episode, aim_id=aim.pk, event_type='aim_edited',
                                   episode_revision=episode.revision, aim_revision=aim.revision,
                                   actor=actor, reason=reason.strip(), before=before, after=after)
    return {'aim': after, 'validation': validation, 'episode_revision': episode.revision}


@transaction.atomic(using='default')
def add_draft_component(learner_id: int, episode_id: uuid.UUID, *, fields: dict,
                        actor: str, reason: str) -> dict:
    if not isinstance(fields, dict) or not reason.strip():
        _fail('invalid_payload', 'Component fields and a reason are required', 400)
    episode = IlrLearnerEpisode.objects.select_for_update().filter(pk=episode_id, learner_id=learner_id).first()
    if episode is None:
        _fail('episode_not_found', 'Learner ILR episode was not found', 404)
    if episode.status != 'draft':
        _fail('reported_episode', 'Cannot add a draft aim to a reported episode')
    role = fields.get('aim_type', '3')
    if role not in ('1', '3') or (role == '1' and episode.learning_start_date):
        _fail('aim_type', 'Choose an applicable programme or component aim.', 422)
    fields = {key: value for key, value in fields.items() if key != 'aim_type'}
    if set(fields) - (AIM_EDIT_FIELDS | {'english_maths_component'}):
        _fail('protected_field', 'Aim type, parent, sequence and template pin are server-owned', 400)
    parent = IlrLearningDelivery.objects.filter(episode=episode, aim_type='1').first()
    if role == '1' and parent:
        _fail('programme_exists', 'There is already a programme aim.')
    if role == '3' and parent is None:
        _fail('programme_aim_missing', 'Programme aim must exist before a component')
    if type(fields.get('english_maths_component', False)) is not bool:
        _fail('invalid_boolean', 'English/maths indicator must be true or false', 400)
    start = (_date(fields.get('start_date'), 'Learning start date')
             if fields.get('start_date') or not episode.source_placement.get('administrative_entry') else None)
    sequence = _next_sequence(learner_id, 1)
    from .programme_settings import assessment_code, defaults
    snapshot = episode.template_version.snapshot if episode.template_version_id else defaults(episode.catalogue_programme, episode.collection_year)
    aim = IlrLearningDelivery.objects.create(
        episode=episode, learner_id=learner_id, parent_aim=parent,
        aim_type=role, aim_seq_number=sequence, learn_aim_ref='ZPROG001' if role == '1' else '',
        english_maths_component=fields.get('english_maths_component', False),
        funding_model=snapshot['funding_model'], programme_type=snapshot['programme_type'],
        standard_code=snapshot['standard_code'], start_date=start,
        created_by=actor, updated_by=actor,
        field_provenance={'start_date': {'source': 'staff_confirmed', 'actor': actor}} if start else {},
    )
    changes = {key: value for key, value in fields.items() if key != 'english_maths_component'}
    changes.setdefault('source_of_funding', snapshot['source_of_funding'])
    if role == '1' and episode.catalogue_programme_id and not changes.get('assessment_organisation'):
        changes['assessment_organisation'] = assessment_code(episode.catalogue_programme)
    validation = _validate_changes(aim, changes)
    for field, value in changes.items():
        if field in {'source_of_funding', 'restart_indicator', 'monitoring'}:
            continue
        setattr(aim, field, _date(value, field) if field in DATE_FIELDS and value else
                None if field in DATE_FIELDS else str(value or ''))
        aim.field_provenance = {**aim.field_provenance, field: {'source': 'staff_entry', 'actor': actor}}
    _replace_proposed_fam(aim, changes, actor)
    aim.save()
    episode.revision += 1
    episode.save(update_fields=('revision', 'updated_at'))
    after = aim_data(aim)
    IlrLearnerEvent.objects.create(episode=episode, aim_id=aim.pk, event_type='aim_added',
                                   episode_revision=episode.revision, aim_revision=aim.revision,
                                   actor=actor, reason=reason.strip(), after=after)
    return {'aim': after, 'validation': validation, 'episode_revision': episode.revision}


@transaction.atomic(using='default')
def remove_draft_component(learner_id: int, episode_id: uuid.UUID, aim_id: uuid.UUID, *,
                           expected_revision: int, actor: str, reason: str) -> dict:
    if not reason.strip():
        _fail('reason_required', 'A reason is required to remove a draft aim', 400)
    episode = IlrLearnerEpisode.objects.select_for_update().filter(pk=episode_id, learner_id=learner_id).first()
    if episode is None:
        _fail('episode_not_found', 'Learner ILR episode was not found', 404)
    aim = IlrLearningDelivery.objects.select_for_update().filter(pk=aim_id, episode=episode).first()
    if aim is None:
        _fail('aim_not_found', 'Learner aim was not found', 404)
    if episode.status != 'draft' or (aim.aim_type != '3' and episode.learning_start_date) or aim.previously_reported or aim.reported_at:
        _fail('protected_aim', 'Only an unreported draft component can be removed')
    if aim.revision != expected_revision:
        _fail('revision_conflict', 'Aim revision has changed; reload before removal')
    top = IlrLearningDelivery.objects.filter(learner_id=learner_id).aggregate(Max('aim_seq_number'))['aim_seq_number__max']
    if top != aim.aim_seq_number:
        _fail('sequence_protection', 'Remove later draft aims first to preserve stable sequence numbers')
    before = aim_data(aim)
    if IlrAimFam.objects.filter(aim=aim).exclude(state='proposed').exists():
        _fail('protected_fam', 'Confirmed or reported child records prevent draft aim removal')
    if (IlrAimFinancialRecord.objects.filter(aim=aim).exclude(state='draft').exists() or
            IlrAimHoursRecord.objects.filter(aim=aim).exclude(state='draft').exists() or
            IlrAimProviderMonitoring.objects.filter(aim=aim).exclude(state='draft').exists()):
        _fail('protected_child', 'Confirmed or reported child records prevent draft aim removal')
    IlrAimFinancialRecord.objects.filter(aim=aim).delete()
    IlrAimHoursRecord.objects.filter(aim=aim).delete()
    IlrAimProviderMonitoring.objects.filter(aim=aim).delete()
    IlrAimFam.objects.filter(aim=aim, state='proposed').delete()
    aim.delete()
    episode.revision += 1
    episode.save(update_fields=('revision', 'updated_at'))
    IlrLearnerEvent.objects.create(episode=episode, aim_id=aim_id, event_type='aim_removed',
                                   episode_revision=episode.revision, aim_revision=expected_revision,
                                   actor=actor, reason=reason.strip(), before=before)
    return {'episode_revision': episode.revision, 'removed_aim_id': str(aim_id)}
