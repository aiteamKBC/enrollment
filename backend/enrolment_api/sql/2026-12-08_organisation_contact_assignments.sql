-- Run in one transaction while application writers are stopped. The Employers
-- table and old learner IDs provide the backfill and are retired separately.
BEGIN;

ALTER TABLE enrolment.organisation_contacts
  ADD COLUMN IF NOT EXISTS legacy_employer_id integer,
  ADD COLUMN IF NOT EXISTS gender text,
  ADD COLUMN IF NOT EXISTS signature text NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS signature_name text NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS signature_date timestamptz;

ALTER TABLE enrolment.organisation_contacts
  DROP CONSTRAINT IF EXISTS organisation_contacts_contact_type_check,
  DROP CONSTRAINT IF EXISTS organisation_contacts_primary_type_check,
  ADD CONSTRAINT organisation_contacts_contact_type_check
    CHECK (contact_type IN ('EMPLOYER_REPRESENTATIVE', 'LINE_MANAGER', 'BOTH')),
  ADD CONSTRAINT organisation_contacts_primary_type_check
    CHECK (NOT is_primary OR (organisation_id IS NOT NULL AND contact_type IN ('EMPLOYER_REPRESENTATIVE', 'BOTH')));

CREATE UNIQUE INDEX IF NOT EXISTS organisation_contacts_legacy_employer_key
  ON enrolment.organisation_contacts (legacy_employer_id);
CREATE UNIQUE INDEX IF NOT EXISTS organisation_contacts_org_email_key
  ON enrolment.organisation_contacts (organisation_id, lower(btrim(contact_email)))
  WHERE organisation_id IS NOT NULL AND nullif(btrim(contact_email), '') IS NOT NULL;

ALTER TABLE enrolment."Created_users"
  ADD COLUMN IF NOT EXISTS "Representative_contact_id" bigint,
  ADD COLUMN IF NOT EXISTS "Line_manager_contact_id" bigint;

DO $migration$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_constraint
             WHERE conrelid = 'login."Login_accounts"'::regclass
               AND conname = 'login_accounts_manager_contact_fk') THEN
    RETURN;
  END IF;

  CREATE TEMP TABLE legacy_manager_org ON COMMIT DROP AS
    SELECT e.id,
           ARRAY(SELECT DISTINCT id FROM (
                 SELECT u."Organisation_id"::integer AS id
                   FROM enrolment."Created_users" u
                  WHERE u."Employer_id" = e.id AND u."Organisation_id" IS NOT NULL
                 UNION
                 SELECT o.id
                   FROM jsonb_array_elements_text(e."Employer_group_ids") item
                   JOIN enrolment."Organisations" o ON o.id::text = item
                 UNION
                 SELECT m.organisation_id
                   FROM enrolment."Employer_organisation_memberships" m
                  WHERE m.employer_id = e.id AND m.ended_at IS NULL
               ) evidence ORDER BY id) AS organisations
      FROM enrolment."Employers" e;

  IF EXISTS (SELECT FROM legacy_manager_org WHERE cardinality(organisations) > 1) THEN
    RAISE EXCEPTION 'Conflicting organisations for a legacy manager. Reconcile the source records first.';
  END IF;

  -- Preserve access for already assigned learners whose legacy manager has no
  -- organisation evidence. An explicit unverified record avoids guessing which
  -- existing company they work for.
  WITH provisional AS (
    INSERT INTO enrolment."Organisations" ("Name", "Type", "Status", "Reference_number", "Created_at", "Updated_at")
    SELECT 'Unverified organisation (legacy manager ' || id || ')', 'Employer', 'Opportunity',
           'legacy-manager:' || id, now(), now()
      FROM legacy_manager_org WHERE cardinality(organisations) = 0
    RETURNING id, "Reference_number"
  )
  UPDATE legacy_manager_org e SET organisations = ARRAY[p.id]
    FROM provisional p WHERE p."Reference_number" = 'legacy-manager:' || e.id;

  IF EXISTS (
    SELECT 1 FROM enrolment."Employers" e JOIN legacy_manager_org m ON m.id = e.id
    JOIN enrolment.organisation_contacts c
      ON c.organisation_id = m.organisations[1] AND lower(btrim(c.contact_email)) = lower(btrim(e."Email"))
    WHERE nullif(btrim(e."Email"), '') IS NOT NULL
      AND lower(regexp_replace(btrim(c.contact_name), '\s+', ' ', 'g'))
          <> lower(regexp_replace(btrim(concat_ws(' ', e."First_name", e."Surname")), '\s+', ' ', 'g'))
  ) THEN
    RAISE EXCEPTION 'A legacy manager email matches a contact with a different name. Reconcile the identities first.';
  END IF;

  UPDATE enrolment.organisation_contacts c
     SET legacy_employer_id = e.id,
         contact_type = CASE WHEN c.contact_type = 'EMPLOYER_REPRESENTATIVE' THEN 'BOTH' ELSE c.contact_type END,
         contact_phone = coalesce(nullif(c.contact_phone, ''), e."Mobile"),
         gender = coalesce(c.gender, e."Gender"),
         signature = coalesce(nullif(c.signature, ''), e."Signature", ''),
         signature_name = coalesce(nullif(c.signature_name, ''), e."Signature_name", ''),
         signature_date = coalesce(c.signature_date, e."Signature_date"),
         updated_at = now()
    FROM enrolment."Employers" e JOIN legacy_manager_org m ON m.id = e.id
   WHERE c.organisation_id = m.organisations[1] AND nullif(btrim(e."Email"), '') IS NOT NULL
     AND lower(btrim(c.contact_email)) = lower(btrim(e."Email"));

  INSERT INTO enrolment.organisation_contacts
    (organisation_id, legacy_employer_id, contact_name, contact_email, contact_phone, contact_type,
     gender, signature, signature_name, signature_date, created_at, updated_at)
  SELECT m.organisations[1], e.id, btrim(concat_ws(' ', e."First_name", e."Surname")),
         nullif(lower(btrim(e."Email")), ''), e."Mobile", 'LINE_MANAGER',
         e."Gender", coalesce(e."Signature", ''), coalesce(e."Signature_name", ''), e."Signature_date",
         coalesce(e."Created_at", now()), now()
    FROM enrolment."Employers" e JOIN legacy_manager_org m ON m.id = e.id
   WHERE NOT EXISTS (SELECT 1 FROM enrolment.organisation_contacts c WHERE c.legacy_employer_id = e.id);

  UPDATE enrolment."Created_users" u
     SET "Organisation_id" = c.organisation_id, "Line_manager_contact_id" = c.id
    FROM enrolment.organisation_contacts c
   WHERE c.legacy_employer_id = u."Employer_id" AND u."Line_manager_contact_id" IS NULL;

  IF EXISTS (SELECT 1 FROM enrolment."Created_users"
             WHERE "Employer_id" IS NOT NULL AND "Line_manager_contact_id" IS NULL)
     OR EXISTS (SELECT 1 FROM login."Login_accounts" a
                WHERE a."Subject_type" = 'employer' AND NOT EXISTS (
                  SELECT 1 FROM enrolment.organisation_contacts c WHERE c.legacy_employer_id = a."Subject_id")) THEN
    RAISE EXCEPTION 'A legacy manager relationship could not be migrated.';
  END IF;

  -- Move through disjoint temporary IDs so overlapping old and new IDs cannot
  -- trip the existing subject uniqueness index during the remap.
  UPDATE login."Login_accounts" a SET "Subject_id" = -c.id
    FROM enrolment.organisation_contacts c
   WHERE a."Subject_type" = 'employer' AND a."Subject_id" = c.legacy_employer_id;
  UPDATE login."Login_accounts" SET "Subject_id" = -"Subject_id"
   WHERE "Subject_type" = 'employer' AND "Subject_id" < 0;

  ALTER TABLE login."Login_accounts"
    ADD COLUMN "Manager_contact_id" bigint GENERATED ALWAYS AS
      (CASE WHEN "Subject_type" = 'employer' THEN "Subject_id" END) STORED,
    ADD CONSTRAINT login_accounts_manager_contact_fk
      FOREIGN KEY ("Manager_contact_id") REFERENCES enrolment.organisation_contacts (id);

  ALTER TABLE enrolment."Employer_organisation_memberships"
    ADD COLUMN contact_id bigint REFERENCES enrolment.organisation_contacts (id);
  UPDATE enrolment."Employer_organisation_memberships" m SET contact_id = c.id
    FROM enrolment.organisation_contacts c WHERE m.employer_id = c.legacy_employer_id;
  ALTER TABLE enrolment."Employer_organisation_memberships"
    ALTER COLUMN contact_id SET NOT NULL,
    ALTER COLUMN employer_id DROP NOT NULL;
  DROP INDEX enrolment.cos_active_membership_uniq;
  CREATE UNIQUE INDEX cos_active_membership_uniq ON enrolment."Employer_organisation_memberships"
    (contact_id, organisation_id) WHERE ended_at IS NULL;

  ALTER TABLE enrolment."Contract_signatures"
    ADD COLUMN contact_id bigint REFERENCES enrolment.organisation_contacts (id);
  ALTER TABLE enrolment."Contract_signatures" DISABLE TRIGGER cos_signatures_immutable;
  UPDATE enrolment."Contract_signatures" s SET contact_id = c.id
    FROM enrolment.organisation_contacts c WHERE s.employer_id = c.legacy_employer_id;
  ALTER TABLE enrolment."Contract_signatures" ENABLE TRIGGER cos_signatures_immutable;

  ALTER TABLE enrolment.organisation_contacts
    ADD CONSTRAINT organisation_contacts_org_and_id_key UNIQUE (organisation_id, id),
    -- Two historical application contacts may remain unclassified. New writes
    -- must have an organisation, including any later correction of those rows.
    ADD CONSTRAINT organisation_contacts_org_required CHECK (organisation_id IS NOT NULL) NOT VALID;

  ALTER TABLE enrolment."Created_users"
    ADD CONSTRAINT learner_contacts_require_org CHECK ("Organisation_id" IS NOT NULL
      OR ("Representative_contact_id" IS NULL AND "Line_manager_contact_id" IS NULL)),
    ADD CONSTRAINT learner_representative_contact_fk FOREIGN KEY ("Organisation_id", "Representative_contact_id")
      REFERENCES enrolment.organisation_contacts (organisation_id, id) DEFERRABLE INITIALLY DEFERRED,
    ADD CONSTRAINT learner_line_manager_contact_fk FOREIGN KEY ("Organisation_id", "Line_manager_contact_id")
      REFERENCES enrolment.organisation_contacts (organisation_id, id) DEFERRABLE INITIALLY DEFERRED;
END $migration$;

CREATE INDEX IF NOT EXISTS learner_line_manager_contact_idx ON enrolment."Created_users" ("Line_manager_contact_id")
  WHERE "Line_manager_contact_id" IS NOT NULL;
CREATE INDEX IF NOT EXISTS learner_representative_contact_idx ON enrolment."Created_users" ("Representative_contact_id")
  WHERE "Representative_contact_id" IS NOT NULL;

COMMIT;
