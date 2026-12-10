BEGIN;

SET LOCAL lock_timeout = '5s';
LOCK TABLE enrolment."Organisations" IN ACCESS EXCLUSIVE MODE;

DO $migration$
BEGIN
  IF EXISTS (
    SELECT 1 FROM pg_attribute
    WHERE attrelid = 'enrolment."Organisations"'::regclass
      AND attname = 'Logo_url'
      AND NOT attisdropped
  ) THEN
    IF EXISTS (
      SELECT 1 FROM enrolment."Organisations" WHERE NULLIF(btrim("Logo_url"), '') IS NOT NULL
    ) THEN
      RAISE EXCEPTION 'Organisations.Logo_url still contains values. Review them before dropping the column.';
    END IF;

    ALTER TABLE enrolment."Organisations" DROP COLUMN "Logo_url" RESTRICT;
  END IF;
END;
$migration$;

COMMIT;
