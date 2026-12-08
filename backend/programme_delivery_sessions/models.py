import uuid
from django.db import models


class DeliverySession(models.Model):
    """Mutable delivery scheduling, deliberately outside immutable curriculum."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    programme = models.ForeignKey('programme_suitability.CatalogProgramme', on_delete=models.PROTECT)
    cohort = models.ForeignKey('programme_suitability.CatalogCohort', on_delete=models.PROTECT)
    group = models.ForeignKey('programme_suitability.CatalogGroup', on_delete=models.PROTECT)
    delivery = models.ForeignKey('programme_suitability.CatalogDelivery', on_delete=models.PROTECT)
    curriculum_revision = models.ForeignKey('programme_suitability.CatalogModuleRevision', on_delete=models.PROTECT)
    source_module_id = models.CharField(max_length=200)
    source_week_id = models.CharField(max_length=200, blank=True)
    source_component_id = models.CharField(max_length=200, blank=True)
    week_id = models.CharField(max_length=200, blank=True)
    week_number = models.PositiveIntegerField(null=True)
    component_id = models.CharField(max_length=200, blank=True)
    source_key = models.CharField(max_length=500)
    live_session_id = models.CharField(max_length=200, blank=True)
    occurrence_id = models.CharField(max_length=200, blank=True)
    authored_delivery_date = models.DateField(null=True)
    delivery_date = models.DateField(null=True)
    start_at = models.DateTimeField(null=True)
    end_at = models.DateTimeField(null=True)
    source_timezone = models.CharField(max_length=128, blank=True)
    title = models.TextField(blank=True)
    status = models.CharField(max_length=64, blank=True)
    date_basis = models.CharField(max_length=32)
    match_basis = models.CharField(max_length=64)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('delivery', 'curriculum_revision', 'source_key'), name='delivery_session_source_unique')]
        indexes = [models.Index(fields=('delivery', 'curriculum_revision', 'component_id'), name='delivery_session_component_idx')]
        ordering = ('week_number', 'component_id', 'delivery_date', 'source_key')


class ProgrammeScheduleSync(models.Model):
    programme = models.OneToOneField('programme_suitability.CatalogProgramme', on_delete=models.PROTECT, primary_key=True)
    source_branch_id = models.CharField(max_length=100)
    last_success_at = models.DateTimeField(null=True)
    fingerprint = models.CharField(max_length=64, blank=True)
    last_error = models.CharField(max_length=100, blank=True)
