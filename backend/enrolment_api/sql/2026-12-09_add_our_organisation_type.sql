BEGIN;

ALTER TABLE enrolment."Organisations"
  DROP CONSTRAINT IF EXISTS organisation_type_valid;

ALTER TABLE enrolment."Organisations"
  ADD CONSTRAINT organisation_type_valid
  CHECK ("Type" IN ('Employer', 'Training Provider', 'Our Organisation'));

COMMIT;
