"""Verify protected academic code and the narrowly additive sync hooks."""
import hashlib,json,subprocess
from pathlib import Path
root=Path(__file__).resolve().parents[1]
baseline=json.loads((root/'private/personal-calendar-protected-baseline.json').read_text(encoding='utf-8'))
exceptions={'backend\\programme_suitability\\urls.py','backend\\programme_suitability\\catalog_sync.py'}
unexpected=[name for name,digest in baseline.items() if name not in exceptions and hashlib.sha256((root/name).read_bytes()).hexdigest()!=digest]
assert not unexpected,unexpected
path='backend/programme_suitability/catalog_sync.py'
original=subprocess.check_output(['git','show','HEAD:'+path],cwd=root).decode('utf-8')
current=(root/path).read_text(encoding='utf-8')
for line in [
    '            from programme_delivery_sessions.service import refresh_for_sync',
    "            comparison['session_scheduling'] = refresh_for_sync(programme)",
    '        from programme_delivery_sessions.service import refresh_for_sync',
    "        result['session_scheduling'] = refresh_for_sync(programme)",
]: current=current.replace(line+'\n','')
assert current.splitlines()==original.splitlines(),'Existing catalogue approval or safe-sync logic was altered.'
path='backend/programme_suitability/urls.py'
original=subprocess.check_output(['git','show','HEAD:'+path],cwd=root).decode('utf-8')
current=(root/path).read_text(encoding='utf-8')
for line in [
    'from personal_calendar.views import learning_calendar, sync_teaching_sessions',
    "    path('<str:kind>/<int:learner_id>/personal-learning-calendar/', learning_calendar, name='personal-learning-calendar'),",
    "    path('calendar/programmes/<uuid:programme_id>/sync-sessions/', sync_teaching_sessions, name='personal-calendar-sync-sessions'),",
]: current=current.replace(line+'\n','')
assert current.splitlines()==original.splitlines()
result={'protectedFilesChecked':len(baseline),'rplAssignmentTrainingPlanUnchanged':True,'onlyAdditiveCatalogueSyncHooks':True,
        'priorCalendarRoutesUnchanged':True}
(root/'private/delivery-sessions-protection.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps(result))
