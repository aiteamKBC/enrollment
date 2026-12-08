import uuid
from django.db import connection, transaction, DatabaseError
from django.db.migrations.recorder import MigrationRecorder
from django.utils import timezone
from enrollment_service.lms_catalogue_source import SOURCE_BRANCH_ID, SOURCE_PROJECT_ID, canonical_fingerprint
from programme_suitability.catalog_models import CatalogDelivery, CatalogSourceLink
from .models import DeliverySession, ProgrammeScheduleSync
from .source import read, SourceUnavailable
from .projection import project, INACTIVE, text


def ready():
    recorder = MigrationRecorder(connection)
    return recorder.has_table() and recorder.migration_qs.filter(app='programme_delivery_sessions',name='0001_initial').exists()


def scope(delivery):
    return (str(delivery.module.programme_id),str(delivery.group.cohort_id),str(delivery.group_id),str(delivery.module_revision_id),
            delivery.group.cohort.external_id,delivery.group.external_id,delivery.module.external_id,
            canonical_fingerprint(delivery.module_revision.source_curriculum))


def deliveries(programme):
    return CatalogDelivery.objects.filter(module__programme=programme,archived_at__isnull=True).select_related('module','module_revision','group__cohort')


def collect(programme, snapshot, records):
    source_modules = {m['module_catalogue_id']:m for m in snapshot['modules'] if text(m.get('status')).lower() not in INACTIVE}
    links = {str(l.local_record_id):l.source_entity_id for l in CatalogSourceLink.objects.filter(
        source_system='lms',source_project_id=SOURCE_PROJECT_ID,source_branch_id=SOURCE_BRANCH_ID,
        local_entity_type='module_delivery',local_record_id__in=[d.pk for d in records],source_entity_type='module_delivery')}
    output, unmapped = [], []
    for delivery in records:
        module_id = links.get(str(delivery.pk)) or delivery.external_id or delivery.module.external_id
        source = source_modules.get(module_id)
        if (not source or source['programme_id']!=programme.external_id or not delivery.group.external_id or not delivery.group.cohort.external_id
            or source['cohort_id']!=delivery.group.cohort.external_id or source['group_id']!=delivery.group.external_id):
            unmapped.append(str(delivery.pk)); continue
        for row in project(snapshot,source,delivery.module_revision.source_curriculum):
            output.append({**row,'programme_id':programme.pk,'cohort_id':delivery.group.cohort_id,'group_id':delivery.group_id,
                'delivery_id':delivery.pk,'curriculum_revision_id':delivery.module_revision_id})
    return output, unmapped


def sync(programme):
    started_at = timezone.now()
    mapping = CatalogSourceLink.objects.filter(source_system='lms',source_project_id=SOURCE_PROJECT_ID,source_branch_id=SOURCE_BRANCH_ID,
        local_entity_type='programme',local_record_id=programme.pk,source_entity_type='programme',source_entity_id=programme.external_id).exists()
    if programme.source_system!='lms' or not mapping:
        raise SourceUnavailable('schedule_programme_mapping_unavailable')
    records = list(deliveries(programme))
    before = {str(d.pk):scope(d) for d in records}
    snapshot = read(programme.external_id)
    rows, unmapped = collect(programme,snapshot,records)
    fingerprint = canonical_fingerprint([{k:str(v) if isinstance(v,uuid.UUID) else v for k,v in row.items()} for row in rows])
    with transaction.atomic():
        # Lock only our own sync state; academic records are never locked/written.
        ProgrammeScheduleSync.objects.get_or_create(programme=programme,defaults={'source_branch_id':SOURCE_BRANCH_ID})
        state = ProgrammeScheduleSync.objects.select_for_update().get(programme=programme)
        if state.last_success_at and state.last_success_at > started_at:
            raise SourceUnavailable('schedule_newer_sync_already_saved')
        if before!={str(d.pk):scope(d) for d in deliveries(programme)}:
            raise SourceUnavailable('schedule_delivery_changed_during_sync')
        ids = [d.pk for d in records]
        # Touch current pinned revisions only. Previous revision mirrors remain.
        pairs = {(d.pk,d.module_revision_id) for d in records}
        existing = {r.id:r for r in DeliverySession.objects.filter(delivery_id__in=ids) if (r.delivery_id,r.curriculum_revision_id) in pairs}
        wanted, create, update = set(), [], []
        fields = [f.name for f in DeliverySession._meta.fields if not f.primary_key and not f.is_relation]
        for row in rows:
            identity = uuid.uuid5(uuid.NAMESPACE_URL,f'enrolment-delivery-session:{row["delivery_id"]}:{row["curriculum_revision_id"]}:{row["source_key"]}')
            wanted.add(identity)
            if identity in existing:
                saved = existing[identity]
                if any(getattr(saved,f)!=row[f] for f in fields):
                    for key,value in row.items(): setattr(saved,key,value)
                    update.append(saved)
            else:
                create.append(DeliverySession(id=identity,**row))
        if len(wanted)!=len(rows):
            raise SourceUnavailable('schedule_duplicate_source_identity')
        DeliverySession.objects.bulk_create(create,batch_size=500)
        if update: DeliverySession.objects.bulk_update(update,fields,batch_size=500)
        obsolete = set(existing)-wanted
        if obsolete: DeliverySession.objects.filter(id__in=obsolete).delete()
        state.source_branch_id,state.last_success_at,state.fingerprint,state.last_error = SOURCE_BRANCH_ID,timezone.now(),fingerprint,''
        state.save()
    return {'state':'ready','records':len(rows),'unmapped_deliveries':unmapped,'synced_at':state.last_success_at.isoformat()}


def refresh_for_sync(programme):
    if not ready(): return {'state':'setup_required','message':'Session scheduling setup is awaiting approval.'}
    try: return sync(programme)
    except SourceUnavailable as error:
        try:
            ProgrammeScheduleSync.objects.update_or_create(programme=programme,defaults={'source_branch_id':SOURCE_BRANCH_ID,'last_error':error.code})
        except DatabaseError:
            pass
        return {'state':'unavailable','code':error.code,'missing':error.missing,'message':'Session scheduling could not be refreshed. The previous successful dates were retained.'}
    except DatabaseError:
        return {'state':'unavailable','code':'schedule_storage_unavailable','message':'Session scheduling could not be saved. Please retry.'}


def get_schedule(delivery):
    result = {'delivery_id':str(delivery.pk),'programme_id':str(delivery.module.programme_id),
        'cohort_id':str(delivery.group.cohort_id),'group_id':str(delivery.group_id),
        'curriculum_revision_id':str(delivery.module_revision_id),'source_branch':'lms-ideal-architecture','records':[]}
    if not ready(): return {**result,'state':'setup_required'}
    state = ProgrammeScheduleSync.objects.filter(programme_id=delivery.module.programme_id).first()
    if not state or not state.last_success_at: return {**result,'state':'not_synced','error_code':state.last_error if state else ''}
    values = list(DeliverySession.objects.filter(programme_id=delivery.module.programme_id,cohort_id=delivery.group.cohort_id,
        group_id=delivery.group_id,delivery=delivery,curriculum_revision_id=delivery.module_revision_id).values())
    return {**result,'state':'ready','synced_at':state.last_success_at,'error_code':state.last_error,'records':values}
