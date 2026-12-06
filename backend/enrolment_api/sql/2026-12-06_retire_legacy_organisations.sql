LOCK TABLE enrolment.organisations, enrolment.applications, enrolment.organisation_contacts
  IN ACCESS EXCLUSIVE MODE;

-- The old IDs are unrelated to those in the active table. Preserve the
-- applications but clear the organisation links that cannot be carried over.
ALTER TABLE enrolment.applications
  DROP CONSTRAINT applications_organisation_id_fkey,
  ALTER COLUMN organisation_id DROP NOT NULL;

UPDATE enrolment.applications SET organisation_id = NULL WHERE organisation_id IS NOT NULL;

ALTER TABLE enrolment.applications
  ADD CONSTRAINT applications_organisation_id_fkey
    FOREIGN KEY (organisation_id) REFERENCES enrolment."Organisations"(id) ON DELETE RESTRICT;

-- Historical applications still refer to these contacts by contact ID.
ALTER TABLE enrolment.organisation_contacts
  DROP CONSTRAINT organisation_contacts_organisation_link_check,
  DROP CONSTRAINT organisation_contacts_legacy_organisation_id_fkey,
  DROP COLUMN legacy_organisation_id RESTRICT;

DROP TABLE enrolment.organisations RESTRICT;
