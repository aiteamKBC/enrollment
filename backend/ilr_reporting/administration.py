"""Initialise ordinary learner episodes once, without asserting commencement."""
import uuid

from django.db import transaction

from learner_api.models import EnrolmentUser
from programme_suitability.catalog_models import CatalogProgramme
from programme_suitability.learner_ilr_models import IlrLearnerEpisode, IlrLearnerEvent, IlrLearningDelivery, IlrAimFam
from programme_suitability.phase4b_models import IlrReportingRevision
from .admin_preview import learner_admin_preview
from .learner_repository import _fail, list_episodes
from .programme_settings import assessment_code, defaults, standard_code
from .rules import aim_reference_issues, validate_aim
from .template_repository import current_draft


@transaction.atomic
def admin_records(learner_id, year, actor):
    learner = EnrolmentUser.all_learners.using('default').select_for_update().only('id', 'uuid').filter(pk=learner_id).first()
    if not learner or not learner.uuid:
        _fail('learner_identity', 'A stable learner identity is required.', 404)
    episodes = list_episodes(learner_id)
    current = [e for e in episodes if e['collection_year'] == year]
    preview = learner_admin_preview(learner_id, year, recorded_start=current[0]['learning_start_date'] if len(current) == 1 else None)
    placement = preview['placement']
    link_existing = (len(current) == 1 and placement and not current[0]['catalogue_programme_id']
                     and current[0]['source_placement'].get('administrative_entry'))
    if (not episodes or link_existing) and not IlrReportingRevision.objects.filter(profile__learner_id=learner_id).exists():
        programme = CatalogProgramme.objects.get(pk=placement['programme_id']) if placement else None
        if link_existing:
            episode = IlrLearnerEpisode.objects.select_for_update().get(pk=current[0]['id'])
            episode.catalogue_programme = programme
            episode.revision += 1
            episode.save(update_fields=('catalogue_programme', 'revision', 'updated_at'))
        else:
            episode = IlrLearnerEpisode.objects.create(
                learner_id=learner_id, learner_uuid=learner.uuid, catalogue_programme=programme,
                collection_year=year, episode_number=1, idempotency_key=uuid.uuid4(),
                source_placement={'administrative_entry': True}, created_by=actor)
        if programme:
            _apply_programme(episode, programme, preview['template'], actor, bool(link_existing))
        IlrLearnerEvent.objects.create(
            episode=episode, event_type='programme_linked' if link_existing else 'admin_initialised',
            episode_revision=episode.revision, actor=actor, after={'programme': str(programme.pk) if programme else None})
        episodes = list_episodes(learner_id)
        current = [episode for episode in episodes if episode['collection_year'] == year]
    from .approved_sync import approved_source_conflicts, sync_approved_draft
    if sync_approved_draft(learner_id, actor):
        episodes = list_episodes(learner_id)
        current = [episode for episode in episodes if episode['collection_year'] == year]
    from .identity_verification import episode_identity
    preview['identity_verification'] = episode_identity(learner_id)
    preview['validation'] = entry_issues(current, year) + approved_source_conflicts(learner_id, year)
    return {'episodes': episodes, 'preview': preview}


def _apply_programme(episode, programme, published, actor, linking):
    year = episode.collection_year
    standard = standard_code(programme)
    registration = assessment_code(programme)
    existing = list(episode.aims.select_for_update()) if linking else []
    parent = next((aim for aim in existing if aim.aim_type == '1'), None)
    for aim in existing:
        changed = []
        if standard and not aim.standard_code:
            aim.standard_code = standard
            changed.append('standard_code')
        if (aim == parent and registration and not aim.assessment_organisation
                and 'assessment_organisation' not in aim.field_provenance):
            aim.assessment_organisation = registration
            changed.append('assessment_organisation')
        if changed:
            aim.revision += 1
            aim.updated_by = actor
            aim.save(update_fields=[*changed, 'revision', 'updated_by', 'updated_at'])
    # Never re-create a removed aim or substitute a learner's own component.
    if linking and (len(existing) > 1 or IlrLearnerEvent.objects.filter(episode=episode, event_type='aim_removed').exists()):
        return
    template = (published or {}).get('snapshot')
    if not template:
        saved = current_draft(programme.pk, year)
        components = (saved['template'].get('component_aims') or []) if saved else []
        component = components[0].get('learn_aim_ref') if components else None
        template = defaults(programme, year, component)
    for sequence, row in enumerate([template['programme_aim'], *template['component_aims']], 1):
        if parent and sequence == 1:
            continue
        aim = IlrLearningDelivery.objects.create(
            episode=episode, learner_id=episode.learner_id, parent_aim=parent, aim_seq_number=sequence,
            aim_type=row['aim_type'], learn_aim_ref=row['learn_aim_ref'],
            english_maths_component=row.get('english_maths_component', False),
            funding_model=template['funding_model'], programme_type=template['programme_type'],
            standard_code=standard, completion_status='1',
            assessment_organisation=registration if parent is None else '',
            created_by=actor, updated_by=actor,
            field_provenance={'defaults': {'source': 'programme', 'version': (published or {}).get('version')}})
        IlrAimFam.objects.create(aim=aim, fam_type='SOF', fam_code=template['source_of_funding'], source='programme_default')
        for item in template.get('delivery_monitoring_defaults', []):
            if item['scope'] in ('all_aims', 'components' if parent else 'programme'):
                IlrAimFam.objects.create(aim=aim, fam_type='LDM', fam_code=item['code'],
                                         evidence=item['initiative_evidence'], source='programme_default')
        if parent is None:
            parent = aim


def provisional_aim_issues(aim, year):
    if aim.get('start_date'):
        return []
    return [{**item, 'message': f"{aim['learn_aim_ref']} at the start of the collection year: {item['message']}"}
            for item in aim_reference_issues(aim, start_date=year[:4] + '-08-01')
            if item['code'] == 'lars_applicability']


def entry_issues(episodes, year):
    issues = []
    if not episodes or any(not e['learning_start_date'] for e in episodes):
        issues.append('Confirm actual learning commencement before reporting.')
    for episode in episodes:
        if not {'1', '3'} <= {a['aim_type'] for a in episode['aims']}:
            issues.append('Record the programme and component learning aims.')
        for aim in episode['aims']:
            result = validate_aim({**aim, 'collection_year': year}, stage='submission')
            issues.extend(item['message'] for item in provisional_aim_issues(aim, year))
            for item in result['issues']:
                if item['severity'] == 'error':
                    issues.append(f"Aim {aim.get('aim_seq_number', '?')} · {item['path'].replace('_', ' ')} — {item['message']}")
            for row in aim.get('provider_monitoring_records', []):
                if not row.get('value'):
                    issues.append('Complete the provider monitoring value.')
            for row in aim.get('financial_records', []):
                if not row.get('evidence'):
                    issues.append('Record evidence for the learner financial record.')
    return issues


@transaction.atomic
def save_identity(learner_id, episode_id, revision, changes, actor, can_edit_uln):
    from enrolment_api.plr_uln import reserve_uln, valid_uln
    from enrolment_api.plr_uln_storage import read_uln, write_uln_in_transaction
    from programme_suitability.phase4b_models import IlrLearnerReportingProfile
    from .identity_verification import save_identity_verification
    from .learner_repository import edit_draft_aim
    from .phase4b_service import _aliases

    _aliases()
    if not isinstance(changes, dict) or set(changes) - {'uln', 'expected_uln', 'postcode', 'verification', 'reason'}:
        _fail('identity', 'Supply only editable identity fields.', 400)
    reason = changes.get('reason')
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
        _fail('reason', 'Record a concise reason for this change.', 400)
    if 'uln' in changes:
        if not can_edit_uln:
            _fail('uln_permission', 'Enrolment administrator permission required.', 403)
        if not isinstance(changes['uln'], str) or not valid_uln(changes['uln']):
            _fail('uln', 'Use a ten-digit ULN or clear the field.', 400)
        reserve_uln(changes['uln'], learner_id, using='default')
    learner = EnrolmentUser.all_learners.using('default').select_for_update().only('uuid').filter(pk=learner_id).first()
    if not learner:
        _fail('learner_identity', 'Learner not found.', 404)
    episode = IlrLearnerEpisode.objects.select_for_update().filter(
        pk=episode_id, learner_id=learner_id, learner_uuid=learner.uuid, status='draft').first()
    if not episode or episode.revision != revision or IlrReportingRevision.objects.filter(profile__learner_id=learner_id).exists():
        _fail('stale_identity', 'The learner record changed. Reload before saving.')
    if 'uln' in changes:
        before = read_uln('apprenticeship', learner_id, using='default')
        if before != changes.get('expected_uln'):
            _fail('stale_uln', 'The existing ULN has changed. Reload before saving.')
        write_uln_in_transaction('apprenticeship', learner_id, changes['uln'], using='default')
        IlrLearnerEvent.objects.create(episode=episode, event_type='uln_updated', actor=actor,
            episode_revision=revision, reason=reason, before={'uln': before}, after={'uln': changes['uln']})
    if 'verification' in changes:
        if not isinstance(changes['verification'], dict):
            _fail('verification', 'Invalid verification details.', 400)
        profile = IlrLearnerReportingProfile.objects.filter(learner_id=learner_id, collection_year=episode.collection_year).first()
        save_identity_verification(profile, values=changes['verification'], actor=actor, reason=reason,
                                   learner_id=learner_id, year=episode.collection_year)
    if 'postcode' in changes:
        postcode = changes['postcode']
        if not isinstance(postcode, str) or len(postcode) > 8:
            _fail('postcode', 'Enter a valid delivery postcode.', 400)
        aims = list(episode.aims.all())
        if not aims or len({a.delivery_postcode for a in aims}) > 1:
            _fail('postcode', 'Add a learning aim first or edit differing delivery locations individually.')
        for aim in aims:
            edit_draft_aim(learner_id, episode.id, aim.id, expected_revision=aim.revision,
                           changes={'delivery_postcode': postcode.strip().upper()}, actor=actor, reason=reason)
    else:
        episode.revision += 1
        episode.save(update_fields=('revision', 'updated_at'))
    return {'saved': True}
