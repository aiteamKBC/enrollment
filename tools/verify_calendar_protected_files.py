"""Assert that protected academic files retain the recorded pre-change bytes."""
import hashlib
import json
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[1]
baseline = json.loads((root / 'private/personal-calendar-protected-baseline.json').read_text(encoding='utf-8'))
changed = [name for name, digest in baseline.items() if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest]
allowed = {'backend\\programme_suitability\\urls.py', 'backend\\programme_suitability\\catalog_sync.py'}
assert set(changed) <= allowed, changed
subprocess.run([__import__('sys').executable, str(root / 'tools/verify_delivery_sessions_protection.py')], cwd=root, check=True)
relative = 'backend/programme_suitability/urls.py'
original = subprocess.check_output(['git', 'show', 'HEAD:' + relative], cwd=root).decode('utf-8')
current = (root / relative).read_text(encoding='utf-8')
for line in [
    'from personal_calendar.views import learning_calendar, sync_teaching_sessions',
    "    path('<str:kind>/<int:learner_id>/personal-learning-calendar/', learning_calendar, name='personal-learning-calendar'),",
    "    path('calendar/programmes/<uuid:programme_id>/sync-sessions/', sync_teaching_sessions, name='personal-calendar-sync-sessions'),",
]:
    current = current.replace(line + '\n', '')
assert current.splitlines() == original.splitlines(), 'Unexpected academic URL modification.'
relative = 'frontend/src/pages/users/wizard/steps/YourModules.tsx'
original = subprocess.check_output(['git', 'show', 'HEAD:' + relative], cwd=root).decode('utf-8')
current = (root / relative).read_text(encoding='utf-8')
current = current.replace("import { PersonalLearningCalendar } from '@/features/personal-calendar/PersonalLearningCalendar';\n", '')
current = current.replace("    <PersonalLearningCalendar kind={isCommercial ? 'commercial' : 'apprenticeship'} learnerId={userId}\n      refreshKey={JSON.stringify(proposal)} paused={Boolean(pendingSave || savingSelection || selectionSaveError)} readOnly={readOnly} />\n", '')
assert current.splitlines() == original.splitlines(), 'Existing Your Modules logic changed.'
result = {'protectedFilesChecked': len(baseline), 'academicLogicUnchanged': True,
          'onlyAdditiveAcademicUrlRouting': True, 'existingYourModulesLogicUnchanged': True}
(root / 'private/personal-calendar-protected-results.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
print(json.dumps(result))
