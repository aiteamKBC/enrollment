-- Apply only after verifying the intended isolated local PostgreSQL target.
-- This table is independent of contract documents, signatures and master data.
CREATE TABLE IF NOT EXISTS enrolment."Contract_assessment_access_overrides" (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 learner_id bigint NOT NULL REFERENCES enrolment."Created_users"(id) ON DELETE RESTRICT,
 revision integer NOT NULL CHECK (revision > 0),
 previous_state boolean NOT NULL,
 new_state boolean NOT NULL,
 reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 1 AND 1000),
 actor_account_id bigint NOT NULL REFERENCES login."Login_accounts"(id) ON DELETE RESTRICT,
 actor_email text NOT NULL,
 occurred_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (learner_id, revision),
 CHECK (previous_state <> new_state)
);
CREATE INDEX IF NOT EXISTS cos_assessment_override_latest_idx
 ON enrolment."Contract_assessment_access_overrides"(learner_id, revision DESC);
DROP TRIGGER IF EXISTS cos_assessment_override_immutable ON enrolment."Contract_assessment_access_overrides";
CREATE TRIGGER cos_assessment_override_immutable
 BEFORE UPDATE OR DELETE ON enrolment."Contract_assessment_access_overrides"
 FOR EACH ROW EXECUTE FUNCTION enrolment.contract_reject_mutation();
