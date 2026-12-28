-- Apply with the contract service stopped, against the reviewed enrolment database.
-- This migration permanently removes correction requests and their workflow events.
BEGIN;

LOCK TABLE enrolment."Contract_of_services", enrolment."Contract_events" IN ACCESS EXCLUSIVE MODE;

UPDATE enrolment."Contract_of_services" c
SET status = CASE WHEN EXISTS (
      SELECT 1 FROM enrolment."Contract_scopes" s
      JOIN enrolment."Created_users" u ON u.id = s.learner_id
      WHERE s.contract_id = c.id AND s.status = 'active'
        AND u."Organisation_id" IS DISTINCT FROM c.organisation_id
    ) THEN 'cancelled' WHEN EXISTS (
      SELECT 1 FROM enrolment."Contract_invitations" i
      WHERE i.contract_id = c.id AND i.revoked_at IS NULL AND i.used_at IS NULL
        AND i.expires_at > now()
    ) THEN 'invited' ELSE 'draft' END,
    revision = c.revision + 1, updated_at = now()
WHERE c.status = 'correction_pending';

UPDATE enrolment."Contract_of_services"
SET draft_source = draft_source #- '{representative_progress,correctionDrafts}',
    revision = revision + 1, updated_at = now()
WHERE current_issue_id IS NULL AND draft_source->'representative_progress' ? 'correctionDrafts';

-- Retain the current values and their source, with no dependency on a retired request.
UPDATE enrolment."Contract_of_services" c
SET draft_source = jsonb_set(c.draft_source, '{fields}', (
      SELECT jsonb_object_agg(f.key,
        CASE WHEN f.value->>'source_entity' = 'approved_correction' THEN
          (f.value - 'correction_status' - 'original_source' - 'initial_value')
            || coalesce(f.value->'original_source', '{}'::jsonb)
        ELSE f.value - 'correction_required' END)
      FROM jsonb_each(c.draft_source->'fields') f)),
    revision = c.revision + 1, updated_at = now()
WHERE current_issue_id IS NULL AND EXISTS (
  SELECT 1 FROM jsonb_each(c.draft_source->'fields') f
  WHERE f.value->>'source_entity' = 'approved_correction' OR f.value ? 'correction_required'
);

ALTER TABLE enrolment."Contract_events" DISABLE TRIGGER cos_events_immutable;
DELETE FROM enrolment."Contract_events"
WHERE event_type IN ('correction_requested', 'correction_proposal_edited', 'correction_decided',
                     'correction_applied', 'stale_correction_closed', 'correction_revision_ready',
                     'correction_review_resumed')
   OR details ? 'correction_id';
ALTER TABLE enrolment."Contract_events" ENABLE TRIGGER cos_events_immutable;

DROP TABLE IF EXISTS enrolment."Contract_corrections";
ALTER TABLE enrolment."Contract_of_services" DROP CONSTRAINT IF EXISTS "Contract_of_services_status_check";
ALTER TABLE enrolment."Contract_of_services" ADD CONSTRAINT "Contract_of_services_status_check"
  CHECK (status IN ('draft','invited','ready_to_issue','awaiting_employer_signature',
                    'awaiting_provider_signature','completed','cancelled','superseded'));

CREATE OR REPLACE FUNCTION enrolment.contract_freeze_issued_answers() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF OLD.current_issue_id IS NOT NULL AND
    (NEW.draft_answers IS DISTINCT FROM OLD.draft_answers OR NEW.draft_source IS DISTINCT FROM OLD.draft_source
     OR NEW.provider_signature_required IS DISTINCT FROM OLD.provider_signature_required
     OR NEW.template_version_id IS DISTINCT FROM OLD.template_version_id
     OR NEW.current_issue_id IS DISTINCT FROM OLD.current_issue_id) THEN
   IF OLD.status = 'awaiting_employer_signature' AND NEW.status = 'invited'
      AND NEW.current_issue_id IS NULL
      AND NEW.template_version_id IS NOT DISTINCT FROM OLD.template_version_id
      AND NEW.provider_signature_required = OLD.provider_signature_required
      AND NOT EXISTS (SELECT 1 FROM enrolment."Contract_signatures" WHERE issue_id = OLD.current_issue_id) THEN
     RETURN NEW;
   END IF;
   RAISE EXCEPTION 'Issued contract content is immutable';
 END IF;
 RETURN NEW;
END $$;

COMMIT;
