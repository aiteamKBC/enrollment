-- Preserve existing contact IDs and legacy application references.
LOCK TABLE enrolment."Organisations", enrolment.organisation_contacts IN ACCESS EXCLUSIVE MODE;

DO $$
BEGIN
  IF EXISTS (SELECT FROM information_schema.columns
             WHERE table_schema = 'enrolment' AND table_name = 'organisation_contacts'
               AND column_name = 'email') THEN
    ALTER TABLE enrolment.organisation_contacts RENAME COLUMN organisation_id TO legacy_organisation_id;
    ALTER TABLE enrolment.organisation_contacts RENAME COLUMN contact_role TO contact_type;
    ALTER TABLE enrolment.organisation_contacts RENAME COLUMN email TO contact_email;
    ALTER TABLE enrolment.organisation_contacts RENAME COLUMN phone TO contact_phone;
    ALTER TABLE enrolment.organisation_contacts RENAME CONSTRAINT organisation_contacts_organisation_id_fkey
      TO organisation_contacts_legacy_organisation_id_fkey;
    ALTER TABLE enrolment.organisation_contacts RENAME CONSTRAINT organisation_contacts_contact_role_check
      TO organisation_contacts_contact_type_check;
    ALTER TABLE enrolment.organisation_contacts
      ALTER COLUMN legacy_organisation_id DROP NOT NULL,
      ADD COLUMN organisation_id integer REFERENCES enrolment."Organisations"(id) ON DELETE RESTRICT,
      ADD COLUMN contact_role text,
      ADD COLUMN is_primary boolean NOT NULL DEFAULT false,
      ADD CONSTRAINT organisation_contacts_organisation_link_check
        CHECK ((organisation_id IS NULL) <> (legacy_organisation_id IS NULL)),
      ADD CONSTRAINT organisation_contacts_primary_type_check
        CHECK (NOT is_primary OR (organisation_id IS NOT NULL AND contact_type = 'EMPLOYER_REPRESENTATIVE'));
  END IF;
END $$;

CREATE INDEX IF NOT EXISTS organisation_contacts_active_organisation_idx
  ON enrolment.organisation_contacts (organisation_id) WHERE organisation_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS organisation_contacts_primary_organisation_idx
  ON enrolment.organisation_contacts (organisation_id) WHERE is_primary;

DO $$
BEGIN
  IF EXISTS (SELECT FROM information_schema.columns
             WHERE table_schema = 'enrolment' AND table_name = 'Organisations'
               AND column_name = 'Contact_name') THEN
    INSERT INTO enrolment.organisation_contacts
      (organisation_id, contact_name, contact_email, contact_phone, contact_role, contact_type, is_primary)
    SELECT id, coalesce("Contact_name", ''), "Contact_email", "Contact_telephone", "Contact_role",
           'EMPLOYER_REPRESENTATIVE', true
    FROM enrolment."Organisations" AS o
    WHERE coalesce(nullif(btrim("Contact_name"), ''), nullif(btrim("Contact_email"), ''),
                   nullif(btrim("Contact_telephone"), ''), nullif(btrim("Contact_role"), '')) IS NOT NULL
      AND NOT EXISTS (SELECT FROM enrolment.organisation_contacts AS c
                      WHERE c.organisation_id = o.id AND c.is_primary);

    IF EXISTS (
      SELECT o.id, coalesce(o."Contact_name", ''), o."Contact_email", o."Contact_telephone", o."Contact_role"
      FROM enrolment."Organisations" AS o
      WHERE coalesce(nullif(btrim(o."Contact_name"), ''), nullif(btrim(o."Contact_email"), ''),
                     nullif(btrim(o."Contact_telephone"), ''), nullif(btrim(o."Contact_role"), '')) IS NOT NULL
      EXCEPT
      SELECT organisation_id, contact_name, contact_email, contact_phone, contact_role
      FROM enrolment.organisation_contacts WHERE is_primary
    ) THEN
      RAISE EXCEPTION 'Organisation contact backfill does not match the source';
    END IF;

    ALTER TABLE enrolment."Organisations"
      DROP COLUMN "Contact_name" RESTRICT,
      DROP COLUMN "Contact_email" RESTRICT,
      DROP COLUMN "Contact_telephone" RESTRICT,
      DROP COLUMN "Contact_role" RESTRICT;
  END IF;
END $$;
