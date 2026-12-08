"""Real source projection and migration-plan verification; all databases READ ONLY.

Exports actual source-backed UI evidence without applying a live migration.
"""
import hashlib
import json
import os
import sys
import uuid
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'backend'))
os.environ['DJANGO_SETTINGS_MODULE']='enrollment_service.settings'
os.environ['CURRICULUM_WARM']='0'
os.environ['ENGLAND_HOLIDAY_AUTO_SYNC']='0'
import django
django.setup()
from django.db import connection,transaction
from django.db.migrations.executor import MigrationExecutor
from programme_suitability.catalog_models import CatalogProgramme
from programme_delivery_sessions import source,service

env_before=hashlib.sha256((root/'backend/.env').read_bytes()).hexdigest()
if connection.settings_dict['HOST']!='ep-delicate-lab-aqejxa89-pooler.c-8.us-east-1.aws.neon.tech':
    raise RuntimeError('Enrolment target mismatch; stopped.')
evidence={'lmsBranch':'lms-ideal-architecture','readOnly':True,'programmes':[],'referenceDateComparison':[],'liveWrites':False}
preview=None
with transaction.atomic():
    with connection.cursor() as cur: cur.execute('SET TRANSACTION READ ONLY')
    executor=MigrationExecutor(connection)
    evidence['migrationPlan']=[{'app':m.app_label,'name':m.name,'backwards':backwards,'operations':[o.__class__.__name__ for o in m.operations]} for m,backwards in executor.migration_plan([('programme_delivery_sessions','0001_initial')])]
    for programme in CatalogProgramme.objects.filter(source_system='lms',archived_at__isnull=True).order_by('code'):
        entries=list(service.deliveries(programme))
        try: raw=source.read(programme.external_id)
        except source.SourceUnavailable as error:
            evidence['programmes'].append({'programme':programme.code,'error':error.code,'missing':error.missing}); continue
        records,unmapped=service.collect(programme,raw,entries)
        evidence['programmes'].append({'programme':programme.code,'deliveries':len(entries),'mappedDeliveries':len({str(r['delivery_id']) for r in records}),
            'groups':len({str(r['group_id']) for r in records}),'records':len(records),'occurrences':len(raw['occurrences']),
            'pinnedComponentsMatched':len({r['component_id'] for r in records if r['component_id']}),'unmappedDeliveries':unmapped})
        selected=next((d for d in entries if d.module.name=='Marketing Impact and Planning' and d.group.cohort.name=='Feb 2027' and d.group.name=='Group 1'),None)
        if selected:
            selected_rows=[r for r in records if r['delivery_id']==selected.pk]
            expected=['2027-02-02','2027-02-09','2027-02-16','2027-02-23','2027-03-02','2027-03-09']
            for week,wanted in enumerate(expected,1):
                matched=[r for r in selected_rows if r['week_number']==week]
                evidence['referenceDateComparison'].append({'week':week,'expected':wanted,'actual':[str(r['delivery_date']) for r in matched],
                    'matched':any(str(r['delivery_date'])==wanted for r in matched),'basis':sorted({r['date_basis'] for r in matched})})
            pinned=selected.module_revision
            preview={'programme':programme.name,'cohort':selected.group.cohort.name,'group':selected.group.name,'module':selected.module.name,
                'delivery':{'id':str(selected.pk),'group_id':str(selected.group_id),'curriculum':{'id':str(pinned.pk),'number':pinned.number,
                    'weekly_topics':pinned.weekly_topics,'ksbs':pinned.ksbs,'source_curriculum':pinned.source_curriculum},
                    'start_date':str(selected.start_date),'end_date':str(selected.end_date)},
                'schedule':{'state':'ready','delivery_id':str(selected.pk),'curriculum_revision_id':str(pinned.pk),'records':[
                    {**r,'id':str(uuid.uuid5(uuid.NAMESPACE_URL,str(r['delivery_id'])+r['source_key']))} for r in selected_rows]}}
        # Keep all raw source data private for isolated migration/storage rehearsal.
        (root/f'private/delivery-session-source-{programme.code}.json').write_text(json.dumps(raw,default=str),encoding='utf-8')
evidence['originalEnvUnchanged']=env_before==hashlib.sha256((root/'backend/.env').read_bytes()).hexdigest()
(root/'private/delivery-session-verification.json').write_text(json.dumps(evidence,indent=2,default=str),encoding='utf-8')
if preview:
    (root/'private/delivery-sessions-actual-source.json').write_text(json.dumps(preview,default=str),encoding='utf-8')
print(json.dumps(evidence,default=str))
