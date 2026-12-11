BEGIN;

ALTER TABLE enrolment."Organisations"
  ADD COLUMN IF NOT EXISTS "Our_organisation_since" timestamptz;

-- Historical designation dates were not recorded. Preserve the oldest
-- existing provider first and use the organisation ID to break ties.
UPDATE enrolment."Organisations"
SET "Our_organisation_since" = COALESCE("Created_at", TIMESTAMPTZ '1970-01-01 00:00:00+00')
WHERE "Type" = 'Our Organisation' AND "Our_organisation_since" IS NULL;

COMMIT;
