"""Check formal academic code against HEAD and the earlier preserved baseline."""
import hashlib
import json
from pathlib import Path
import subprocess

root = Path(__file__).resolve().parents[1]
baseline = json.loads((root / 'private/personal-calendar-protected-baseline.json').read_text())
allowed = {'backend\\programme_suitability\\urls.py', 'backend\\programme_suitability\\catalog_sync.py',
           'backend\\programme_suitability\\modules_configuration.py', 'backend\\programme_suitability\\modules_views.py',
           'backend\\programme_suitability\\your_modules.py'}
changed = [name for name, digest in baseline.items() if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest]
assert set(changed) <= allowed, changed
protected = ['programme_suitability/' + name for name in (
    'selection.py', 'programme_assignment.py', 'enrolment_catalogue.py', 'allocation_service.py',
    'approved_plan.py', 'modules_service.py', 'modules_rules.py', 'rpl_report.py', 'rpl_review.py',
    'your_modules_proposal.py', 'catalog_models.py', 'catalog_import_storage.py', 'catalog_lms.py')]
protected += ['enrolment_api/skills_radar/screening.py']
paths = ['backend/' + name for name in protected]
paths.append('frontend/src/features/programme-suitability/skills-radar/moduleImpact.ts')
for relative in paths:
    expected = subprocess.check_output(['git', 'show', f'HEAD:{relative}'], cwd=root).decode('utf-8')
    assert (root / relative).read_text(encoding='utf-8').splitlines() == expected.splitlines(), relative
assert not subprocess.check_output(['git', 'diff', '--name-only', '--', 'backend/*/migrations'], cwd=root).strip()
result = {'earlierBaselineFilesChecked': len(baseline), 'allowedReadProjectionAndRoutingChanges': changed,
          'protectedFilesEqualToHead': paths, 'formalRplAssignmentTrainingPlanUnchanged': True,
          'potentialPriorLearningAlgorithmAndThresholdsUnchanged': True, 'noPathwayMigrationRequired': True}
(root / 'private/pcp-protected-results.json').write_text(json.dumps(result, indent=2))
print(json.dumps(result))
