"""Explicit ILR provider boundaries, independent of enrolment-wide staff access."""
import uuid

from django.db import models

from .phase4b_identity_models import IlrProviderIdentity


class IlrProviderStaffGrant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    provider = models.ForeignKey(IlrProviderIdentity, on_delete=models.PROTECT)
    principal = models.CharField(max_length=200)
    active = models.BooleanField(default=True)
    reason = models.TextField()
    granted_by = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.CharField(max_length=200, null=True, blank=True)
    revocation_reason = models.TextField(blank=True)

    class Meta:
        db_table = 'ilr_provider_staff_grant'
        constraints = [models.UniqueConstraint(fields=('provider', 'principal'), name='ilr_provider_staff_grant_uq')]


class IlrLearnerProviderAssignment(models.Model):
    """One provider for a learner's ILR history; absence denies ILR access."""
    learner_id = models.PositiveBigIntegerField(primary_key=True)
    provider = models.ForeignKey(IlrProviderIdentity, on_delete=models.PROTECT)
    reason = models.TextField()
    assigned_by = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'ilr_learner_provider_assignment'


class IlrProgrammeProviderAssignment(models.Model):
    """Explicit provider ownership for a shared catalogue programme's ILR template."""
    programme = models.OneToOneField('programme_suitability.CatalogProgramme',
                                     primary_key=True, on_delete=models.PROTECT)
    provider = models.ForeignKey(IlrProviderIdentity, on_delete=models.PROTECT)
    reason = models.TextField()
    assigned_by = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'ilr_programme_provider_assignment'
