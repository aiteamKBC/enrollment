"""Skills Radar presentation of Suitability's shared read-only curriculum."""
from programme_suitability.academic_curriculum import learner_curriculum
from .catalogue import CatalogueError, PROGRAMMES
from .screening import DEFAULT_RULE, screen_module
from .service import historical


def with_saved_levels(kind, learner_id, curriculum, *, radar=None):
    result = {key: value for key, value in curriculum.items() if not key.startswith('_')}
    if result['status'] != 'ready':
        return result
    from enrolment_api.models import ExtendedIlr
    if radar is None:
        radar = ExtendedIlr.objects.filter(learner_kind=kind, learner_id=learner_id).values_list(
            'wizard_draft__skillsRadar', flat=True).first()
    if not isinstance(radar, dict):
        from enrolment_api.models import WizardKsbAssessment
        return {**result, 'savedLevels': dict(WizardKsbAssessment.objects.filter(
            learner_kind=kind, learner_id=learner_id, level__isnull=False).values_list('ksb_id', 'level'))}
    levels = {key: answer.get('level') for key, answer in (radar.get('assessments') or {}).items()
              if isinstance(answer, dict) and isinstance(answer.get('level'), str)}
    programme = result.get('programmeId')
    pins = radar.get('catalogueVersions') or {}
    if (programme in PROGRAMMES and isinstance(pins, dict) and pins.get(programme) and
            any(answer_id.startswith(f'radar:{programme}:') for answer_id in levels)):
        try:
            catalogue = historical(programme, pins[programme])
        except CatalogueError:
            return {**result, 'savedLevels': levels, 'catalogueAnswerIds': None}
        result['catalogueAnswerIds'] = {str(ksb['catalogueKsbId']): ksb['id'] for ksb in catalogue['records']
                                       if ksb.get('catalogueKsbId')}
    return {**result, 'savedLevels': levels}


def learner_module_impact(kind, learner_id, *, assessment=None, placement=None, radar=None):
    return with_saved_levels(kind, learner_id, learner_curriculum(
        kind, learner_id, assessment=assessment, placement=placement), radar=radar)


def screening_payload(impact, rule):
    catalogue_ids = impact.get('catalogueAnswerIds', {})
    levels = impact.get('savedLevels')
    return {**{key: value for key, value in impact.items() if key != 'catalogueAnswerIds'},
            **{key: rule[key] for key in DEFAULT_RULE},
            'modules': [{**module, 'screening': screen_module(module, levels, rule, catalogue_ids)
                         if levels is not None and catalogue_ids is not None else
                         {'status': 'unavailable', 'qualifyingCodes': []}} for module in impact.get('modules', [])]}
