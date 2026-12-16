"""Skills Radar presentation of Suitability's shared read-only curriculum."""
from programme_suitability.academic_curriculum import learner_curriculum


def with_saved_levels(kind, learner_id, curriculum):
    result = {key: value for key, value in curriculum.items() if not key.startswith('_')}
    if result['status'] != 'ready':
        return result
    from enrolment_api.models import ExtendedIlr
    radar = ExtendedIlr.objects.filter(learner_kind=kind, learner_id=learner_id).values_list(
        'wizard_draft__skillsRadar', flat=True).first()
    if not isinstance(radar, dict):
        from enrolment_api.models import WizardKsbAssessment
        return {**result, 'savedLevels': dict(WizardKsbAssessment.objects.filter(
            learner_kind=kind, learner_id=learner_id, level__isnull=False).values_list('ksb_id', 'level'))}
    levels = {key: answer.get('level') for key, answer in (radar.get('assessments') or {}).items()
              if isinstance(answer, dict) and isinstance(answer.get('level'), str)}
    return {**result, 'savedLevels': levels}


def learner_module_impact(kind, learner_id, *, assessment=None, placement=None):
    return with_saved_levels(kind, learner_id, learner_curriculum(
        kind, learner_id, assessment=assessment, placement=placement))
