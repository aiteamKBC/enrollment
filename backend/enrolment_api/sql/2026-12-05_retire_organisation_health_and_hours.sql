ALTER TABLE enrolment."Organisations"
  DROP COLUMN IF EXISTS "Health_and_safety" RESTRICT,
  DROP COLUMN IF EXISTS "Send_hours_verification_emails" RESTRICT,
  DROP COLUMN IF EXISTS "Working_hours" RESTRICT;
