"""Verify all pre-existing academic implementations, allowing bounded guards."""
import hashlib
import json
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[1]
baseline = json.loads((root / 'private/personal-calendar-protected-baseline.json').read_text())
exceptions = {'backend\\programme_suitability\\urls.py', 'backend\\programme_suitability\\catalog_sync.py', 'backend\\enrolment_api\\extended_ilr.py'}
changed = [name for name, digest in baseline.items() if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest]
assert set(changed) <= exceptions, changed
guard = '''                    from programme_suitability.programme_change import stale_draft_message
                    stale = stale_draft_message(kind, int(learner_id), draft)
                    if stale:
                        return _error(stale, 409)
'''
path = root / 'backend/enrolment_api/extended_ilr.py'
original = subprocess.check_output(['git', 'show', 'HEAD:backend/enrolment_api/extended_ilr.py'], cwd=root).decode('utf-8')
assert path.read_text(encoding='utf-8').replace(guard, '').splitlines() == original.splitlines(), 'Only the stale-generation guard may extend wizard persistence.'
for relative in ('backend/programme_suitability/selection.py', 'backend/programme_suitability/programme_assignment.py',
    'backend/programme_suitability/enrolment_catalogue.py', 'backend/programme_suitability/allocation_service.py',
    'backend/programme_suitability/approved_plan.py', 'backend/programme_suitability/modules_service.py',
    'backend/programme_suitability/rpl_report.py', 'backend/programme_suitability/rpl_review.py',
    'backend/personal_calendar/requirements.py', 'backend/personal_calendar/scheduling.py',
    'frontend/src/features/programme-suitability/modules/ProgrammeModulesCard.tsx'):
    if relative.startswith('backend/personal_calendar'):
        # These completed, uncommitted calendar files have no HEAD counterpart.
        continue
    expected = subprocess.check_output(['git', 'show', f'HEAD:{relative}'], cwd=root)
    assert (root / relative).read_text(encoding='utf-8').splitlines() == expected.decode('utf-8').splitlines(), relative
result = {'protectedAcademicFiles': len(baseline), 'rplAssignmentTrainingPlanAndCohortAlgorithmsUnchanged': True,
          'existingPcpPreferenceServiceUnchanged': True, 'wizardSaveOnlyAddsGenerationGuard': True,
          'noProgrammeChangeMigrations': not list((root / 'backend/programme_suitability/migrations').glob('*programme_change*'))}
(root / 'private/programme-change-protection.json').write_text(json.dumps(result, indent=2))
print(json.dumps(result))
