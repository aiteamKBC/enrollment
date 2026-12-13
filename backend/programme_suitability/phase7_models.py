"""Immutable diagnostic batch membership and exact XML artifacts."""
import uuid

from django.db import models
from django.db.models import Q

from .phase4b_identity_models import IlrLearnerReference, IlrProviderIdentity
from .phase4b_models import (
    IlrLearnerReportingProfile, IlrReportingAuditEvent, IlrReportingRevision,
)


class IlrBatch(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    provider = models.ForeignKey(IlrProviderIdentity, on_delete=models.PROTECT)
    collection_year = models.CharField(max_length=7)
    return_period = models.CharField(max_length=3)
    export_type = models.CharField(max_length=24)
    request_key = models.UUIDField(unique=True)
    request_sha256 = models.CharField(max_length=64)
    scope_sha256 = models.CharField(max_length=64)
    created_by = models.CharField(max_length=200)
    reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'ilr_batch'
        permissions = [
            ('generate_ilr_batch', 'Can generate diagnostic ILR batches'),
            ('download_ilr_batch', 'Can download diagnostic ILR artifacts'),
            ('manage_ilr_exclusion', 'Can manage ILR batch exclusions'),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(export_type='diagnostic_filtered'), name='ilr_batch_type_ck'),
            models.CheckConstraint(condition=Q(return_period__in=tuple(f'R{i:02d}' for i in range(1, 15))),
                                   name='ilr_batch_period_ck'),
        ]


class IlrBatchMembership(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(IlrBatch, on_delete=models.PROTECT, related_name='memberships')
    profile = models.ForeignKey(IlrLearnerReportingProfile, on_delete=models.PROTECT)
    revision = models.ForeignKey(IlrReportingRevision, on_delete=models.PROTECT)
    reference = models.ForeignKey(IlrLearnerReference, on_delete=models.PROTECT)
    validation_event = models.ForeignKey(IlrReportingAuditEvent, on_delete=models.PROTECT,
                                         related_name='batch_validations')
    qa_event = models.ForeignKey(IlrReportingAuditEvent, null=True, blank=True,
                                 on_delete=models.PROTECT, related_name='batch_qa_decisions')
    snapshot_sha256 = models.CharField(max_length=64)
    source_digest = models.CharField(max_length=64)
    validation_digest = models.CharField(max_length=64)
    aim_count = models.PositiveIntegerField()

    class Meta:
        db_table = 'ilr_batch_membership'
        constraints = [
            models.UniqueConstraint(fields=('batch', 'profile'), name='ilr_batch_profile_uq'),
            models.UniqueConstraint(fields=('batch', 'reference'), name='ilr_batch_reference_uq'),
            models.CheckConstraint(condition=Q(aim_count__gte=1), name='ilr_batch_aim_count_ck'),
        ]


class IlrXmlArtifact(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.OneToOneField(IlrBatch, null=True, blank=True, on_delete=models.PROTECT,
                                 related_name='artifact')
    diagnostic_event = models.OneToOneField(IlrReportingAuditEvent, null=True, blank=True,
                                            on_delete=models.PROTECT, related_name='xml_artifact')
    xml_bytes = models.BinaryField()
    artifact_sha256 = models.CharField(max_length=64)
    filename = models.CharField(max_length=90, unique=True)
    xsd_sha256 = models.CharField(max_length=64)
    rule_sha256 = models.CharField(max_length=64)
    validation_summary = models.JSONField(default=dict)
    generated_at = models.DateTimeField()

    class Meta:
        db_table = 'ilr_xml_artifact'
        constraints = [models.CheckConstraint(
            condition=(Q(batch__isnull=False, diagnostic_event__isnull=True) |
                       Q(batch__isnull=True, diagnostic_event__isnull=False)),
            name='ilr_xml_artifact_parent_ck')]
