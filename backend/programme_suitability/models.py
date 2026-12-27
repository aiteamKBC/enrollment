import uuid

from django.db import models
from django.db.models.deletion import PROTECT
from django.db.models import Q
from django.db.models.functions import Now

from .catalog_models import (
    CatalogCohort, CatalogDelivery, CatalogGroup, CatalogKsb, CatalogModule, CatalogModuleRevision,
    CatalogProgramme, CatalogWeeklyTopic,
)
from .ilr_template_models import IlrProgrammeTemplateDraft, IlrProgrammeTemplateVersion, IlrTemplateAim, IlrTemplateEvent
from .learner_ilr_models import (IlrLearnerEpisode, IlrLearningDelivery, IlrAimFam,
    IlrAimFinancialRecord, IlrAimHoursRecord, IlrAimProviderMonitoring, IlrLearnerEvent)
from .phase4b_identity_models import IlrProviderIdentity, IlrLearnerReference
from .phase4b_models import (IlrProviderReportingConfig, IlrLearnerReportingProfile,
    IlrLearnerFam, IlrProviderSpecLearnerMonitoring, IlrLogicalEpisode,
    IlrLogicalAim, IlrCorrectionDraft, IlrReportingRevision,
    IlrBatchDecision, IlrReportingAuditEvent)
from .phase7_models import IlrBatch, IlrBatchMembership, IlrXmlArtifact
from .phase8b_access_models import (IlrProviderStaffGrant, IlrLearnerProviderAssignment,
    IlrProgrammeProviderAssignment)


class LearnerCoachAssignment(models.Model):
    """Authoritative provenance for new Skills Coach assignments.

    A missing row means a protected historical name/email assignment. The
    existing learner and profile contact fields remain projections for legacy
    readers; they are never used to infer that an old assignment is inherited.
    """

    MODE_INHERIT = 'inherit'
    MODE_INDIVIDUAL = 'individual'
    MODE_PROVISIONAL = 'provisional'
    MODE_UNASSIGNED = 'unassigned'
    MODES = ((MODE_INHERIT, 'Group default'), (MODE_INDIVIDUAL, 'Individual'),
             (MODE_PROVISIONAL, 'Automatic provisional'),
             (MODE_UNASSIGNED, 'Explicitly unassigned'))

    learner_id = models.BigIntegerField(unique=True)
    mode = models.CharField(max_length=16, choices=MODES)
    staff = models.ForeignKey('learner_api.StaffUser', to_field='uuid', null=True,
                              blank=True, on_delete=PROTECT, related_name='+')
    group = models.ForeignKey(CatalogGroup, null=True, blank=True,
                              on_delete=PROTECT, related_name='+')
    booking_review_required = models.BooleanField(default=False)
    revision = models.PositiveIntegerField(default=1)
    history = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'learner_coach_assignments'


class CoachDirectoryConfiguration(models.Model):
    """Stable identity and internal booking option for an existing directory row.

    ``directory_id`` references the legacy login.coach_directory table, whose
    external links and public slug are deliberately left in place.
    """

    directory_id = models.BigIntegerField(unique=True)
    staff = models.OneToOneField('learner_api.StaffUser', to_field='uuid',
                                 on_delete=PROTECT, related_name='+')
    internal_first_session_enabled = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'coach_directory_configurations'


class ExternalFirstSessionBooking(models.Model):
    """Local evidence for a Microsoft Bookings owned First Learning Session.

    This never represents an Outlook event created by this application. The
    appointment identity and dates become authoritative only after a Bookings
    read matches the learner, service, and assigned Skills Coach exactly.
    """

    learner_id = models.BigIntegerField(unique=True)
    staff = models.ForeignKey('learner_api.StaffUser', to_field='uuid', on_delete=PROTECT, related_name='+')
    directory_id = models.BigIntegerField()
    business_id = models.CharField(max_length=255)
    service_id = models.CharField(max_length=255)
    booking_staff_id = models.CharField(max_length=255)
    appointment_id = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=24, default='pending')
    start_at = models.DateTimeField(null=True, blank=True)
    end_at = models.DateTimeField(null=True, blank=True)
    meeting_link = models.URLField(max_length=1000, blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    history = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'external_first_session_bookings'
        constraints = [models.UniqueConstraint(
            fields=('business_id', 'appointment_id'),
            condition=~Q(appointment_id=''), name='unique_external_first_session_appointment')]


class CohortGroupPool(models.Model):
    """Enrolment-owned, owner-verified capacity baseline; never created on GET."""
    programme_id = models.CharField(max_length=100)
    cohort_id = models.CharField(max_length=100)
    verified_members = models.JSONField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    verification_evidence = models.TextField(blank=True)

    class Meta:
        db_table = 'cohort_group_pools'
        constraints = [models.UniqueConstraint(fields=('programme_id', 'cohort_id'), name='unique_group_capacity_pool')]


class CohortGroupAllocation(models.Model):
    learner_id = models.BigIntegerField(unique=True)
    learner_kind = models.CharField(max_length=20)
    pool = models.ForeignKey(CohortGroupPool, on_delete=models.PROTECT)
    group_id = models.CharField(max_length=100, blank=True)
    group_name = models.CharField(max_length=200, blank=True)
    seat = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=32, default='assigned', db_default='assigned')
    # Pre-rollout rows remain historical and are never adopted by the new workflow.
    managed_by_auto_allocation = models.BooleanField(default=False, db_default=False)
    updated_at = models.DateTimeField(auto_now=True, db_default=Now())
    pathway = models.CharField(max_length=100, blank=True)
    academic_ids = models.JSONField()
    offerings = models.JSONField()
    configuration_version = models.BigIntegerField()
    selection_revision = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'cohort_group_allocations'
        constraints = [
            models.UniqueConstraint(fields=('pool', 'group_id', 'seat'), name='unique_group_capacity_seat'),
            models.CheckConstraint(
                condition=(Q(status='assigned', seat__gte=1) & ~Q(group_id='')
                           | Q(status__in=('awaiting_group', 'review_required', 'withdrawn'),
                               seat__isnull=True, group_id='', group_name='')),
                name='group_allocation_state_valid',
            ),
        ]


class CohortGroupAllocationEvent(models.Model):
    allocation = models.ForeignKey(CohortGroupAllocation, on_delete=models.PROTECT, related_name='events')
    event_type = models.CharField(max_length=40)
    actor = models.CharField(max_length=200)
    reason = models.TextField(blank=True)
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'cohort_group_allocation_events'


class Assessment(models.Model):
    # Learner ids are unique across the enrolment service's Created_users table.
    learner_id = models.BigIntegerField(unique=True)
    learner_kind = models.CharField(max_length=20)
    configuration_version = models.BigIntegerField()
    configuration = models.JSONField()
    pathway = models.CharField(max_length=30)
    responses = models.JSONField(default=dict)
    result = models.JSONField(default=dict)
    selected_programme = models.CharField(max_length=20, blank=True)
    alternative_selection_reason = models.TextField(max_length=1000, null=True, blank=True)
    programme_selection_source = models.CharField(max_length=40, default="LEGACY")
    original_preference = models.CharField(max_length=20, blank=True)
    review_status = models.CharField(max_length=40, default="PRELIMINARY_RECOMMENDATION")
    review = models.JSONField(default=dict)
    history = models.JSONField(default=list)
    revision = models.PositiveIntegerField(default=1)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    selection_confirmed_at = models.DateTimeField(null=True, blank=True)
    modules_configuration = models.JSONField(null=True, blank=True)
    modules_configuration_version = models.BigIntegerField(null=True, blank=True)
    modules_selection = models.JSONField(null=True, blank=True)
    modules_revision = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "programme_suitability_assessments"


class ModuleConfigurationDraft(models.Model):
    actor_key = models.CharField(max_length=200, primary_key=True)
    base_version = models.BigIntegerField(null=True, blank=True)
    configuration = models.JSONField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'programme_modules_admin_drafts'


class SkillsRadarScreeningSetting(models.Model):
    """One provider-wide, non-decisional screening threshold and its edit trail."""

    key = models.CharField(max_length=32, primary_key=True)
    threshold_percent = models.PositiveSmallIntegerField(default=50)
    minimum_high_rated_hard_ksbs = models.PositiveSmallIntegerField(default=2)
    minimum_qualifying_rating = models.PositiveSmallIntegerField(default=5)
    maximum_qualifying_rating = models.PositiveSmallIntegerField(default=9)
    revision = models.PositiveBigIntegerField(default=1)
    history = models.JSONField(default=list)
    updated_by = models.CharField(max_length=200, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'programme_skills_radar_screening_settings'


class SuitabilityRplReport(models.Model):
    """Admin-owned suitability/RPL assessment for one enrolment context.

    ``context_key`` identifies the learner's programme/enrolment combination,
    rather than the learner alone.  The JSON snapshot is deliberately frozen
    when a report is first saved so later wizard or programme publications do
    not rewrite what the assessor reviewed.
    """

    STATUS_DRAFT = 'draft'
    STATUS_FINALISED = 'finalised'
    STATUS_CHOICES = ((STATUS_DRAFT, 'Draft'), (STATUS_FINALISED, 'Finalised'))

    SUITABILITY_NOT_ASSESSED = 'not_assessed'
    SUITABILITY_SUITABLE = 'suitable'
    SUITABILITY_FURTHER_ASSESSMENT = 'further_assessment'
    SUITABILITY_UNSUITABLE = 'unsuitable'
    SUITABILITY_CHOICES = (
        (SUITABILITY_NOT_ASSESSED, 'Not assessed'),
        (SUITABILITY_SUITABLE, 'Suitable'),
        (SUITABILITY_FURTHER_ASSESSMENT, 'Further assessment required'),
        (SUITABILITY_UNSUITABLE, 'Unsuitable'),
    )

    learner_kind = models.CharField(max_length=20)
    learner_id = models.BigIntegerField()
    context_key = models.CharField(max_length=64)
    programme_id = models.CharField(max_length=100, blank=True)
    programme_name = models.TextField(blank=True)
    enrolment_reference = models.CharField(max_length=200, blank=True)
    practical_start_date = models.CharField(max_length=32, blank=True)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    report_reference = models.CharField(max_length=100, unique=True)
    report_version = models.PositiveIntegerField(default=1)
    revision = models.PositiveIntegerField(default=1)
    parent_report = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT, related_name='amended_versions')
    amendment_reason = models.TextField(blank=True)

    relevant_prior_learning = models.BooleanField(null=True, blank=True)
    reduction_justified = models.BooleanField(null=True, blank=True)
    assessor_evidence_review = models.TextField(blank=True)
    no_reduction_reason = models.TextField(blank=True)
    suitability_outcome = models.CharField(
        max_length=32, choices=SUITABILITY_CHOICES, default=SUITABILITY_NOT_ASSESSED,
    )
    final_summary = models.TextField(blank=True)

    suitability_justification = models.TextField(blank=True)
    suitability_ai_metadata = models.JSONField(default=dict, blank=True)
    suitability_reviewed_by = models.BigIntegerField(null=True, blank=True)
    suitability_reviewed_by_name = models.CharField(max_length=200, blank=True)
    suitability_reviewed_at = models.DateTimeField(null=True, blank=True)

    rpl_justification = models.TextField(blank=True)
    rpl_ai_metadata = models.JSONField(default=dict, blank=True)
    rpl_reviewed_by = models.BigIntegerField(null=True, blank=True)
    rpl_reviewed_by_name = models.CharField(max_length=200, blank=True)
    rpl_reviewed_at = models.DateTimeField(null=True, blank=True)
    cv_extraction_acknowledged = models.BooleanField(default=False)
    cv_extraction_acknowledged_by = models.BigIntegerField(null=True, blank=True)
    cv_extraction_acknowledged_at = models.DateTimeField(null=True, blank=True)
    cv_extraction_acknowledgement_reason = models.TextField(blank=True)
    cv_source_document_id = models.CharField(max_length=200, blank=True)
    cv_source_container = models.CharField(max_length=100, blank=True)
    cv_source_blob_name = models.TextField(blank=True)
    cv_source_blob_hash = models.CharField(max_length=64, blank=True)
    cv_extractor_version = models.CharField(max_length=40, blank=True)

    source_snapshot = models.JSONField(default=dict)
    source_versions = models.JSONField(default=dict)
    source_snapshot_hash = models.CharField(max_length=64)

    created_by = models.BigIntegerField(null=True, blank=True)
    updated_by = models.BigIntegerField(null=True, blank=True)
    finalised_by = models.BigIntegerField(null=True, blank=True)
    finalised_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'suitability_rpl_reports'
        constraints = [
            models.UniqueConstraint(
                fields=('learner_kind', 'learner_id', 'context_key'),
                condition=Q(status='draft'),
                name='unique_draft_suitability_rpl_context',
            ),
        ]
        indexes = [
            models.Index(
                fields=('learner_kind', 'learner_id', 'context_key'),
                name='suit_rpl_context_idx',
            ),
        ]


class SuitabilityRplReduction(models.Model):
    report = models.ForeignKey(
        SuitabilityRplReport, on_delete=models.CASCADE, related_name='reductions',
    )
    module_id = models.CharField(max_length=200)
    module_title = models.TextField()
    planned_hours = models.DecimalField(max_digits=9, decimal_places=2)
    reduced_hours = models.DecimalField(max_digits=9, decimal_places=2)
    ksb_codes = models.JSONField(default=list, blank=True)
    evidence = models.TextField()
    assessor_comments = models.TextField(blank=True)
    display_order = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = 'suitability_rpl_reductions'
        ordering = ('display_order', 'id')
        constraints = [
            models.UniqueConstraint(
                fields=('report', 'module_id'), name='unique_suitability_rpl_module',
            ),
        ]


class SuitabilityCvExtraction(models.Model):
    """Private, versioned text extracted from one approved CV blob."""
    STATUS_PENDING = 'pending'
    STATUS_READY = 'ready'
    STATUS_UNSUPPORTED = 'unsupported'
    STATUS_FAILED = 'failed'
    STATUS_CHOICES = tuple((value, value.replace('_', ' ').title()) for value in (STATUS_PENDING, STATUS_READY, STATUS_UNSUPPORTED, STATUS_FAILED))

    learner_kind = models.CharField(max_length=20)
    learner_id = models.BigIntegerField()
    source_document_id = models.CharField(max_length=200)
    source_container = models.CharField(max_length=100)
    source_blob_name = models.TextField()
    source_blob_hash = models.CharField(max_length=64)
    source_filename = models.CharField(max_length=255, blank=True)
    source_content_type = models.CharField(max_length=160, blank=True)
    extractor_version = models.CharField(max_length=40, default='cv-text-v1')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING)
    extracted_text = models.TextField(blank=True)
    error_code = models.CharField(max_length=80, blank=True)
    extracted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'suitability_cv_extractions'
        constraints = [models.UniqueConstraint(fields=('learner_kind', 'learner_id', 'source_document_id', 'source_blob_hash'), name='unique_suitability_cv_source')]
        indexes = [models.Index(fields=('learner_kind', 'learner_id', 'source_document_id'), name='suit_cv_learner_doc_idx')]


class SuitabilityRplDocumentSignature(models.Model):
    """One immutable signer record for one issued Suitability/RPL PDF.

    ``issued_document_id`` is the UUID of the existing immutable
    ``Document_Template_Issues`` row. It is intentionally stored as a value,
    rather than a Django FK, because that table is managed outside Django
    migrations and lives in the ``enrolment`` schema.
    """

    ROLE_ADMIN = 'admin'
    ROLE_LEARNER = 'learner'
    ROLE_EMPLOYER = 'employer'
    ROLE_CHOICES = (
        (ROLE_ADMIN, 'Admin / assessor'),
        (ROLE_LEARNER, 'Learner'),
        (ROLE_EMPLOYER, 'Employer / line manager'),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    issued_document_id = models.UUIDField()
    document_key = models.CharField(max_length=64, default='suitability-rpl-report')
    learner_kind = models.CharField(max_length=20)
    learner_id = models.BigIntegerField()
    report_id = models.BigIntegerField()
    report_version = models.PositiveIntegerField()
    report_revision = models.PositiveIntegerField()
    pdf_sha256 = models.CharField(max_length=64)
    signer_role = models.CharField(max_length=20, choices=ROLE_CHOICES)
    login_account_id = models.BigIntegerField()
    signer_subject_type = models.CharField(max_length=20)
    signer_subject_id = models.BigIntegerField()
    signer_name = models.CharField(max_length=200)
    signature_method = models.CharField(max_length=32, default='drawn')
    signature = models.TextField()
    consent_version = models.CharField(max_length=40, default='suitability-rpl-sign-v1')
    consent_text = models.TextField()
    consented_at = models.DateTimeField()
    signed_at = models.DateTimeField()
    ip_address = models.TextField(blank=True)
    user_agent = models.TextField(blank=True)
    audit_metadata = models.JSONField(default=dict)

    class Meta:
        db_table = 'suitability_rpl_document_signatures'
        constraints = [
            models.UniqueConstraint(
                fields=('issued_document_id', 'signer_role'),
                name='unique_suit_rpl_issue_signature_role',
            ),
        ]
        indexes = [
            models.Index(fields=('learner_kind', 'learner_id', 'issued_document_id'), name='suit_rpl_sig_issue_idx'),
        ]


class SigningInvitation(models.Model):
    """One recipient and one exact issued package; attempts are retained separately."""

    learner_id = models.BigIntegerField()
    role = models.CharField(max_length=12)
    package_fingerprint = models.CharField(max_length=64)
    recipient_email = models.EmailField(max_length=320)
    cc_email = models.EmailField(max_length=320, blank=True)
    status = models.CharField(max_length=16, default='sending')
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'signing_invitations'
        constraints = [models.UniqueConstraint(
            fields=('learner_id', 'role', 'package_fingerprint', 'recipient_email', 'cc_email'),
            name='unique_signing_invitation_package',
        )]


class SigningInvitationAttempt(models.Model):
    invitation = models.ForeignKey(SigningInvitation, on_delete=models.PROTECT, related_name='attempts')
    request_key = models.UUIDField(unique=True)
    sender_account_id = models.BigIntegerField(null=True, blank=True)
    attempted_at = models.DateTimeField(auto_now_add=True)
    provider_status = models.CharField(max_length=16, default='sending')
    provider_error = models.CharField(max_length=500, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    resend = models.BooleanField(default=False)

    class Meta:
        db_table = 'signing_invitation_attempts'
