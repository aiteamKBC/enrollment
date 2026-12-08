-- REVIEW ONLY. Additive PostgreSQL DDL; never run against the shared database during Phase 4.
-- Install after the learner, organisation contact, login and document-template tables.

CREATE TABLE IF NOT EXISTS enrolment."Contract_of_services" (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 organisation_id integer NOT NULL REFERENCES enrolment."Organisations"(id) ON DELETE RESTRICT,
 status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','invited','correction_pending','ready_to_issue','awaiting_employer_signature','awaiting_provider_signature','completed','cancelled','superseded')),
 revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
 draft_answers jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(draft_answers)='object'),
 draft_source jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(draft_source)='object'),
 template_version_id uuid REFERENCES enrolment."Document_Template_Versions"(id) ON DELETE RESTRICT,
 current_issue_id uuid REFERENCES enrolment."Document_Template_Issues"(id) ON DELETE RESTRICT,
 provider_signature_required boolean NOT NULL DEFAULT true,
 submitted_at timestamptz,
 completed_at timestamptz,
 superseded_by_id uuid REFERENCES enrolment."Contract_of_services"(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
 CHECK (status <> 'completed' OR (completed_at IS NOT NULL AND current_issue_id IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS cos_org_idx ON enrolment."Contract_of_services"(organisation_id, created_at DESC);

CREATE TABLE IF NOT EXISTS enrolment."Contract_scopes" (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 contract_id uuid NOT NULL REFERENCES enrolment."Contract_of_services"(id) ON DELETE RESTRICT,
 learner_id bigint NOT NULL REFERENCES enrolment."Created_users"(id) ON DELETE RESTRICT,
 programme_source text NOT NULL,
 programme_ref text,
 programme_snapshot jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(programme_snapshot)='object'),
 learner_snapshot jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(learner_snapshot)='object'),
 organisation_snapshot jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(organisation_snapshot)='object'),
 representative_snapshot jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(representative_snapshot)='object'),
 status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','superseded')),
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE NULLS NOT DISTINCT (contract_id, learner_id, programme_source, programme_ref),
 UNIQUE (id, learner_id),
 UNIQUE (id, learner_id, contract_id)
);
CREATE INDEX IF NOT EXISTS cos_scope_learner_idx ON enrolment."Contract_scopes"(learner_id, status);

CREATE TABLE IF NOT EXISTS enrolment."Employer_organisation_memberships" (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 contact_id bigint NOT NULL REFERENCES enrolment.organisation_contacts(id) ON DELETE RESTRICT,
 organisation_id integer NOT NULL REFERENCES enrolment."Organisations"(id) ON DELETE RESTRICT,
 verification_status text NOT NULL DEFAULT 'pending' CHECK (verification_status IN ('pending','verified','rejected')),
 approved_by_account_id bigint REFERENCES login."Login_accounts"(id) ON DELETE RESTRICT,
 approved_at timestamptz, ended_at timestamptz,
 created_at timestamptz NOT NULL DEFAULT now(),
 CHECK (verification_status <> 'verified' OR approved_at IS NOT NULL),
 UNIQUE (id, organisation_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS cos_active_membership_uniq ON enrolment."Employer_organisation_memberships"(contact_id, organisation_id) WHERE ended_at IS NULL;
CREATE INDEX IF NOT EXISTS cos_membership_org_idx ON enrolment."Employer_organisation_memberships"(organisation_id, verification_status);

CREATE TABLE IF NOT EXISTS enrolment."Learner_line_manager_assignments" (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 learner_id bigint NOT NULL REFERENCES enrolment."Created_users"(id) ON DELETE RESTRICT,
 organisation_id integer NOT NULL REFERENCES enrolment."Organisations"(id) ON DELETE RESTRICT,
 membership_id uuid NOT NULL,
 contract_scope_id uuid NOT NULL,
 assigned_at timestamptz NOT NULL DEFAULT now(), ended_at timestamptz,
 ended_by_account_id bigint REFERENCES login."Login_accounts"(id) ON DELETE RESTRICT,
 FOREIGN KEY (membership_id, organisation_id) REFERENCES enrolment."Employer_organisation_memberships"(id, organisation_id) ON DELETE RESTRICT,
 FOREIGN KEY (contract_scope_id, learner_id) REFERENCES enrolment."Contract_scopes"(id, learner_id) ON DELETE RESTRICT
);
CREATE UNIQUE INDEX IF NOT EXISTS cos_active_manager_uniq ON enrolment."Learner_line_manager_assignments"(learner_id) WHERE ended_at IS NULL;
CREATE INDEX IF NOT EXISTS cos_manager_membership_idx ON enrolment."Learner_line_manager_assignments"(membership_id) WHERE ended_at IS NULL;

CREATE TABLE IF NOT EXISTS enrolment."Contract_invitations" (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 contract_id uuid NOT NULL REFERENCES enrolment."Contract_of_services"(id) ON DELETE RESTRICT,
 scope_id uuid REFERENCES enrolment."Contract_scopes"(id) ON DELETE RESTRICT,
 recipient_email text NOT NULL, token_hash char(64) NOT NULL UNIQUE,
 expires_at timestamptz NOT NULL, revoked_at timestamptz, used_at timestamptz,
 email_verified_at timestamptz, otp_hash char(64), otp_expires_at timestamptz,
 otp_attempts integer NOT NULL DEFAULT 0 CHECK (otp_attempts >= 0),
 created_by_account_id bigint REFERENCES login."Login_accounts"(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS cos_invitation_contract_idx ON enrolment."Contract_invitations"(contract_id, expires_at DESC);

CREATE TABLE IF NOT EXISTS enrolment."Contract_corrections" (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 contract_id uuid NOT NULL REFERENCES enrolment."Contract_of_services"(id) ON DELETE RESTRICT,
 scope_id uuid REFERENCES enrolment."Contract_scopes"(id) ON DELETE RESTRICT,
 target_kind text NOT NULL CHECK (target_kind IN ('organisation','learner','representative','programme')),
 target_id text NOT NULL, field_key text NOT NULL,
 original_value jsonb, proposed_value jsonb NOT NULL,
 reason text NOT NULL CHECK (length(btrim(reason)) > 0), sensitive boolean NOT NULL,
 status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected','stale','applied')),
 requested_by_email text NOT NULL, requested_at timestamptz NOT NULL DEFAULT now(),
 decided_by_account_id bigint REFERENCES login."Login_accounts"(id) ON DELETE RESTRICT,
 decided_at timestamptz, decision_reason text, applied_at timestamptz,
 CHECK (status = 'pending' OR decided_at IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS cos_pending_correction_idx ON enrolment."Contract_corrections"(contract_id, sensitive) WHERE status='pending';

CREATE TABLE IF NOT EXISTS enrolment."Contract_signatures" (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 contract_id uuid NOT NULL REFERENCES enrolment."Contract_of_services"(id) ON DELETE RESTRICT,
 issue_id uuid NOT NULL REFERENCES enrolment."Document_Template_Issues"(id) ON DELETE RESTRICT,
 signer_party text NOT NULL CHECK (signer_party IN ('employer_representative','provider')),
 contact_id bigint REFERENCES enrolment.organisation_contacts(id) ON DELETE RESTRICT,
 account_id bigint REFERENCES login."Login_accounts"(id) ON DELETE RESTRICT,
 signer_name text NOT NULL, verified_email text NOT NULL,
 signature_method text NOT NULL, signature_data text NOT NULL,
 authority_declared boolean NOT NULL DEFAULT false,
 consent_version text NOT NULL, pdf_sha256 char(64) NOT NULL,
 signed_at timestamptz NOT NULL, ip_address text, user_agent text,
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(issue_id, signer_party),
 CHECK (signer_party <> 'employer_representative' OR authority_declared)
);
CREATE INDEX IF NOT EXISTS cos_signatures_contract_idx ON enrolment."Contract_signatures"(contract_id, issue_id);

CREATE TABLE IF NOT EXISTS enrolment."Contract_onboarding_requirements" (
 learner_id bigint PRIMARY KEY REFERENCES enrolment."Created_users"(id) ON DELETE RESTRICT,
 required boolean NOT NULL, policy_version text NOT NULL, effective_at timestamptz NOT NULL,
 reason text NOT NULL, decided_by_account_id bigint REFERENCES login."Login_accounts"(id) ON DELETE RESTRICT,
 decided_at timestamptz NOT NULL DEFAULT now(),
 satisfied_by_scope_id uuid REFERENCES enrolment."Contract_scopes"(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS enrolment."Contract_events" (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 contract_id uuid NOT NULL REFERENCES enrolment."Contract_of_services"(id) ON DELETE RESTRICT,
 scope_id uuid REFERENCES enrolment."Contract_scopes"(id) ON DELETE RESTRICT,
 event_type text NOT NULL,
 actor_account_id bigint REFERENCES login."Login_accounts"(id) ON DELETE RESTRICT,
 actor_email text, details jsonb NOT NULL DEFAULT '{}'::jsonb,
 occurred_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS cos_events_contract_idx ON enrolment."Contract_events"(contract_id, occurred_at, id);

-- Learner-specific assessment access exceptions are an independent, immutable
-- event history. They never change the contract's completion state.
CREATE TABLE IF NOT EXISTS enrolment."Contract_assessment_access_overrides" (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 learner_id bigint NOT NULL REFERENCES enrolment."Created_users"(id) ON DELETE RESTRICT,
 revision integer NOT NULL CHECK (revision > 0),
 previous_state boolean NOT NULL, new_state boolean NOT NULL,
 reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 1 AND 1000),
 actor_account_id bigint NOT NULL REFERENCES login."Login_accounts"(id) ON DELETE RESTRICT,
 actor_email text NOT NULL, occurred_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (learner_id, revision), CHECK (previous_state <> new_state)
);
CREATE INDEX IF NOT EXISTS cos_assessment_override_latest_idx
 ON enrolment."Contract_assessment_access_overrides"(learner_id, revision DESC);

-- Signed evidence and audit events are insert-only. A revised contract gets a
-- new issue/header rather than rewriting an older signature or event.
CREATE OR REPLACE FUNCTION enrolment.contract_reject_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 RAISE EXCEPTION 'Contract evidence is immutable';
END $$;
DROP TRIGGER IF EXISTS cos_signatures_immutable ON enrolment."Contract_signatures";
CREATE TRIGGER cos_signatures_immutable BEFORE UPDATE OR DELETE ON enrolment."Contract_signatures"
 FOR EACH ROW EXECUTE FUNCTION enrolment.contract_reject_mutation();
DROP TRIGGER IF EXISTS cos_events_immutable ON enrolment."Contract_events";
CREATE TRIGGER cos_events_immutable BEFORE UPDATE OR DELETE ON enrolment."Contract_events"
 FOR EACH ROW EXECUTE FUNCTION enrolment.contract_reject_mutation();
DROP TRIGGER IF EXISTS cos_assessment_override_immutable ON enrolment."Contract_assessment_access_overrides";
CREATE TRIGGER cos_assessment_override_immutable
 BEFORE UPDATE OR DELETE ON enrolment."Contract_assessment_access_overrides"
 FOR EACH ROW EXECUTE FUNCTION enrolment.contract_reject_mutation();

CREATE OR REPLACE FUNCTION enrolment.contract_freeze_issued_answers() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF OLD.current_issue_id IS NOT NULL AND
    (NEW.draft_answers IS DISTINCT FROM OLD.draft_answers OR NEW.draft_source IS DISTINCT FROM OLD.draft_source
     OR NEW.provider_signature_required IS DISTINCT FROM OLD.provider_signature_required
     OR NEW.template_version_id IS DISTINCT FROM OLD.template_version_id
     OR NEW.current_issue_id IS DISTINCT FROM OLD.current_issue_id) THEN
   RAISE EXCEPTION 'Issued contract content is immutable';
 END IF;
 RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS cos_issued_answers_immutable ON enrolment."Contract_of_services";
CREATE TRIGGER cos_issued_answers_immutable BEFORE UPDATE ON enrolment."Contract_of_services"
 FOR EACH ROW EXECUTE FUNCTION enrolment.contract_freeze_issued_answers();

-- Externally signed PDFs are separate archival evidence. Their approval does
-- not satisfy the system signing or Initial Assessment prerequisite.
CREATE TABLE IF NOT EXISTS enrolment."Contract_external_documents" (
 id uuid PRIMARY KEY,
 learner_id bigint NOT NULL REFERENCES enrolment."Created_users"(id) ON DELETE RESTRICT,
 filename text NOT NULL,
 content bytea NOT NULL,
 size_bytes integer NOT NULL CHECK (size_bytes BETWEEN 1 AND 26214400),
 sha256 char(64) NOT NULL,
 uploaded_by_account_id bigint NOT NULL REFERENCES login."Login_accounts"(id) ON DELETE RESTRICT,
 uploaded_by_email text NOT NULL,
 uploaded_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS cos_external_documents_learner_idx
 ON enrolment."Contract_external_documents"(learner_id, uploaded_at DESC);
CREATE TABLE IF NOT EXISTS enrolment."Contract_external_document_events" (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 document_id uuid NOT NULL REFERENCES enrolment."Contract_external_documents"(id) ON DELETE RESTRICT,
 action text NOT NULL CHECK (action IN ('reviewed', 'approved', 'rejected')),
 reason text NOT NULL DEFAULT '',
 actor_account_id bigint NOT NULL REFERENCES login."Login_accounts"(id) ON DELETE RESTRICT,
 actor_email text NOT NULL,
 occurred_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS cos_external_document_events_idx
 ON enrolment."Contract_external_document_events"(document_id, occurred_at, id);
CREATE UNIQUE INDEX IF NOT EXISTS cos_external_document_final_decision_idx
 ON enrolment."Contract_external_document_events"(document_id)
 WHERE action IN ('approved', 'rejected');
DROP TRIGGER IF EXISTS cos_external_documents_immutable ON enrolment."Contract_external_documents";
CREATE TRIGGER cos_external_documents_immutable BEFORE UPDATE OR DELETE
 ON enrolment."Contract_external_documents" FOR EACH ROW
 EXECUTE FUNCTION enrolment.contract_reject_mutation();
DROP TRIGGER IF EXISTS cos_external_document_events_immutable ON enrolment."Contract_external_document_events";
CREATE TRIGGER cos_external_document_events_immutable BEFORE UPDATE OR DELETE
 ON enrolment."Contract_external_document_events" FOR EACH ROW
 EXECUTE FUNCTION enrolment.contract_reject_mutation();
