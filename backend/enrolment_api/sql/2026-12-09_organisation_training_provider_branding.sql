ALTER TABLE enrolment."Organisations"
  ADD COLUMN IF NOT EXISTS "UKPRN" varchar(8) CHECK ("UKPRN" ~ '^[0-9]{1,8}$'),
  ADD COLUMN IF NOT EXISTS "Logo" bytea CHECK (octet_length("Logo") <= 2097152);
