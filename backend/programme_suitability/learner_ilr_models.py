"""Learner reporting drafts. The enrolment learner is an external identity, not an FK."""
import uuid

from django.db import models
from django.db.models import F, Q

from .catalog_models import CatalogCohort, CatalogProgramme
from .ilr_template_models import IlrProgrammeTemplateVersion, IlrTemplateAim


class IlrLearnerEpisode(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    learner_id = models.PositiveBigIntegerField()
    learner_uuid = models.UUIDField()
    catalogue_programme = models.ForeignKey(CatalogProgramme, on_delete=models.PROTECT, related_name='ilr_episodes', null=True, blank=True)
    confirmed_cohort = models.ForeignKey(CatalogCohort, on_delete=models.PROTECT, related_name='ilr_episodes', null=True, blank=True)
    template_version = models.ForeignKey(IlrProgrammeTemplateVersion, on_delete=models.PROTECT, related_name='learner_episodes', null=True, blank=True)
    collection_year = models.CharField(max_length=7)
    learning_start_date = models.DateField(null=True, blank=True)
    episode_number = models.PositiveSmallIntegerField()
    idempotency_key = models.UUIDField(unique=True)
    source_assessment_id = models.PositiveBigIntegerField(null=True, blank=True)
    source_assessment_revision = models.PositiveIntegerField(null=True, blank=True)
    source_confirmation_at = models.DateTimeField(null=True, blank=True)
    source_placement = models.JSONField(default=dict)
    status = models.CharField(max_length=12, default='draft')
    revision = models.PositiveBigIntegerField(default=1)
    created_by = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ilr_learner_episode'
        permissions = [('edit_learner_ilr', 'Can edit learner ILR reporting drafts')]
        constraints = [
            models.UniqueConstraint(fields=('learner_id', 'episode_number'), name='ilr_episode_learner_number_uq'),
            models.UniqueConstraint(fields=('learner_id', 'catalogue_programme', 'learning_start_date'), name='ilr_episode_placement_start_uq'),
            models.CheckConstraint(condition=Q(learner_id__gte=1, episode_number__gte=1, revision__gte=1), name='ilr_episode_positive_ck'),
            models.CheckConstraint(condition=Q(status__in=('draft', 'reported')), name='ilr_episode_status_ck'),
        ]
        indexes = [models.Index(fields=('learner_id', '-learning_start_date'), name='ilr_episode_learner_idx')]


class IlrLearningDelivery(models.Model):
    """One shared programme/component aim. The UUID is the stable SWSupAimId."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    episode = models.ForeignKey(IlrLearnerEpisode, on_delete=models.PROTECT, related_name='aims')
    learner_id = models.PositiveBigIntegerField()
    parent_aim = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT, related_name='components')
    source_template_aim = models.ForeignKey(IlrTemplateAim, null=True, blank=True, on_delete=models.PROTECT, related_name='learner_aims')
    aim_type = models.CharField(max_length=1)
    english_maths_component = models.BooleanField(default=False)
    aim_seq_number = models.PositiveSmallIntegerField()
    learn_aim_ref = models.CharField(max_length=8)
    funding_model = models.CharField(max_length=2)
    programme_type = models.CharField(max_length=2)
    standard_code = models.CharField(max_length=8)
    start_date = models.DateField(null=True, blank=True)
    original_start_date = models.DateField(null=True, blank=True)
    planned_end_date = models.DateField(null=True, blank=True)
    delivery_postcode = models.CharField(max_length=12, blank=True)
    assessment_organisation = models.CharField(max_length=20, blank=True)
    completion_status = models.CharField(max_length=1, blank=True)
    actual_end_date = models.DateField(null=True, blank=True)
    outcome = models.CharField(max_length=1, blank=True)
    outcome_grade = models.CharField(max_length=10, blank=True)
    withdrawal_reason = models.CharField(max_length=2, blank=True)
    achievement_date = models.DateField(null=True, blank=True)
    previously_reported = models.BooleanField(default=False)
    reported_at = models.DateTimeField(null=True, blank=True)
    revision = models.PositiveBigIntegerField(default=1)
    field_provenance = models.JSONField(default=dict)
    created_by = models.CharField(max_length=200)
    updated_by = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ilr_learning_delivery'
        constraints = [
            models.UniqueConstraint(fields=('learner_id', 'aim_seq_number'), name='ilr_aim_learner_seq_uq'),
            models.UniqueConstraint(fields=('episode', 'source_template_aim'), condition=Q(source_template_aim__isnull=False), name='ilr_aim_template_once_uq'),
            models.UniqueConstraint(fields=('episode',), condition=Q(aim_type='1'), name='ilr_aim_one_programme_uq'),
            models.CheckConstraint(condition=Q(aim_seq_number__gte=1, aim_seq_number__lte=98, revision__gte=1), name='ilr_aim_sequence_range_ck'),
            models.CheckConstraint(condition=(Q(aim_type='1', parent_aim__isnull=True) | Q(aim_type='3', parent_aim__isnull=False)), name='ilr_delivery_role_parent_ck'),
            models.CheckConstraint(condition=Q(planned_end_date__isnull=True) | Q(planned_end_date__gte=F('start_date')), name='ilr_aim_planned_date_ck'),
        ]
        indexes = [models.Index(fields=('episode', 'aim_seq_number'), name='ilr_aim_episode_order_idx')]


class IlrAimFam(models.Model):
    """Dated LearningDeliveryFAM records, including ACT, SOF, RES and LDM."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    aim = models.ForeignKey(IlrLearningDelivery, on_delete=models.PROTECT, related_name='fam_records')
    fam_type = models.CharField(max_length=3)
    fam_code = models.CharField(max_length=3)
    date_from = models.DateField(null=True, blank=True)
    date_to = models.DateField(null=True, blank=True)
    state = models.CharField(max_length=12, default='proposed')
    source_template_aim = models.ForeignKey(IlrTemplateAim, null=True, blank=True, on_delete=models.PROTECT)
    evidence = models.TextField(blank=True)
    source = models.CharField(max_length=32, default='published_template')
    revision = models.PositiveBigIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True, null=True)

    class Meta:
        db_table = 'ilr_aim_fam'
        constraints = [
            models.UniqueConstraint(fields=('aim', 'fam_type', 'fam_code', 'date_from'), name='ilr_aim_fam_period_uq'),
            models.UniqueConstraint(fields=('aim', 'fam_type'), condition=Q(fam_type__in=('SOF', 'RES', 'EEF')), name='ilr_fam_singleton_uq'),
            models.UniqueConstraint(fields=('aim', 'fam_code'), condition=Q(fam_type='LDM'), name='ilr_fam_ldm_code_uq'),
            models.UniqueConstraint(fields=('aim', 'date_from'), condition=Q(fam_type='ACT'), name='ilr_fam_act_date_uq'),
            models.CheckConstraint(condition=Q(state__in=('proposed', 'confirmed', 'reported')), name='ilr_aim_fam_state_ck'),
            models.CheckConstraint(condition=Q(state='proposed', date_from__isnull=True) | Q(date_to__isnull=True) | Q(date_from__isnull=False, date_to__gte=F('date_from')), name='ilr_aim_fam_dates_ck'),
            models.CheckConstraint(condition=Q(state='proposed') | ~Q(fam_type__in=('ACT', 'LSF')) | Q(date_from__isnull=False), name='ilr_fam_required_from_ck'),
            models.CheckConstraint(condition=Q(state='proposed') | ~Q(fam_type='LSF') | Q(date_to__isnull=False), name='ilr_fam_lsf_to_ck'),
        ]


class IlrAimFinancialRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    aim = models.ForeignKey(IlrLearningDelivery, on_delete=models.PROTECT, related_name='financial_records')
    financial_type = models.CharField(max_length=3)
    financial_code = models.CharField(max_length=1)
    record_date = models.DateField(null=True, blank=True)
    amount = models.PositiveIntegerField(null=True, blank=True)
    state = models.CharField(max_length=12, default='draft')
    source = models.CharField(max_length=32, default='staff_entry')
    evidence = models.TextField(blank=True)
    revision = models.PositiveBigIntegerField(default=1)
    created_by = models.CharField(max_length=200)
    updated_by = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ilr_aim_financial_record'
        constraints = [
            models.UniqueConstraint(fields=('aim', 'financial_type', 'financial_code', 'record_date'), condition=Q(financial_type='TNP'), name='ilr_tnp_aim_code_date_uq'),
            models.CheckConstraint(condition=(Q(financial_type='TNP', financial_code__in=('1', '2', '3', '4')) |
                                              Q(financial_type='PMR', financial_code__in=('1', '2', '3')) |
                                              Q(financial_type='RIP', financial_code='1')), name='ilr_fin_type_code_ck'),
            models.CheckConstraint(condition=Q(state__in=('draft', 'confirmed', 'reported'), revision__gte=1), name='ilr_fin_state_revision_ck'),
            models.CheckConstraint(condition=Q(amount__lte=99999999), name='ilr_fin_amount_range_ck'),
        ]
        indexes = [models.Index(fields=('aim', 'record_date', 'financial_type'), name='ilr_fin_aim_date_idx')]


class IlrAimHoursRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    aim = models.ForeignKey(IlrLearningDelivery, on_delete=models.PROTECT, related_name='hours_records')
    hours_type = models.CharField(max_length=3, default='HRS')
    hours_code = models.CharField(max_length=1)
    amount = models.PositiveIntegerField(null=True, blank=True)
    state = models.CharField(max_length=12, default='draft')
    source = models.CharField(max_length=32, default='staff_entry')
    evidence = models.TextField(blank=True)
    revision = models.PositiveBigIntegerField(default=1)
    created_by = models.CharField(max_length=200)
    updated_by = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ilr_aim_hours_record'
        constraints = [
            models.UniqueConstraint(fields=('aim', 'hours_type', 'hours_code'), name='ilr_hours_aim_code_uq'),
            models.CheckConstraint(condition=Q(hours_type='HRS', hours_code__in=('1', '3', '4')), name='ilr_hours_fm36_code_ck'),
            models.CheckConstraint(condition=Q(amount__lte=99999999), name='ilr_hours_amount_range_ck'),
            models.CheckConstraint(condition=Q(state__in=('draft', 'confirmed', 'reported'), revision__gte=1), name='ilr_hours_state_revision_ck'),
        ]


class IlrAimProviderMonitoring(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    aim = models.ForeignKey(IlrLearningDelivery, on_delete=models.PROTECT, related_name='provider_monitoring_records')
    occurrence = models.CharField(max_length=1)
    value = models.CharField(max_length=20)
    state = models.CharField(max_length=12, default='draft')
    source = models.CharField(max_length=32, default='staff_entry')
    evidence = models.TextField(blank=True)
    revision = models.PositiveBigIntegerField(default=1)
    created_by = models.CharField(max_length=200)
    updated_by = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ilr_aim_provider_monitoring'
        constraints = [
            models.UniqueConstraint(fields=('aim', 'occurrence'), name='ilr_provider_aim_occ_uq'),
            models.CheckConstraint(condition=Q(occurrence__in=('A', 'B', 'C', 'D')), name='ilr_provider_occ_ck'),
            models.CheckConstraint(condition=Q(state='draft') | ~Q(value=''), name='ilr_provider_value_ck'),
            models.CheckConstraint(condition=Q(state__in=('draft', 'confirmed', 'reported'), revision__gte=1), name='ilr_provider_state_revision_ck'),
        ]


class IlrLearnerEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    episode = models.ForeignKey(IlrLearnerEpisode, on_delete=models.PROTECT, related_name='events')
    aim_id = models.UUIDField(null=True, blank=True)
    event_type = models.CharField(max_length=32)
    episode_revision = models.PositiveBigIntegerField()
    aim_revision = models.PositiveBigIntegerField(null=True, blank=True)
    actor = models.CharField(max_length=200)
    reason = models.TextField(blank=True)
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)
    occurred_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'ilr_learner_event'
        indexes = [models.Index(fields=('episode', '-occurred_at'), name='ilr_learner_event_idx')]
