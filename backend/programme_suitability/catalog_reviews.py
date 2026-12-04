"""Programme review mirror and reusable structured definition retrieval."""
from copy import deepcopy

from django.db import connections, router, transaction
from django.db.migrations.recorder import MigrationRecorder
from django.utils import timezone

from enrollment_service.lms_catalogue_source import SOURCE_PROJECT_ID, SOURCE_BRANCH_ID, canonical_fingerprint
from enrollment_service.lms_programme_reviews_source import (
    SOURCE_BRANCH_NAME, ReviewsSourceError, read_review_snapshot, validate_snapshot,
)
from .catalog_models import CatalogProgramme, CatalogProgrammeReviews, CatalogSourceLink

MIGRATION = '0029_catalog_programme_reviews'


def reviews_schema_ready():
    alias = router.db_for_read(CatalogProgrammeReviews) or 'default'
    recorder = MigrationRecorder(connections[alias])
    return recorder.has_table() and recorder.migration_qs.filter(app='programme_suitability', name=MIGRATION).exists()


def programme_link(programme):
    link = CatalogSourceLink.objects.filter(
        local_entity_type='programme', local_record_id=programme.pk,
        source_entity_type='programme', source_system='lms',
        source_project_id=SOURCE_PROJECT_ID, source_branch_id=SOURCE_BRANCH_ID,
    ).first()
    if not link or programme.source_system != 'lms' or programme.external_id != link.source_entity_id:
        raise ReviewsSourceError('reviews_mapping_unavailable', 'This programme has no verified LMS programme mapping for Reviews.')
    return link


def sync_programme_reviews(programme):
    link = programme_link(programme)
    # Retrieve and validate everything before touching Enrolment storage. An
    # unavailable table/connection can never replace the last successful mirror.
    snapshot = read_review_snapshot(link.source_entity_id)
    validate_snapshot(snapshot, link.source_entity_id)
    alias = router.db_for_write(CatalogProgrammeReviews) or 'default'
    with transaction.atomic(using=alias):
        locked = CatalogProgramme.objects.using(alias).select_for_update().get(pk=programme.pk)
        current_link = programme_link(locked)
        if current_link.pk != link.pk or current_link.source_entity_id != link.source_entity_id:
            raise ReviewsSourceError('reviews_mapping_changed', 'The programme mapping changed during synchronisation. Retry.')
        CatalogProgrammeReviews.objects.using(alias).update_or_create(programme=locked, defaults={
            'source_programme_id': link.source_entity_id, 'source_project_id': SOURCE_PROJECT_ID,
            'source_branch_id': SOURCE_BRANCH_ID, 'source_branch_name': SOURCE_BRANCH_NAME,
            'snapshot': snapshot, 'fingerprint': canonical_fingerprint(snapshot), 'last_synced_at': timezone.now(),
        })
    return get_programme_reviews(programme)


def get_programme_reviews(programme, *, template_id=None, review_type_id=None, enabled=None):
    """Future consumers get original structured recurrence/config, never dates.

    `programme` is the local CatalogProgramme; the verified LMS ID comes solely
    from its source link. No learner data or Training Plan dependencies.
    """
    link = programme_link(programme)
    mirror = CatalogProgrammeReviews.objects.filter(
        programme=programme, source_programme_id=link.source_entity_id,
        source_project_id=SOURCE_PROJECT_ID, source_branch_id=SOURCE_BRANCH_ID,
    ).first()
    base = {'programme_id': str(programme.pk), 'source_programme_id': link.source_entity_id,
            'source_branch': SOURCE_BRANCH_NAME, 'last_synced_at': None, 'reviews': []}
    if not mirror:
        return {**base, 'state': 'not_synced'}
    snapshot = mirror.snapshot
    types = {t['id']: t for t in snapshot['types']}
    reviews = []
    for row in snapshot['templates']:
        if (template_id is not None and row['id'] != template_id
                or review_type_id is not None and row.get('review_type_id') != review_type_id
                or enabled is not None and row['enabled'] is not enabled):
            continue
        sections = sorted((s for s in snapshot['sections'] if s['review_id'] == row['id']), key=lambda s: (s['display_order'], s['id']))
        field_rows = [f for f in snapshot['fields'] if f['review_id'] == row['id']]
        review = {**deepcopy(row), 'review_type': deepcopy(types.get(row.get('review_type_id'))),
                  'sections': [{**deepcopy(s), 'fields': sorted(
                      (deepcopy(f) for f in field_rows if f['section_id'] == s['id']),
                      key=lambda f: (f['display_order'], f['id']))} for s in sections],
                  'section_count': len(sections), 'actual_field_count': len(field_rows)}
        reviews.append(review)
    return {**base, 'state': 'ready', 'last_synced_at': mirror.last_synced_at.isoformat(), 'reviews': reviews}


def get_reviews_by_programme_id(programme_id, **filters):
    """Public reusable lookup by the Enrolment Corner programme's stable ID."""
    return get_programme_reviews(CatalogProgramme.objects.get(pk=programme_id), **filters)
