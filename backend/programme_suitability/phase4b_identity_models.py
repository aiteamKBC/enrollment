"""Phase 4B provider identity and permanent learner-reference reservations."""
import uuid

from django.db import models
from django.db.models import Q


class IlrProviderIdentity(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ukprn = models.PositiveIntegerField(null=True, blank=True, unique=True)
    legal_name = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=12, default='draft')
    created_by = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    approved_by = models.CharField(max_length=200, null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'ilr_provider_identity'
        constraints = [
            models.CheckConstraint(condition=Q(status__in=('draft', 'approved')),
                                   name='ilr_provider_identity_status_ck'),
            models.CheckConstraint(condition=Q(ukprn__isnull=True) | Q(ukprn__gte=10000000, ukprn__lte=99999999),
                                   name='ilr_provider_identity_ukprn_ck'),
        ]


class IlrLearnerReference(models.Model):
    """Reservation outlives the learner row and every collection year.

    New accounts may be created before a provider has been approved. Their
    reservation is provider-neutral; a reporting profile later verifies the
    same learner ID/UUID and pins this row. Historical imports can pin a
    provider without changing the generated reference for new learners.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    provider = models.ForeignKey(IlrProviderIdentity, null=True, blank=True,
                                 on_delete=models.PROTECT)
    learner_id = models.PositiveBigIntegerField()
    learner_uuid = models.UUIDField()
    value = models.CharField(max_length=12, unique=True)
    first_collection_year = models.CharField(max_length=7, null=True, blank=True)
    source = models.CharField(max_length=32)
    evidence = models.TextField(blank=True)
    created_by = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'ilr_learner_reference'
        constraints = [
            models.UniqueConstraint(fields=('learner_uuid',), condition=Q(source='generated'),
                                    name='ilr_generated_ref_learner_uq'),
            models.UniqueConstraint(fields=('learner_id',), condition=Q(source='generated'),
                                    name='ilr_generated_ref_learner_id_uq'),
            models.CheckConstraint(condition=Q(learner_id__gte=1), name='ilr_reference_learner_ck'),
        ]
