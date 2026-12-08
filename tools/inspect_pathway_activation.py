"""Read-only diagnosis of the published PCP configuration and existing drafts."""
import json
from activate_delivery_session_dates import target_connection, ROOT
from django.db import transaction
from enrolment_api.wizard_layout import read_current
from programme_suitability.models import ModuleConfigurationDraft
from programme_suitability.catalog_models import CatalogDelivery, CatalogProgramme
from programme_suitability.pathway_catalogue import pcp, name_key
from programme_suitability.modules_rules import available_modules

connection = target_connection()
alias = connection.alias
with transaction.atomic(using=alias):
    with connection.cursor() as cursor:
        cursor.execute('SET TRANSACTION READ ONLY')
        cursor.execute('SET LOCAL statement_timeout = 20000')
        publication = read_current(cursor)
    programme = CatalogProgramme.objects.using(alias).get(code='PROG-PCP-L6', archived_at__isnull=True)
    definition = pcp(publication[1].get('programmeModules', {}))
    drafts = list(ModuleConfigurationDraft.objects.using(alias).all())
    deliveries = list(CatalogDelivery.objects.using(alias).filter(module__programme=programme, archived_at__isnull=True,
        group__archived_at__isnull=True, group__cohort__archived_at__isnull=True).values(
        'id', 'module_id', 'module__name', 'module_revision_id', 'group_id', 'group__name', 'group__cohort_id', 'group__cohort__name'))

def audit(config):
    return [{ 'pathway': path['id'], 'moduleId': module['id'], 'title': module['title'],
        'matchingDeliveries': [str(d['id']) for d in deliveries if name_key(d['module__name']) == name_key(module['title'])] }
        for path in config.get('pathways', []) for module in available_modules(path.get('modules', []))]

result = {'target': 'Enrolment Corner only', 'readOnly': True, 'publicationVersion': publication[0],
    'publishedHasCatalogueSnapshot': bool(definition.get('catalogueSnapshot')),
    'publishedNameMatches': audit(definition),
    'drafts': [{'actor': d.pk, 'baseVersion': d.base_version, 'updatedAt': d.updated_at.isoformat(),
        'nameMatches': audit(pcp(d.configuration))} for d in drafts], 'deliveries': deliveries}
(ROOT / 'private/pcp-pathway-activation-audit.json').write_text(json.dumps(result, default=str, indent=2), encoding='utf-8')
print(json.dumps({k: result[k] for k in ('target', 'readOnly', 'publicationVersion', 'publishedHasCatalogueSnapshot')}))
print(json.dumps({'drafts': [{'actor': d['actor'], 'baseVersion': d['baseVersion'],
    'matchingNames': [m['title'] for m in d['nameMatches'] if m['matchingDeliveries']],
    'unmatchedNames': [m['title'] for m in d['nameMatches'] if not m['matchingDeliveries']]} for d in result['drafts']],
    'cohorts': sorted({d['group__cohort__name'] for d in deliveries}),
    'actualModuleNames': sorted({d['module__name'] for d in deliveries})}))
