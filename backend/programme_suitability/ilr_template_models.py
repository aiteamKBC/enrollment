"""Managed programme ILR templates. Published content lives in the sealed snapshot."""
import uuid

from django.db import models
from django.db.models import Q

from .catalog_models import CatalogProgramme


class IlrProgrammeTemplateDraft(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    catalog_programme = models.ForeignKey(CatalogProgramme, on_delete=models.PROTECT, related_name='ilr_template_drafts')
    collection_year = models.CharField(max_length=7)
    revision = models.PositiveBigIntegerField(default=1)
    payload = models.JSONField()
    updated_by = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ilr_programme_template_draft'
        constraints = [
            models.UniqueConstraint(fields=('catalog_programme', 'collection_year'), name='ilr_draft_programme_year_uq'),
            models.CheckConstraint(condition=Q(revision__gte=1), name='ilr_draft_revision_ck'),
        ]


class IlrProgrammeTemplateVersion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    catalog_programme = models.ForeignKey(CatalogProgramme, on_delete=models.PROTECT, related_name='ilr_template_versions')
    source_draft = models.ForeignKey(IlrProgrammeTemplateDraft, on_delete=models.PROTECT, related_name='published_versions')
    collection_year = models.CharField(max_length=7)
    number = models.PositiveBigIntegerField()
    source_draft_revision = models.PositiveBigIntegerField()
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    snapshot = models.JSONField()
    snapshot_sha256 = models.CharField(max_length=64)
    catalogue_release = models.CharField(max_length=40)
    catalogue_sha256 = models.CharField(max_length=64)
    schema_release = models.CharField(max_length=80)
    schema_sha256 = models.CharField(max_length=64)
    validation_release = models.CharField(max_length=40)
    validation_sha256 = models.CharField(max_length=64)
    lars_release = models.CharField(max_length=40)
    lars_sha256 = models.CharField(max_length=64)
    publication_key = models.UUIDField(unique=True)
    published_by = models.CharField(max_length=200)
    published_at = models.DateTimeField(auto_now_add=True)
    sealed_at = models.DateTimeField(null=True, editable=False)

    class Meta:
        db_table = 'ilr_programme_template_version'
        permissions = [('publish_ilr_template', 'Can publish programme ILR templates')]
        constraints = [
            models.UniqueConstraint(fields=('catalog_programme', 'collection_year', 'number'), name='ilr_version_number_uq'),
            models.UniqueConstraint(fields=('source_draft', 'source_draft_revision'), name='ilr_version_draft_revision_uq'),
            models.CheckConstraint(condition=Q(number__gte=1), name='ilr_version_number_ck'),
            models.CheckConstraint(condition=Q(source_draft_revision__gte=1), name='ilr_version_draft_rev_ck'),
            models.CheckConstraint(condition=Q(effective_to__isnull=True) | Q(effective_to__gte=models.F('effective_from')), name='ilr_version_dates_ck'),
        ]
        indexes = [models.Index(fields=('catalog_programme', 'collection_year', '-effective_from', '-number'), name='ilr_version_eligible_idx')]


class IlrTemplateAim(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    version = models.ForeignKey(IlrProgrammeTemplateVersion, on_delete=models.PROTECT, related_name='aims')
    parent_aim = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT, related_name='components')
    aim_type = models.CharField(max_length=1)
    learn_aim_ref = models.CharField(max_length=8)
    display_order = models.PositiveIntegerField()
    english_maths_component = models.BooleanField(default=False)

    class Meta:
        db_table = 'ilr_template_aim'
        constraints = [
            models.UniqueConstraint(fields=('version', 'display_order'), name='ilr_aim_order_uq'),
            models.UniqueConstraint(fields=('version', 'learn_aim_ref'), name='ilr_aim_reference_uq'),
            models.UniqueConstraint(fields=('version',), condition=Q(aim_type='1'), name='ilr_one_programme_aim_uq'),
            models.CheckConstraint(condition=(Q(aim_type='1', parent_aim__isnull=True, display_order=0, english_maths_component=False)
                                              | Q(aim_type='3', parent_aim__isnull=False, display_order__gte=1)), name='ilr_aim_role_parent_ck'),
        ]


class IlrTemplateEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    draft = models.ForeignKey(IlrProgrammeTemplateDraft, on_delete=models.PROTECT, related_name='events')
    version = models.ForeignKey(IlrProgrammeTemplateVersion, null=True, blank=True, on_delete=models.PROTECT, related_name='events')
    event_type = models.CharField(max_length=16)
    revision = models.PositiveBigIntegerField()
    actor = models.CharField(max_length=200)
    content_sha256 = models.CharField(max_length=64)
    payload_after = models.JSONField(null=True, blank=True)
    occurred_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'ilr_template_event'
        constraints = [
            models.UniqueConstraint(fields=('draft', 'event_type', 'revision'), name='ilr_event_revision_uq'),
            models.UniqueConstraint(fields=('version',), condition=Q(event_type='published'), name='ilr_event_publication_uq'),
            models.CheckConstraint(condition=Q(revision__gte=1), name='ilr_event_revision_ck'),
            models.CheckConstraint(condition=(Q(event_type='draft_saved', version__isnull=True, payload_after__isnull=False)
                                              | Q(event_type='published', version__isnull=False, payload_after__isnull=True)), name='ilr_event_shape_ck'),
        ]
        indexes = [models.Index(fields=('draft', '-occurred_at'), name='ilr_event_history_idx')]
