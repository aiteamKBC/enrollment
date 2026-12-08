-- Apply only after the contact migration and the manager, learner and contract
-- checks pass on this database. Restrict prevents dropping unknown consumers.
BEGIN;

DO $retire$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_constraint WHERE conrelid = 'login."Login_accounts"'::regclass
                 AND conname = 'login_accounts_manager_contact_fk')
     OR NOT EXISTS (SELECT FROM pg_constraint WHERE conrelid = 'enrolment."Created_users"'::regclass
                    AND conname = 'learner_line_manager_contact_fk') THEN
    RAISE EXCEPTION 'Install and verify the contact assignment migration first.';
  END IF;
END $retire$;

-- Keep old numeric IDs on signature/verification evidence for audit history.
ALTER TABLE enrolment."Contract_signatures"
  DROP CONSTRAINT IF EXISTS "Contract_signatures_employer_id_fkey";
ALTER TABLE enrolment."Employer_organisation_memberships"
  DROP CONSTRAINT IF EXISTS "Employer_organisation_memberships_employer_id_fkey";

ALTER TABLE enrolment."Created_users" DROP COLUMN IF EXISTS "Employer_id" RESTRICT;
DROP TABLE IF EXISTS enrolment."Employers" RESTRICT;

COMMIT;
