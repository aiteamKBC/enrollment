"""Apply the migration and save real source scheduling in memory only."""
import json,os,sys
from pathlib import Path
from unittest.mock import patch
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'backend'))
os.environ['DJANGO_SETTINGS_MODULE']='programme_delivery_sessions.test_settings'
os.environ['CURRICULUM_WARM']='0'
os.environ['ENGLAND_HOLIDAY_AUTO_SYNC']='0'
import django
django.setup()
from django.db import connection
from django.utils import timezone
from programme_delivery_sessions.test_runner import DeliveryRunner
from programme_delivery_sessions import service
from programme_delivery_sessions.models import DeliverySession
from programme_suitability.catalog_models import CatalogProgramme,CatalogCohort,CatalogGroup,CatalogModule,CatalogModuleRevision,CatalogDelivery,CatalogSourceLink
from enrollment_service.lms_catalogue_source import SOURCE_BRANCH_ID,SOURCE_PROJECT_ID

assert connection.vendor=='sqlite' and connection.settings_dict['NAME']==':memory:'
runner=DeliveryRunner(verbosity=0)
runner.setup_test_environment(); database_state=runner.setup_databases()
try:
    data=json.loads((root/'private/delivery-sessions-actual-source.json').read_text(encoding='utf-8'))
    raw=json.loads((root/'private/delivery-session-source-PROG-ME-L4.json').read_text(encoding='utf-8'))
    saved=data['schedule']['records']; first=saved[0]
    source_module=next(m for m in raw['modules'] if m['module_catalogue_id']==first['source_module_id'])
    programme=CatalogProgramme.objects.create(id=first['programme_id'],name=data['programme'],code=source_module['programme_id'],level=4,total_cost=0,epa_cost=0,source_system='lms',external_id=source_module['programme_id'])
    CatalogSourceLink.objects.create(source_system='lms',source_project_id=SOURCE_PROJECT_ID,source_branch_id=SOURCE_BRANCH_ID,
        source_entity_type='programme',source_entity_id=programme.external_id,local_entity_type='programme',local_record_id=programme.pk,accepted_fingerprint='a'*64,last_synced_at=timezone.now())
    cohort=CatalogCohort.objects.create(id=first['cohort_id'],programme=programme,name=data['cohort'],start_date='2027-01-01',training_end_date='2028-01-31',external_id=source_module['cohort_id'])
    group=CatalogGroup.objects.create(id=first['group_id'],cohort=cohort,name=data['group'],external_id=source_module['group_id'])
    pin=data['delivery']['curriculum']
    module=CatalogModule.objects.create(programme=programme,name=data['module'],weeks=len(pin['source_curriculum']['weeks']),external_id=source_module['module_catalogue_id'])
    revision=CatalogModuleRevision.objects.create(id=pin['id'],module=module,number=pin['number'],name=data['module'],weeks=module.weeks,
        source_curriculum=pin['source_curriculum'],ksbs=pin['ksbs'],weekly_topics=pin['weekly_topics'])
    delivery=CatalogDelivery.objects.create(id=data['delivery']['id'],group=group,module=module,module_revision=revision,start_date=data['delivery']['start_date'])
    protected=list(CatalogModuleRevision.objects.values())
    with patch('programme_delivery_sessions.service.read',return_value=raw):
        one=service.sync(programme); before=set(DeliverySession.objects.values_list('id',flat=True)); two=service.sync(programme)
    assert before==set(DeliverySession.objects.values_list('id',flat=True))
    assert protected==list(CatalogModuleRevision.objects.values())
    stored=service.get_schedule(delivery)
    expected={(r['component_id'],r['occurrence_id'],r['delivery_date']) for r in saved}
    actual={(r['component_id'],r['occurrence_id'],str(r['delivery_date'])) for r in stored['records']}
    assert actual==expected
    result={'engine':'isolated in-memory SQLite','migrationAppliedOnlyInIsolation':True,'realSourceRecordsStored':len(actual),
        'repeatSyncStableIdentities':True,'pinnedRevisionUnchanged':True,'liveWrites':False}
    (root/'private/delivery-sessions-storage-rehearsal.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))
finally:
    runner.teardown_databases(database_state); runner.teardown_test_environment()
