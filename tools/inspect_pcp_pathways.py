"""Read-only Enrolment catalogue/publication audit; no LMS connections or writes."""
import json
from pathlib import Path
from activate_delivery_session_dates import target_connection, ROOT
from django.db import transaction
from programme_suitability.catalog_models import CatalogProgramme, CatalogModule, CatalogKsb, CatalogDelivery
from enrolment_api.wizard_layout import read_current

connection = target_connection()
alias = connection.alias
with transaction.atomic(using=alias):
    with connection.cursor() as cursor:
        cursor.execute('SET TRANSACTION READ ONLY')
        cursor.execute('SET LOCAL statement_timeout = 20000')
        publication = read_current(cursor)
    programme = CatalogProgramme.objects.using(alias).get(code='PROG-PCP-L6', archived_at__isnull=True)
    modules = list(CatalogModule.objects.using(alias).filter(programme=programme, archived_at__isnull=True).values(
        'id', 'name', 'external_id', 'lms_source_type', 'lms_source_id'))
    ksbs = list(CatalogKsb.objects.using(alias).filter(programme=programme, archived_at__isnull=True).values(
        'id', 'code', 'kind', 'description', 'standard', 'standard_version'))
    config = publication[1].get('programmeModules', {}) if publication else {}
    pcp = next((p for p in config.get('programmes', []) if p['id'] == 'PCP_L6'), None)
    result = {'target': 'Enrolment Corner only', 'readOnly': True, 'programmeId': str(programme.pk),
        'publicationVersion': publication[0] if publication else None, 'pathways': pcp,
        'modules': modules, 'ksbs': ksbs,
        'deliveries': list(CatalogDelivery.objects.using(alias).filter(module__programme=programme, archived_at__isnull=True).values(
            'id', 'module_id', 'module_revision_id', 'group_id', 'group__cohort_id'))}
(ROOT / 'private/pcp-pathways-source-audit.json').write_text(json.dumps(result, default=str, indent=2), encoding='utf-8')
print(json.dumps({'programmeId': str(programme.pk), 'moduleCount': len(modules), 'ksbCount': len(ksbs),
    'publicationVersion': result['publicationVersion'], 'pathwayRules': [{k: p.get(k) for k in ('id','targetCredits','requiredOptionalModulesCount')} for p in (pcp or {}).get('pathways', [])],
    'moduleNames': [m['name'] for m in modules]}))
