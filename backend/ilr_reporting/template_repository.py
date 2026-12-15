"""Programme-scoped ILR template persistence; never touches learner records."""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date
from pathlib import Path

from django.db import connection, models, transaction
from django.utils import timezone

from programme_suitability.catalog_models import CatalogProgramme
from programme_suitability.ilr_template_models import (
    IlrProgrammeTemplateDraft, IlrProgrammeTemplateVersion, IlrTemplateAim, IlrTemplateEvent,
)

from .catalogue import DATA, release
from .template_rules import publication_snapshot
from .template_workflow import TemplateConflict, prepare_draft_save, prepare_publication


class TemplateNotFound(ValueError):
    pass


def _digest(value: dict) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')).hexdigest()


def _verified_file(path: Path, expected: str) -> str:
    with path.open('rb') as source:
        actual = hashlib.file_digest(source, 'sha256').hexdigest()
    if actual != expected:
        raise RuntimeError(f'Pinned ILR reference checksum mismatch: {path.name}')
    return actual


def _provenance(year: str) -> dict:
    """Refuse publication if pinned official artifacts are absent or changed."""
    metadata = release(year)
    root = Path(__file__).resolve().parents[2]
    sources = metadata['source_checksums']
    official_dir = root / 'docs' / 'ilr-reference' / year
    for filename, expected in sources.items():
        _verified_file(official_dir / filename, expected)
    validation_file = f"validation-rules-{metadata['validation_release']}.csv"
    lars_file = f"lars-{metadata['lars_release']}-csv.zip"
    return {
        'catalogue_release': year,
        'catalogue_sha256': hashlib.sha256((DATA / f'catalogue_{year.replace("-", "_")}.json').read_bytes()).hexdigest(),
        'schema_release': metadata['schema_release'], 'schema_sha256': sources['official-schema.zip'],
        'validation_release': metadata['validation_release'], 'validation_sha256': sources[validation_file],
        'lars_release': metadata['lars_release'], 'lars_sha256': sources[lars_file],
    }


def _programme(programme_id, *, lock: bool = False):
    rows = CatalogProgramme.objects.select_for_update() if lock else CatalogProgramme.objects.all()
    programme = rows.filter(pk=programme_id).first()
    if programme is None:
        raise TemplateNotFound('Programme not found')
    return programme


def _version_data(version: IlrProgrammeTemplateVersion) -> dict:
    return {
        'id': str(version.pk), 'number': version.number, 'collection_year': version.collection_year,
        'effective_from': version.effective_from.isoformat(),
        'effective_to': version.effective_to.isoformat() if version.effective_to else None,
        'snapshot_sha256': version.snapshot_sha256,
        'published_by': version.published_by, 'published_at': version.published_at.isoformat(),
        'sealed': version.sealed_at is not None,
    }


def current_draft(programme_id, year):
    draft = IlrProgrammeTemplateDraft.objects.filter(catalog_programme_id=programme_id, collection_year=year).first()
    return {'revision': draft.revision, 'template': draft.payload, 'updated_at': draft.updated_at.isoformat()} if draft else None


def load_template(programme_id, year: str) -> dict:
    _programme(programme_id)
    versions = IlrProgrammeTemplateVersion.objects.filter(
        catalog_programme_id=programme_id, collection_year=year, sealed_at__isnull=False,
    ).order_by('-number')
    return {'draft': current_draft(programme_id, year), 'versions': [_version_data(row) for row in versions]}


def load_version(programme_id, version_id) -> dict:
    _programme(programme_id)
    version = IlrProgrammeTemplateVersion.objects.filter(
        pk=version_id, catalog_programme_id=programme_id, sealed_at__isnull=False,
    ).first()
    if version is None:
        raise TemplateNotFound('Published template version not found')
    return {**_version_data(version), 'snapshot': version.snapshot,
            'reference_releases': {
                'catalogue': {'id': version.catalogue_release, 'sha256': version.catalogue_sha256},
                'schema': {'id': version.schema_release, 'sha256': version.schema_sha256},
                'validation': {'id': version.validation_release, 'sha256': version.validation_sha256},
                'lars': {'id': version.lars_release, 'sha256': version.lars_sha256},
            },
            'aims': [{'id': str(row.pk), 'parent_aim_id': str(row.parent_aim_id) if row.parent_aim_id else None,
                      'aim_type': row.aim_type, 'learn_aim_ref': row.learn_aim_ref,
                      'display_order': row.display_order, 'english_maths_component': row.english_maths_component}
                     for row in version.aims.order_by('display_order')]}


def save_draft(programme_id, year: str, *, expected_revision: int, template: dict, actor: str) -> dict:
    if template.get('collection_year') != year:
        raise ValueError('Template collection year must match the requested year')
    with transaction.atomic():
        programme = _programme(programme_id, lock=True)
        if programme.archived_at or programme.status == CatalogProgramme.Status.ARCHIVED:
            raise ValueError('Archived programmes cannot receive new ILR templates')
        draft = IlrProgrammeTemplateDraft.objects.select_for_update().filter(
            catalog_programme=programme, collection_year=year,
        ).first()
        plan = prepare_draft_save(
            {'revision': draft.revision} if draft else None,
            expected_revision=expected_revision, template=template,
        )
        if draft is None:
            draft = IlrProgrammeTemplateDraft.objects.create(
                catalog_programme=programme, collection_year=year, revision=plan['revision'],
                payload=plan['template'], updated_by=actor,
            )
        else:
            draft.revision = plan['revision']
            draft.payload = plan['template']
            draft.updated_by = actor
            draft.save(update_fields=('revision', 'payload', 'updated_by', 'updated_at'))
        IlrTemplateEvent.objects.create(
            draft=draft, event_type='draft_saved', revision=draft.revision,
            actor=actor, content_sha256=_digest(plan['template']), payload_after=plan['template'],
        )
        return {'revision': draft.revision, 'template': draft.payload, 'validation': plan['validation']}


def publish_template(programme_id, year: str, *, expected_revision: int,
                     reviewed_hash: str, publication_key: uuid.UUID, actor: str) -> dict:
    if connection.vendor != 'postgresql':
        raise RuntimeError('Published ILR templates require PostgreSQL sealing guards')
    with transaction.atomic():
        programme = _programme(programme_id, lock=True)
        existing = IlrProgrammeTemplateVersion.objects.filter(publication_key=publication_key).first()
        if existing is not None:
            if (existing.catalog_programme_id != programme.pk or existing.collection_year != year
                    or existing.source_draft_revision != expected_revision or existing.snapshot_sha256 != reviewed_hash):
                raise TemplateConflict('Publication key was already used for a different request')
            return {**_version_data(existing), 'replayed': True}
        if programme.archived_at or programme.status == CatalogProgramme.Status.ARCHIVED:
            raise ValueError('Archived programmes cannot publish ILR templates')
        draft = IlrProgrammeTemplateDraft.objects.select_for_update().filter(
            catalog_programme=programme, collection_year=year,
        ).first()
        if draft is None:
            raise TemplateNotFound('Save a draft before publishing')
        previous = IlrProgrammeTemplateVersion.objects.filter(
            catalog_programme=programme, collection_year=year,
        ).order_by('-number').first()
        plan = prepare_publication(
            {'revision': draft.revision, 'template': draft.payload},
            expected_revision=expected_revision, latest_version=previous.number if previous else 0,
        )
        if plan['snapshot_sha256'] != reviewed_hash:
            raise TemplateConflict('Reviewed snapshot changed; run publication preflight again')
        provenance = _provenance(year)
        snapshot = plan['snapshot']
        version = IlrProgrammeTemplateVersion.objects.create(
            catalog_programme=programme, source_draft=draft, collection_year=year,
            number=plan['version'], source_draft_revision=draft.revision,
            effective_from=date.fromisoformat(snapshot['effective_from']),
            effective_to=date.fromisoformat(snapshot['effective_to']) if snapshot['effective_to'] else None,
            snapshot=snapshot, snapshot_sha256=plan['snapshot_sha256'],
            publication_key=publication_key, published_by=actor, **provenance,
        )
        programme_aim = snapshot['programme_aim']
        parent = IlrTemplateAim.objects.create(
            version=version, aim_type='1', learn_aim_ref=programme_aim['learn_aim_ref'],
            display_order=0, english_maths_component=False,
        )
        for order, aim in enumerate(snapshot['component_aims'], start=1):
            IlrTemplateAim.objects.create(
                version=version, parent_aim=parent, aim_type='3',
                learn_aim_ref=aim['learn_aim_ref'], display_order=order,
                english_maths_component=aim['english_maths_component'],
            )
        # The database trigger checks membership and snapshot projections before sealing.
        IlrProgrammeTemplateVersion.objects.filter(pk=version.pk, sealed_at__isnull=True).update(sealed_at=timezone.now())
        IlrTemplateEvent.objects.create(
            draft=draft, version=version, event_type='published', revision=draft.revision,
            actor=actor, content_sha256=plan['snapshot_sha256'],
        )
        version.refresh_from_db(fields=('sealed_at',))
        return {**_version_data(version), 'replayed': False}


def select_effective_version(programme_id, year: str, on_date: date):
    """Selection is explicit; this function never repins an existing learner episode."""
    release(year)
    first_year = int(year[:4])
    if not date(first_year, 8, 1) <= on_date <= date(first_year + 1, 7, 31):
        raise ValueError('Effective date must be within the selected collection year')
    return IlrProgrammeTemplateVersion.objects.filter(
        catalog_programme_id=programme_id, collection_year=year, sealed_at__isnull=False,
        effective_from__lte=on_date,
    ).filter(models.Q(effective_to__isnull=True) | models.Q(effective_to__gte=on_date)).order_by('-number', '-published_at', '-id').first()
