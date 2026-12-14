-- Reviewed unmanaged-table index for the Organisations directory.
-- Apply only after deployment review. The Phase 8 disposable branch tested the
-- identical definition at 10,000 synthetic organisations; no operational DB
-- has received this index. Run outside a transaction for CONCURRENTLY.
CREATE INDEX CONCURRENTLY IF NOT EXISTS organisation_directory_name_id_idx
  ON enrolment."Organisations" ("Name", id)
  WHERE "Merged_into_organisation_id" IS NULL;
