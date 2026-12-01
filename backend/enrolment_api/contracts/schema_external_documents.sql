-- Apply only after verifying the marked isolated local PostgreSQL target.
-- External uploads never replace system-issued or signed contract artifacts.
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
