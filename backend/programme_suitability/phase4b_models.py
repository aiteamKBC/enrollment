"""The provider/learner/year reporting aggregate. No normal-setting writes."""
import uuid

from django.db import models
from django.db.models import Q

from .phase4b_identity_models import IlrLearnerReference, IlrProviderIdentity
from .learner_ilr_models import IlrLearnerEpisode, IlrLearningDelivery


def identifier():
    return uuid.uuid4()


class IlrProviderReportingConfig(models.Model):
    id = models.UUIDField(primary_key=True, default=identifier, editable=False)
    provider = models.ForeignKey(IlrProviderIdentity, on_delete=models.PROTECT)
    collection_year = models.CharField(max_length=7)
    version = models.PositiveIntegerField()
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    reporting_scope = models.JSONField(default=dict)
    he_applicability = models.CharField(max_length=16, default='unconfirmed')
    status = models.CharField(max_length=12, default='draft')
    revision = models.PositiveBigIntegerField(default=1)
    created_by = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    approved_by = models.CharField(max_length=200, null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'ilr_provider_reporting_config'
        constraints = [
            models.UniqueConstraint(fields=('provider', 'collection_year', 'version'), name='ilr_config_version_uq'),
            models.UniqueConstraint(fields=('provider', 'collection_year'), condition=Q(status='draft'), name='ilr_config_one_draft_uq'),
            models.UniqueConstraint(fields=('provider', 'collection_year', 'effective_from'), condition=Q(status='approved'), name='ilr_config_approved_start_uq'),
            models.CheckConstraint(condition=Q(status__in=('draft', 'approved')), name='ilr_config_status_ck'),
            models.CheckConstraint(condition=Q(he_applicability__in=('unconfirmed', 'not_applicable', 'applicable')), name='ilr_config_he_ck'),
            models.CheckConstraint(condition=Q(version__gte=1, revision__gte=1), name='ilr_config_positive_ck'),
        ]


class IlrLearnerReportingProfile(models.Model):
    id = models.UUIDField(primary_key=True, default=identifier, editable=False)
    provider = models.ForeignKey(IlrProviderIdentity, on_delete=models.PROTECT)
    initial_config = models.ForeignKey(IlrProviderReportingConfig, on_delete=models.PROTECT)
    learner_id = models.PositiveBigIntegerField()
    learner_uuid = models.UUIDField()
    collection_year = models.CharField(max_length=7)
    initial_reference = models.ForeignKey(IlrLearnerReference, on_delete=models.PROTECT)
    prior_profile = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT)
    prev_ukprn = models.PositiveIntegerField(null=True, blank=True)
    pm_ukprn = models.PositiveIntegerField(null=True, blank=True)
    history_state = models.CharField(max_length=24, default='new_confirmed')
    source_versions = models.JSONField(default=dict)
    revision = models.PositiveBigIntegerField(default=1)
    created_by = models.CharField(max_length=200)
    updated_by = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ilr_learner_reporting_profile'
        constraints = [
            models.UniqueConstraint(fields=('provider', 'learner_id', 'collection_year'), name='ilr_profile_learner_year_uq'),
            models.UniqueConstraint(fields=('provider', 'learner_uuid', 'collection_year'), name='ilr_profile_uuid_year_uq'),
            models.CheckConstraint(condition=Q(history_state__in=('new_confirmed', 'reconciliation_pending', 'reconciled')), name='ilr_profile_history_ck'),
            models.CheckConstraint(condition=Q(revision__gte=1, learner_id__gte=1), name='ilr_profile_positive_ck'),
        ]


class IlrLearnerFam(models.Model):
    id = models.UUIDField(primary_key=True, default=identifier, editable=False)
    profile = models.ForeignKey(IlrLearnerReportingProfile, on_delete=models.PROTECT)
    fam_type = models.CharField(max_length=3)
    fam_code = models.CharField(max_length=3)
    state = models.CharField(max_length=12, default='draft')
    source = models.CharField(max_length=32)
    evidence = models.TextField(blank=True)
    revision = models.PositiveBigIntegerField(default=1)
    created_by = models.CharField(max_length=200)
    updated_by = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ilr_learner_fam'
        constraints = [
            models.UniqueConstraint(fields=('profile', 'fam_type', 'fam_code'), name='ilr_learner_fam_uq'),
            models.CheckConstraint(condition=Q(state__in=('draft', 'confirmed', 'reported')), name='ilr_learner_fam_state_ck'),
            models.CheckConstraint(condition=Q(revision__gte=1), name='ilr_learner_fam_rev_ck'),
        ]


class IlrProviderSpecLearnerMonitoring(models.Model):
    id = models.UUIDField(primary_key=True, default=identifier, editable=False)
    profile = models.ForeignKey(IlrLearnerReportingProfile, on_delete=models.PROTECT)
    occurrence = models.CharField(max_length=1)
    value = models.CharField(max_length=20)
    state = models.CharField(max_length=12, default='draft')
    source = models.CharField(max_length=32)
    evidence = models.TextField(blank=True)
    revision = models.PositiveBigIntegerField(default=1)
    created_by = models.CharField(max_length=200)
    updated_by = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ilr_provider_spec_learner_monitoring'
        constraints = [
            models.UniqueConstraint(fields=('profile', 'occurrence'), name='ilr_learner_monitor_occurrence_uq'),
            models.CheckConstraint(condition=Q(occurrence__in=('A', 'B')), name='ilr_learner_monitor_occurrence_ck'),
            models.CheckConstraint(condition=Q(state__in=('draft', 'confirmed', 'reported')), name='ilr_learner_monitor_state_ck'),
            models.CheckConstraint(condition=Q(revision__gte=1), name='ilr_learner_monitor_rev_ck'),
        ]


class IlrLogicalEpisode(models.Model):
    id = models.UUIDField(primary_key=True, default=identifier, editable=False)
    provider = models.ForeignKey(IlrProviderIdentity, on_delete=models.PROTECT)
    learner_id = models.PositiveBigIntegerField()
    learner_uuid = models.UUIDField()
    episode_number = models.PositiveSmallIntegerField()
    base_episode = models.OneToOneField(IlrLearnerEpisode, null=True, blank=True, on_delete=models.PROTECT)
    restart_of = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT, related_name='restarts')
    transfer_of = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT, related_name='transfers')
    first_collection_year = models.CharField(max_length=7)
    origin = models.CharField(max_length=20)
    source_evidence = models.TextField(blank=True)
    created_by = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'ilr_logical_episode'
        constraints = [
            models.UniqueConstraint(fields=('provider', 'learner_uuid', 'episode_number'), name='ilr_logical_episode_number_uq'),
            models.CheckConstraint(condition=Q(episode_number__gte=1), name='ilr_logical_episode_positive_ck'),
            models.CheckConstraint(condition=Q(origin__in=('base', 'correction', 'historical')), name='ilr_logical_episode_origin_ck'),
            models.CheckConstraint(condition=Q(restart_of__isnull=True) | Q(transfer_of__isnull=True), name='ilr_logical_episode_link_ck'),
        ]


class IlrLogicalAim(models.Model):
    id = models.UUIDField(primary_key=True, default=identifier, editable=False)
    provider = models.ForeignKey(IlrProviderIdentity, on_delete=models.PROTECT)
    learner_id = models.PositiveBigIntegerField()
    learner_uuid = models.UUIDField()
    origin_episode = models.ForeignKey(IlrLogicalEpisode, on_delete=models.PROTECT)
    base_aim = models.OneToOneField(IlrLearningDelivery, null=True, blank=True, on_delete=models.PROTECT)
    origin_parent = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT, related_name='origin_components')
    restart_of = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT, related_name='restart_aims')
    aim_type = models.CharField(max_length=1)
    aim_seq_number = models.PositiveSmallIntegerField()
    swsup_aim_id = models.CharField(max_length=36, null=True, blank=True)
    first_collection_year = models.CharField(max_length=7)
    origin = models.CharField(max_length=20)
    source_evidence = models.TextField(blank=True)
    created_by = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'ilr_logical_aim'
        constraints = [
            models.UniqueConstraint(fields=('provider', 'learner_uuid', 'aim_seq_number'), name='ilr_logical_aim_sequence_uq'),
            models.CheckConstraint(condition=Q(aim_seq_number__gte=1, aim_seq_number__lte=98), name='ilr_logical_aim_range_ck'),
            models.CheckConstraint(condition=Q(aim_type__in=('1', '3')), name='ilr_logical_aim_type_ck'),
            models.CheckConstraint(condition=Q(origin__in=('base', 'correction', 'historical')), name='ilr_logical_aim_origin_ck'),
        ]


class IlrReportingRevision(models.Model):
    id = models.UUIDField(primary_key=True, default=identifier, editable=False)
    profile = models.ForeignKey(IlrLearnerReportingProfile, on_delete=models.PROTECT)
    provider_config = models.ForeignKey(IlrProviderReportingConfig, on_delete=models.PROTECT)
    reference = models.ForeignKey(IlrLearnerReference, on_delete=models.PROTECT)
    number = models.PositiveIntegerField()
    base_revision = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT, related_name='successors')
    prior_accepted_revision = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT, related_name='continuations')
    request_key = models.UUIDField(unique=True)
    request_sha256 = models.CharField(max_length=64)
    origin = models.CharField(max_length=20, default='internal')
    canonical_snapshot = models.TextField()
    snapshot_sha256 = models.CharField(max_length=64)
    source_digest = models.CharField(max_length=64)
    schema_release = models.CharField(max_length=40)
    schema_sha256 = models.CharField(max_length=64)
    validation_release = models.CharField(max_length=40)
    validation_sha256 = models.CharField(max_length=64)
    catalogue_release = models.CharField(max_length=40)
    catalogue_sha256 = models.CharField(max_length=64)
    lars_release = models.CharField(max_length=40)
    lars_sha256 = models.CharField(max_length=64)
    reason = models.TextField()
    created_by = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'ilr_reporting_revision'
        permissions = [
            ('verify_learner_ilr', 'Can verify learner ILR reporting candidates'),
            ('export_learner_ilr', 'Can generate individual diagnostic ILR XML'),
        ]
        constraints = [models.UniqueConstraint(fields=('profile', 'number'), name='ilr_reporting_revision_number_uq')]


class IlrCorrectionDraft(models.Model):
    id = models.UUIDField(primary_key=True, default=identifier, editable=False)
    profile = models.ForeignKey(IlrLearnerReportingProfile, on_delete=models.PROTECT)
    base_revision = models.ForeignKey(IlrReportingRevision, null=True, blank=True, on_delete=models.PROTECT)
    target_episode = models.ForeignKey(IlrLogicalEpisode, null=True, blank=True, on_delete=models.PROTECT)
    target_aim = models.ForeignKey(IlrLogicalAim, null=True, blank=True, on_delete=models.PROTECT)
    changes = models.JSONField(default=dict)
    draft_revision = models.PositiveBigIntegerField(default=1)
    status = models.CharField(max_length=12, default='open')
    reason = models.TextField()
    open_request_key = models.UUIDField(unique=True)
    request_sha256 = models.CharField(max_length=64)
    source_digest = models.CharField(max_length=64)
    created_by = models.CharField(max_length=200)
    updated_by = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    sealed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'ilr_correction_draft'
        constraints = [
            models.UniqueConstraint(fields=('profile',), condition=Q(status='open'), name='ilr_correction_one_open_uq'),
            models.CheckConstraint(condition=Q(draft_revision__gte=1), name='ilr_correction_rev_ck'),
            models.CheckConstraint(condition=Q(status__in=('open', 'sealed', 'abandoned')), name='ilr_correction_status_ck'),
        ]


class IlrBatchDecision(models.Model):
    id = models.UUIDField(primary_key=True, default=identifier, editable=False)
    profile = models.ForeignKey(IlrLearnerReportingProfile, on_delete=models.PROTECT)
    episode = models.ForeignKey(IlrLogicalEpisode, null=True, blank=True, on_delete=models.PROTECT)
    aim = models.ForeignKey(IlrLogicalAim, null=True, blank=True, on_delete=models.PROTECT)
    collection_year = models.CharField(max_length=7)
    decision = models.CharField(max_length=8)
    reason = models.TextField()
    actor = models.CharField(max_length=200)
    request_key = models.UUIDField(unique=True)
    request_sha256 = models.CharField(max_length=64)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'ilr_batch_decision'
        constraints = [models.CheckConstraint(condition=Q(decision__in=('include', 'exclude', 'force')),
                                              name='ilr_batch_decision_choice_ck')]


class IlrReportingAuditEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=identifier, editable=False)
    provider = models.ForeignKey(IlrProviderIdentity, on_delete=models.PROTECT)
    config = models.ForeignKey(IlrProviderReportingConfig, null=True, blank=True, on_delete=models.PROTECT)
    profile = models.ForeignKey(IlrLearnerReportingProfile, null=True, blank=True, on_delete=models.PROTECT)
    episode = models.ForeignKey(IlrLogicalEpisode, null=True, blank=True, on_delete=models.PROTECT)
    aim = models.ForeignKey(IlrLogicalAim, null=True, blank=True, on_delete=models.PROTECT)
    revision = models.ForeignKey(IlrReportingRevision, null=True, blank=True, on_delete=models.PROTECT)
    event_seq = models.PositiveIntegerField(null=True, blank=True)
    event_type = models.CharField(max_length=40)
    revision_state = models.CharField(max_length=24, null=True, blank=True)
    snapshot_sha256 = models.CharField(max_length=64, null=True, blank=True)
    artifact_sha256 = models.CharField(max_length=64, null=True, blank=True)
    external_return_ref = models.CharField(max_length=100, null=True, blank=True)
    before_sha256 = models.CharField(max_length=64, null=True, blank=True)
    after_sha256 = models.CharField(max_length=64, null=True, blank=True)
    metadata = models.JSONField(default=dict)
    actor = models.CharField(max_length=200)
    reason = models.TextField()
    request_key = models.UUIDField(null=True, blank=True, unique=True)
    request_sha256 = models.CharField(max_length=64, null=True, blank=True)
    occurred_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'ilr_reporting_audit_event'
        constraints = [models.UniqueConstraint(fields=('revision', 'event_seq'), condition=Q(revision__isnull=False), name='ilr_audit_revision_seq_uq')]
