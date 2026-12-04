"""Batched Enrolment-owned storage for a newly approved, complete LMS snapshot."""
from django.utils import timezone

from .catalog_models import (
    CatalogCohort, CatalogDelivery, CatalogGroup, CatalogKsb, CatalogModule,
    CatalogModuleRevision, CatalogSourceLink, CatalogWeeklyTopic,
    delivery_end, validate_delivery_dates,
)


BATCH_SIZE = 500


def source_link(entity_type, source, local_type, local, actor):
    from . import catalog_lms as lms
    state = lms._state(entity_type, source)
    return CatalogSourceLink(
        source_system=lms.SOURCE_SYSTEM, source_project_id=lms.SOURCE_PROJECT_ID,
        source_branch_id=lms.SOURCE_BRANCH_ID, source_entity_type=entity_type,
        source_entity_id=source['id'], local_entity_type=local_type,
        local_record_id=local.pk, accepted_state=state,
        accepted_fingerprint=lms.canonical_fingerprint(state),
        source_revision=source.get('source_revision', ''), local_revision=getattr(local, 'revision', 1),
        last_synced_at=timezone.now(), last_synced_by=actor,
    )


def import_children(programme, snapshot, validated_counts, actor):
    from . import catalog_lms as lms
    cohorts = {row['id']: lms._create_cohort(programme, row, persist=False) for row in snapshot['cohorts']}
    CatalogCohort.objects.bulk_create(list(cohorts.values()), batch_size=BATCH_SIZE)
    groups = {row['id']: lms._create_group(cohorts[row['cohort_id']], row, persist=False) for row in snapshot['groups']}
    CatalogGroup.objects.bulk_create(list(groups.values()), batch_size=BATCH_SIZE)
    ksbs = {row['id']: lms._create_ksb(programme, row, persist=False) for row in snapshot['ksbs']}
    CatalogKsb.objects.bulk_create(list(ksbs.values()), batch_size=BATCH_SIZE)
    modules = {row['id']: lms._create_module(programme, row, ksbs, validated_counts.get(row['id']), persist=False)[0]
               for row in snapshot['modules']}
    CatalogModule.objects.bulk_create(list(modules.values()), batch_size=BATCH_SIZE)

    topics, module_ksbs, revisions, deliveries = [], [], [], {}
    links = [source_link('programme', snapshot['programme'], 'programme', programme, actor)]
    for kind, records in [('cohort', cohorts), ('group', groups), ('ksb', ksbs)]:
        key = {'cohort': 'cohorts', 'group': 'groups', 'ksb': 'ksbs'}[kind]
        links.extend(source_link(kind, row, kind, records[row['id']], actor) for row in snapshot[key])
    through = CatalogModule.ksbs.through
    for source in snapshot['modules']:
        module = modules[source['id']]
        local_topics = []
        for topic in lms._catalogue_topics(source):
            local = CatalogWeeklyTopic(module=module, week=topic['week'], content=topic['content'])
            local_topics.append(local)
            links.append(source_link('weekly_topic', {**topic, 'module_id': source['id']}, 'weekly_topic', local, actor))
        topics.extend(local_topics)
        selected_ksbs = sorted((ksbs[key] for key in source['ksb_ids']), key=lambda item: (item.code, item.pk))
        module_ksbs.extend(through(catalogmodule_id=module.pk, catalogksb_id=ksb.pk) for ksb in selected_ksbs)
        revision = CatalogModuleRevision(
            module=module, number=module.revision, name=module.name, weeks=module.weeks,
            books=module.books, reviews=module.reviews, lectures=module.lectures,
            ksbs=[{'id': str(ksb.pk), 'code': ksb.code, 'description': ksb.description,
                   'mapping_weight': source['ksb_weights'][ksb.external_id]} for ksb in selected_ksbs],
            weekly_topics=[{'id': str(topic.pk), 'week': topic.week, 'content': topic.content} for topic in local_topics],
            source_curriculum=source['source_curriculum'],
        )
        revisions.append(revision)
        links.append(source_link('module_template', source, 'module_template', module, actor))
        if lms._can_schedule(source):
            group = groups[source['group_id']]
            start, end = lms._date(source['start_date'], 'module start date'), lms._date(source['end_date'], 'module end date')
            validate_delivery_dates(start, end, group.cohort.start_date, group.cohort.effective_training_end_date, weeks=revision.weeks)
            delivery = CatalogDelivery(
                group=group, module=module, module_revision=revision, start_date=start,
                end_date_override=end if end != delivery_end(start, revision.weeks) else None,
                source_system=lms.SOURCE_SYSTEM, external_id=source['id'],
                source_revision=source['source_revision'], last_synced_at=timezone.now(),
            )
            deliveries[source['id']] = delivery
            links.append(source_link('module_delivery', source, 'module_delivery', delivery, actor))
    CatalogWeeklyTopic.objects.bulk_create(topics, batch_size=BATCH_SIZE)
    through.objects.bulk_create(module_ksbs, batch_size=BATCH_SIZE)
    CatalogModuleRevision.objects.bulk_create(revisions, batch_size=BATCH_SIZE)
    CatalogDelivery.objects.bulk_create(list(deliveries.values()), batch_size=BATCH_SIZE)
    CatalogSourceLink.objects.bulk_create(links, batch_size=BATCH_SIZE)
