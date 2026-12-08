"""Unmanaged mappings for the reviewed enrolment schema installation script."""
import uuid
from django.db import models


class Contract(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organisation_id = models.IntegerField()
    status = models.TextField(default='draft')
    revision = models.PositiveIntegerField(default=1)
    draft_answers = models.JSONField(default=dict)
    draft_source = models.JSONField(default=dict)
    template_version_id = models.UUIDField(null=True)
    current_issue_id = models.UUIDField(null=True)
    provider_signature_required = models.BooleanField(default=True)
    submitted_at = models.DateTimeField(null=True)
    completed_at = models.DateTimeField(null=True)
    superseded_by_id = models.UUIDField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = 'enrolment_api'
        managed = False
        db_table = 'enrolment"."Contract_of_services'


class ContractScope(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    contract = models.ForeignKey(Contract, on_delete=models.DO_NOTHING, related_name='scopes')
    learner_id = models.BigIntegerField()
    programme_source = models.TextField()
    programme_ref = models.TextField(null=True)
    programme_snapshot = models.JSONField(default=dict)
    learner_snapshot = models.JSONField(default=dict)
    organisation_snapshot = models.JSONField(default=dict)
    representative_snapshot = models.JSONField(default=dict)
    status = models.TextField(default='active')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'enrolment_api'
        managed = False
        db_table = 'enrolment"."Contract_scopes'


class EmployerMembership(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    contact_id = models.BigIntegerField()
    organisation_id = models.IntegerField()
    verification_status = models.TextField(default='pending')
    approved_by_account_id = models.BigIntegerField(null=True)
    approved_at = models.DateTimeField(null=True)
    ended_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'enrolment_api'
        managed = False
        db_table = 'enrolment"."Employer_organisation_memberships'


class ManagerAssignment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    learner_id = models.BigIntegerField()
    organisation_id = models.IntegerField()
    membership = models.ForeignKey(EmployerMembership, on_delete=models.DO_NOTHING)
    contract_scope = models.ForeignKey(ContractScope, on_delete=models.DO_NOTHING)
    assigned_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True)
    ended_by_account_id = models.BigIntegerField(null=True)

    class Meta:
        app_label = 'enrolment_api'
        managed = False
        db_table = 'enrolment"."Learner_line_manager_assignments'


class ContractCorrection(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    contract = models.ForeignKey(Contract, on_delete=models.DO_NOTHING)
    scope = models.ForeignKey(ContractScope, null=True, on_delete=models.DO_NOTHING)
    target_kind = models.TextField()
    target_id = models.TextField()
    field_key = models.TextField()
    original_value = models.JSONField(null=True)
    proposed_value = models.JSONField()
    reason = models.TextField()
    sensitive = models.BooleanField()
    status = models.TextField(default='pending')
    requested_by_email = models.TextField()
    requested_at = models.DateTimeField(auto_now_add=True)
    decided_by_account_id = models.BigIntegerField(null=True)
    decided_at = models.DateTimeField(null=True)
    decision_reason = models.TextField(null=True)
    applied_at = models.DateTimeField(null=True)

    class Meta:
        app_label = 'enrolment_api'
        managed = False
        db_table = 'enrolment"."Contract_corrections'


class ContractInvitation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    contract = models.ForeignKey(Contract, on_delete=models.DO_NOTHING)
    scope = models.ForeignKey(ContractScope, null=True, on_delete=models.DO_NOTHING)
    recipient_email = models.TextField()
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True)
    used_at = models.DateTimeField(null=True)
    email_verified_at = models.DateTimeField(null=True)
    otp_hash = models.CharField(max_length=64, null=True)
    otp_expires_at = models.DateTimeField(null=True)
    otp_attempts = models.PositiveIntegerField(default=0)
    created_by_account_id = models.BigIntegerField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'enrolment_api'
        managed = False
        db_table = 'enrolment"."Contract_invitations'


class ContractSignature(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    contract = models.ForeignKey(Contract, on_delete=models.DO_NOTHING)
    issue_id = models.UUIDField()
    signer_party = models.TextField()
    contact_id = models.BigIntegerField(null=True)
    account_id = models.BigIntegerField(null=True)
    signer_name = models.TextField()
    verified_email = models.TextField()
    signature_method = models.TextField()
    signature_data = models.TextField()
    authority_declared = models.BooleanField(default=False)
    consent_version = models.TextField()
    pdf_sha256 = models.CharField(max_length=64)
    signed_at = models.DateTimeField()
    ip_address = models.TextField(null=True)
    user_agent = models.TextField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'enrolment_api'
        managed = False
        db_table = 'enrolment"."Contract_signatures'


class ContractRequirement(models.Model):
    learner_id = models.BigIntegerField(primary_key=True)
    required = models.BooleanField()
    policy_version = models.TextField()
    effective_at = models.DateTimeField()
    reason = models.TextField()
    decided_by_account_id = models.BigIntegerField(null=True)
    decided_at = models.DateTimeField(auto_now_add=True)
    satisfied_by_scope = models.ForeignKey(ContractScope, null=True, on_delete=models.DO_NOTHING)

    class Meta:
        app_label = 'enrolment_api'
        managed = False
        db_table = 'enrolment"."Contract_onboarding_requirements'


class AssessmentAccessOverride(models.Model):
    """Immutable, learner-scoped decisions for the assessment gate only."""
    id = models.BigAutoField(primary_key=True)
    learner_id = models.BigIntegerField()
    revision = models.PositiveIntegerField()
    previous_state = models.BooleanField()
    new_state = models.BooleanField()
    reason = models.TextField()
    actor_account_id = models.BigIntegerField()
    actor_email = models.TextField()
    occurred_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'enrolment_api'
        managed = False
        db_table = 'enrolment"."Contract_assessment_access_overrides'


class ExternalContractDocument(models.Model):
    """Immutable external evidence, separate from system-issued artifacts."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    learner_id = models.BigIntegerField()
    filename = models.TextField()
    content = models.BinaryField()
    size_bytes = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    uploaded_by_account_id = models.BigIntegerField()
    uploaded_by_email = models.TextField()
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'enrolment_api'
        managed = False
        db_table = 'enrolment"."Contract_external_documents'


class ExternalContractDocumentEvent(models.Model):
    id = models.BigAutoField(primary_key=True)
    document = models.ForeignKey(ExternalContractDocument, on_delete=models.DO_NOTHING)
    action = models.TextField()
    reason = models.TextField()
    actor_account_id = models.BigIntegerField()
    actor_email = models.TextField()
    occurred_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'enrolment_api'
        managed = False
        db_table = 'enrolment"."Contract_external_document_events'


class ContractEvent(models.Model):
    id = models.BigAutoField(primary_key=True)
    contract = models.ForeignKey(Contract, on_delete=models.DO_NOTHING)
    scope = models.ForeignKey(ContractScope, null=True, on_delete=models.DO_NOTHING)
    event_type = models.TextField()
    actor_account_id = models.BigIntegerField(null=True)
    actor_email = models.TextField(null=True)
    details = models.JSONField(default=dict)
    occurred_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'enrolment_api'
        managed = False
        db_table = 'enrolment"."Contract_events'
