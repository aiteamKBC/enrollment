BEGIN;
SET LOCAL lock_timeout = '5s';

ALTER TABLE enrolment."Organisations"
  ADD COLUMN IF NOT EXISTS "Is_default" boolean NOT NULL DEFAULT false;

ALTER TABLE enrolment."Created_users"
  ADD COLUMN IF NOT EXISTS "Learning_provider_id" integer
    REFERENCES enrolment."Organisations" (id) ON DELETE RESTRICT;

CREATE UNIQUE INDEX IF NOT EXISTS organisations_one_learning_provider_default
  ON enrolment."Organisations" ("Is_default") WHERE "Is_default";

CREATE INDEX IF NOT EXISTS created_users_learning_provider_idx
  ON enrolment."Created_users" ("Learning_provider_id");

DO $$
DECLARE
  initial_provider integer;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM enrolment."Organisations" WHERE "Is_default") THEN
    SELECT id INTO STRICT initial_provider
    FROM enrolment."Organisations"
    WHERE lower(btrim("Name")) = 'kent business college'
      AND "Type" = 'Our Organisation'
      AND "Status" = 'Confirmed'
      AND "Merged_into_organisation_id" IS NULL;

    UPDATE enrolment."Organisations" SET "Is_default" = true WHERE id = initial_provider;
  END IF;
END;
$$;

ALTER TABLE enrolment."Organisations"
  DROP CONSTRAINT IF EXISTS organisations_valid_learning_provider_default;

ALTER TABLE enrolment."Organisations"
  ADD CONSTRAINT organisations_valid_learning_provider_default CHECK (
    NOT "Is_default" OR (
      "Type" IN ('Our Organisation', 'Training Provider')
      AND "Status" IS NOT DISTINCT FROM 'Confirmed'
      AND "Merged_into_organisation_id" IS NULL
    )
  );

UPDATE enrolment."Created_users" AS learner
SET "Learning_provider_id" = provider.id
FROM enrolment."Organisations" AS provider
WHERE learner."Learning_provider_id" IS NULL AND provider."Is_default";

-- This covers wizard handoffs, imports and other inserts outside the staff UI.
CREATE OR REPLACE FUNCTION enrolment.assign_default_learning_provider()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW."Learning_provider_id" IS NULL THEN
    SELECT id INTO STRICT NEW."Learning_provider_id"
    FROM enrolment."Organisations" WHERE "Is_default";
  END IF;
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS assign_default_learning_provider ON enrolment."Created_users";
CREATE TRIGGER assign_default_learning_provider
  BEFORE INSERT ON enrolment."Created_users"
  FOR EACH ROW EXECUTE FUNCTION enrolment.assign_default_learning_provider();

ALTER TABLE enrolment."Created_users"
  ALTER COLUMN "Learning_provider_id" SET NOT NULL;

COMMIT;
