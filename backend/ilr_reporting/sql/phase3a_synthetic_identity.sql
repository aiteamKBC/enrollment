-- Disposable rehearsal fixture only. Never apply to an existing database.
DO $$
BEGIN
  IF current_database() <> 'ilr_phase2b_disposable'
     OR current_user <> 'ilr_phase2b'
     OR current_setting('server_version_num')::integer / 10000 <> 18
     OR to_regclass('public.ilr_rehearsal_identity') IS NULL THEN
    RAISE EXCEPTION 'Refusing unmanaged fixture outside approved disposable PostgreSQL';
  END IF;
END $$;

CREATE SCHEMA enrolment AUTHORIZATION ilr_phase2b;
CREATE TABLE enrolment."Created_users" (
  id bigint PRIMARY KEY,
  uuid uuid NOT NULL UNIQUE,
  "Learner_type" text NOT NULL,
  "Programme" text NOT NULL,
  "Cohort" text NOT NULL
);
