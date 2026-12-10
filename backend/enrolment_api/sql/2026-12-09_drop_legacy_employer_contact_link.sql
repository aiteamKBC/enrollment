BEGIN;

DROP INDEX IF EXISTS enrolment.organisation_contacts_legacy_employer_key;

ALTER TABLE enrolment.organisation_contacts
  DROP COLUMN IF EXISTS legacy_employer_id RESTRICT;

COMMIT;
