-- Synthetic-only bootstrap for the dedicated historical 0032-0036 test DB.
-- Run only after verifying the disposable container identity and before migrate.
CREATE SCHEMA enrolment;
CREATE TABLE enrolment."Created_users" (
  id bigint PRIMARY KEY,
  uuid uuid NOT NULL UNIQUE,
  "Learner_type" text,
  "Programme" text,
  "Cohort" text,
  "Reference_number" text
);
CREATE TABLE enrolment."Written_Agreements" (
  id uuid PRIMARY KEY,
  "Learner_kind" text,
  "Learner_id" bigint,
  "Status" text,
  "Fully_signed" boolean,
  "Costs" jsonb,
  "Created_at" timestamptz,
  "Updated_at" timestamptz
);
CREATE TABLE enrolment."Training_Plan_Documents" (
  id uuid PRIMARY KEY,
  "Learner_kind" text,
  "Learner_id" bigint,
  "Status" text,
  "Fully_signed" boolean,
  "Otjh" jsonb,
  "Learning_plan" jsonb,
  "Created_at" timestamptz,
  "Updated_at" timestamptz
);

-- The current ORM walks later-phase protected relations during deletion.
-- Empty views stand in for absent 0044+ tables at this historical leaf.
CREATE VIEW public.ilr_logical_aim AS
  SELECT NULL::uuid AS id, NULL::uuid AS base_aim_id WHERE false;
CREATE VIEW public.ilr_programme_provider_assignment AS
  SELECT NULL::uuid AS programme_id, NULL::uuid AS provider_id,
         NULL::text AS reason, NULL::text AS assigned_by,
         NULL::timestamptz AS created_at WHERE false;
