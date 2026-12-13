"""Fresh-process read of synthetic local assignments, including after restart."""
import os,sys,json,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
os.environ['DJANGO_SETTINGS_MODULE']='personal_calendar.postgres_test_settings'
import django
django.setup()
from django.db import connection
from programme_suitability.catalog_models import CatalogGroup,CatalogDelivery
config=connection.settings_dict
assert config['HOST']=='127.0.0.1' and str(config['PORT'])=='55439' and config['NAME']=='occurrence_isolated'
rows=[]
for model,field in ((CatalogGroup,'local_skills_coach_id'),(CatalogDelivery,'local_tutor_id')):
    rows += [(model._meta.db_table,str(row.pk),str(getattr(row,field)),row.staff_assignment_revision,row.staff_assignment_history)
             for row in model.objects.exclude(**{field:None}).order_by('pk')]
assert len(rows)==2, 'Expected one synthetic saved group and one saved delivery.'
digest=hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()
path=ROOT/'private/staff-assignment-verification/restart-proof.json'
previous=json.loads(path.read_text()) if path.exists() else None
if previous:assert previous['digest']==digest, 'Assignment/history changed across process/database restart.'
result={'scope':'synthetic loopback PostgreSQL only','savedAssignments':len(rows),'digest':digest,'matchedPreviousProcess':bool(previous)}
path.write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps(result))
