"""Controlled PCP preferences; academic placement and decisions are read only."""
from copy import deepcopy

from django.db import transaction
from django.utils import timezone

from enrolment_api.models import ExtendedIlr, WizardKsbAssessment
from learner_api.models import EnrolmentUser
from .models import Assessment
from .modules_service import published_modules, validate_snapshot_choices, selection_complete
from .pathway_catalogue import pcp, resolve_names
from .programme_assignment import assignment_database, _existing_profile
from .programme_change import ChangeError, protections, _layout, _scope, serializable


def selected_coverage(config, choice):
    definition = pcp(config)
    path = next((p for p in definition.get('pathways', []) if p['id'] == (choice or {}).get('pathway')), {})
    ids = set(((choice or {}).get('modulesByPathway') or {}).get(path.get('id'), []))
    from .modules_rules import available_modules
    coverage = definition.get('cohortCoverage', (definition.get('catalogueSnapshot') or {}).get('coverage', {}))
    result = {}
    for module in available_modules(path.get('modules', [])):
        if module.get('isMandatory') or module['id'] in ids:
            for ksb in coverage.get(f"{path['id']}:{module['id']}", []):
                result.setdefault(ksb, []).extend(module.get('catalogueBindings', []))
    return {key: sorted({(ref['moduleId'], ref['revisionId']) for ref in refs}) for key, refs in result.items()}


def choices(kind, learner_id, data=None, actor='learner'):
    with transaction.atomic():
        row = Assessment.objects.select_for_update().get(learner_kind=kind, learner_id=learner_id)
        if row.selected_programme != 'PCP_L6' or not row.selection_confirmed_at:
            raise ChangeError('Confirm PCP before selecting a pathway.', status=400)
        using = assignment_database(row)
        source = EnrolmentUser.all_learners.using(using).select_for_update().get(pk=learner_id)
        profile = _existing_profile(source, using)
        draft = ExtendedIlr.objects.using(using).select_for_update().filter(**_scope(row)).first()
        layout, locked = _layout(row, using)
        reasons = protections(row, source, profile, draft, layout, locked, using)
        version, config = (row.modules_configuration_version, row.modules_configuration)
        if not pcp(config).get('catalogueSnapshot'):
            version, config = published_modules()
        from .cohort_pathways import learner_configuration, resolve_selection
        from .configuration import ConfigurationError
        try:
            config = learner_configuration(config, row)
        except ConfigurationError as exc:
            reasons.append(str(exc))
            config = deepcopy(config)
            pcp(config).pop('catalogueSnapshot', None)
            pcp(config)['pathways'] = []
        ready = bool(pcp(config).get('catalogueSnapshot'))
        if not ready and not reasons:
            reasons.append('The updated pathway names are awaiting publication. Your saved choices are preserved.')
        if data is None:
            return {'configuration': config, 'configurationVersion': version, 'savedSelection': row.modules_selection,
                    'selectionRevision': row.modules_revision, 'programmeChangeRevision': row.revision,
                    'selectionComplete': selection_complete(row, row.modules_selection),
                    'available': ready, 'editable': not reasons, 'reasons': reasons}
        if reasons:
            raise ChangeError(' '.join(reasons), 'PATHWAY_REVIEW_REQUIRED')
        if (not isinstance(data, dict) or set(data) - {'programme', 'pathway', 'modulesByPathway', 'configurationVersion', 'expectedRevision', 'programmeChangeRevision'}
                or type(data.get('expectedRevision')) is not int or type(data.get('programmeChangeRevision')) is not int
                or data.get('configurationVersion') != version):
            raise ChangeError('Provide the current published pathway configuration and selection revisions.', status=400)
        if data.get('expectedRevision') != row.modules_revision or data.get('programmeChangeRevision') != row.revision:
            raise ChangeError('Your pathway or assessment changed. Reload before saving.')
        choice = validate_snapshot_choices({k: v for k, v in data.items() if k not in ('expectedRevision', 'programmeChangeRevision')},
                                           version, config, complete=True)
        config = resolve_names(config, row, choice)
        config = resolve_selection(config, row, choice)
        if choice == row.modules_selection and config == row.modules_configuration:
            return {'selection': choice, 'selectionRevision': row.modules_revision, 'changed': False}
        at = timezone.now().isoformat()
        old_draft = deepcopy(draft.wizard_draft or {}) if draft else {}
        archive = serializable({'configuration': row.modules_configuration, 'configurationVersion': row.modules_configuration_version,
            'selection': row.modules_selection, 'draft': {k: old_draft.get(k) for k in ('skillsRadar', 'programmeModules', 'yourModulesProposal')},
            'radarProjection': list(WizardKsbAssessment.objects.using(using).filter(**_scope(row)).values())})
        old_snapshot = pcp(row.modules_configuration).get('catalogueSnapshot') or {}
        new_snapshot = pcp(config)['catalogueSnapshot']
        before = selected_coverage(row.modules_configuration, row.modules_selection)
        after = selected_coverage(config, choice)
        old_records = {r['id']: r for r in old_snapshot.get('records', [])}
        new_records = {r['id']: r for r in new_snapshot['records']}
        keep = {key for key, record in new_records.items() if old_records.get(key) == record
                and before.get(record['catalogueKsbId']) == after.get(record['catalogueKsbId'])}
        radar = deepcopy(old_draft.get('skillsRadar') or {})
        radar.update(assessments={k: v for k, v in radar.get('assessments', {}).items() if k in keep},
                     catalogueVersions={'PCP_L6': new_snapshot['version']})
        radar.pop('catalogueToken', None)
        row.modules_configuration, row.modules_configuration_version, row.modules_selection = config, version, choice
        row.modules_revision += 1
        row.revision += 1
        row.review = {**(row.review or {}), 'pathwayChange': {'at': at, 'pathway': choice['pathway'], 'revision': row.revision},
                      'cohortReview': {**((row.review or {}).get('cohortReview') or {}), 'status': 'pending',
                                       'current': {k: ((row.review or {}).get('programmeAssignment') or {}).get(k) for k in ('cohortId', 'cohortName')},
                                       'reason': 'pathway_changed', 'skillsRadarReviewed': False, 'yourModulesReviewed': False}}
        row.history = [*row.history, {'action': 'PATHWAY_CHANGED', 'at': at, 'actor': actor, 'archive': archive}]
        row.save(using=using)
        if not draft:
            draft = ExtendedIlr(**_scope(row), learner_name=source.username or '')
        # Preserve compatible delivery choices. Existing proposal validation will
        # reject a stale delivery, changed revision or academically invalid match.
        from enrolment_api.skills_radar.module_impact import selected_modules
        allowed = {ref['moduleId'] for m in selected_modules(row) for ref in m.get('catalogueBindings', [])}
        proposal = deepcopy(old_draft.get('yourModulesProposal'))
        if isinstance(proposal, dict):
            proposal['selections'] = [s for s in proposal.get('selections', []) if s.get('moduleId') in allowed]
        draft.wizard_draft = {**old_draft, 'skillsRadar': radar, 'programmeModules': choice,
                             'yourModulesProposal': proposal, 'programmeChangeRevision': row.revision}
        if isinstance(draft.wizard_draft.get('completedContentSteps'), dict):
            draft.wizard_draft['completedContentSteps'] = {key: value for key, value in draft.wizard_draft['completedContentSteps'].items()
                                                          if key not in {'skills-radar', 'your-modules'}}
        draft.wizard_draft.pop('programmeModulesCompletion', None)
        draft.save(using=using)
        WizardKsbAssessment.objects.using(using).filter(**_scope(row)).exclude(ksb_id__in=keep).update(
            level=None, score=None, note='', evidence_files=[], action_text='', action='', goal='', due_date=None)
        if isinstance(proposal, dict):
            from .your_modules import learner_data
            from .your_modules_proposal import context, options, required_module
            proposed = learner_data(kind, learner_id, require_layout=False)
            if proposed['status'] == 'ready':
                state = context(kind, learner_id, proposed)
                accepted = []
                if state['selectionKnown'] and state['scheduleReady']:
                    for selection in proposal['selections']:
                        if any(o['id'] == selection['deliveryId'] and required_module(o) == selection['moduleId']
                               for o in options(proposed, state, accepted)):
                            accepted.append(selection)
                draft.wizard_draft['yourModulesProposal'] = {'contextKey': state['contextKey'], 'selections': accepted,
                    'complete': len(accepted) == len(state['selectableModuleIds'])}
                draft.save(using=using, update_fields=['wizard_draft', 'updated_at'])
        # The existing calendar service archives the old snapshot and reconciles
        # only its preferences. No assignment or RPL mutation occurs here.
        from personal_calendar.models import LearningCalendar
        if LearningCalendar.objects.using(using).filter(**_scope(row)).exists():
            from personal_calendar.service import build, save
            current = build(kind, learner_id)
            if current['status'] == 'ready':
                save(kind, learner_id, {'revision': current['revision'], 'contextKey': current['contextKey'], 'action': 'reconcile'}, actor)
        return {'selection': choice, 'selectionRevision': row.modules_revision, 'changed': True}
