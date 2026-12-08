"""Read-only diagnosis of every remaining unavailable date after activation."""
import csv
import json
from pathlib import Path

import activate_delivery_session_dates as activation
from django.db import transaction
from programme_delivery_sessions import source
from programme_delivery_sessions.models import DeliverySession
from programme_suitability.catalog_models import CatalogProgramme, CatalogModuleRevision, CatalogSourceLink

ROOT = Path(__file__).resolve().parents[1]


def main():
    owner = activation.target_connection()
    data = json.loads((ROOT / 'private/delivery-dates-live-sync.json').read_text(encoding='utf-8'))
    revision_ids = sorted({d['revisionId'] for d in data['deliveries'] if d['issues']})
    pin_status = {}
    with transaction.atomic(using=owner.alias):
        with owner.cursor() as cursor:
            cursor.execute('SET TRANSACTION READ ONLY')
            table = owner.ops.quote_name(CatalogModuleRevision._meta.db_table)
            cursor.execute(f"""SELECT r.id,c.value->>'id',c.value->>'source_status'
                FROM {table} r CROSS JOIN LATERAL jsonb_array_elements(coalesce(r.source_curriculum->'weeks','[]'::jsonb)) w(value)
                CROSS JOIN LATERAL jsonb_array_elements(coalesce(w.value->'components','[]'::jsonb)) c(value)
                WHERE r.id=ANY(%s::uuid[]) AND c.value->>'type' IN ('live_session','live-session')""", (revision_ids,))
            pin_status = {(str(rev), component): status for rev, component, status in cursor.fetchall()}
    rows = list(DeliverySession.objects.values('delivery_id', 'source_module_id', 'source_component_id', 'component_id'))
    linked_sources = {str(row['delivery_id']): row['source_module_id'] for row in rows}
    source_links = {str(row.local_record_id): row.source_entity_id for row in CatalogSourceLink.objects.filter(local_entity_type='module_delivery', source_system='lms')}
    output = []
    for programme in CatalogProgramme.objects.filter(source_system='lms').order_by('code'):
        raw = source.read(programme.external_id)
        components = raw['components']
        for delivery in [d for d in data['deliveries'] if d['programmeId'] == str(programme.pk)]:
            sid = linked_sources.get(delivery['deliveryId']) or source_links.get(delivery['deliveryId'])
            for issue in delivery['issues']:
                component = issue.get('componentId')
                candidates = [c for c in components if c['module_catalogue_id'] == sid
                              and (c['id'] == component or c.get('copied_from_id') == component)] if component else []
                statuses = sorted({c['status'] for c in candidates})
                dates = sorted({str(c.get('saved_date')) for c in candidates if c.get('saved_date')})
                explanation = issue['reason']
                if explanation == 'lms_date_missing_or_invalid':
                    explanation = 'lms_sessionDate_empty' if not dates else 'lms_sessionDate_invalid'
                output.append({'programme': delivery['programme'], 'cohort': delivery['cohort'], 'group': delivery['group'],
                    'module': delivery['module'], 'deliveryId': delivery['deliveryId'], 'week': issue.get('week'),
                    'componentId': component, 'pinnedStatus': pin_status.get((delivery['revisionId'], component)),
                    'sourceStatuses': ', '.join(statuses), 'sourceSavedDates': ', '.join(dates),
                    'reason': explanation, 'sourceDetail': issue})
    counts = {}
    for row in output: counts[row['reason']] = counts.get(row['reason'], 0) + 1
    result = {'reasons': counts, 'rows': output, 'lmsReadOnly': True, 'noDataChanged': True}
    (ROOT / 'private/delivery-dates-unavailable-diagnosis.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    with (ROOT / 'private/delivery-dates-unavailable-diagnosis.csv').open('w', newline='', encoding='utf-8-sig') as stream:
        fields = ['programme', 'cohort', 'group', 'module', 'deliveryId', 'week', 'componentId', 'pinnedStatus', 'sourceStatuses', 'sourceSavedDates', 'reason']
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore')
        writer.writeheader(); writer.writerows(output)
    print(json.dumps({'unavailableReasons': counts, 'activePinnedMissing': sum(r['pinnedStatus'] == 'active' for r in output),
                      'inactivePinnedMissing': sum(r['pinnedStatus'] == 'inactive' for r in output)}))
    owner.close()


if __name__ == '__main__': main()
