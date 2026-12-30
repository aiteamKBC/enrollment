-- Apply after draft_revision_schema.sql in a transaction.
-- The guarded discard path removes the working row; historical snapshots stay immutable.
CREATE OR REPLACE FUNCTION enrolment.contract_active_draft_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE snapshot enrolment."Document_Template_Draft_Revisions"%ROWTYPE;
BEGIN
 IF TG_OP = 'DELETE' THEN
  IF OLD.template_id = 'contract-of-services'
     AND current_setting('enrolment.contract_draft_discard_head', true)
         IS DISTINCT FROM COALESCE(OLD.head_revision_id::text, 'legacy')
     AND NOT EXISTS (
   SELECT 1 FROM enrolment."Document_Template_Versions" version
   WHERE version.template_id = OLD.template_id
     AND version.source_draft_snapshot_id = OLD.head_revision_id
  ) THEN
   RAISE EXCEPTION 'Contract draft removal requires a confirmed discard or linked publication';
  END IF;
  RETURN OLD;
 END IF;
 IF NEW.template_id <> 'contract-of-services' THEN RETURN NEW; END IF;
 IF NEW.head_revision_id IS NULL THEN
  RAISE EXCEPTION 'Contract draft needs an immutable history head';
 END IF;
 SELECT * INTO snapshot FROM enrolment."Document_Template_Draft_Revisions"
 WHERE id = NEW.head_revision_id;
 IF NOT FOUND OR snapshot.template_id <> NEW.template_id
    OR snapshot.document_key <> NEW.document_key
    OR snapshot.revision <> NEW.revision
    OR snapshot.base_version <> NEW.base_version
    OR snapshot.content IS DISTINCT FROM NEW.content THEN
  RAISE EXCEPTION 'Contract active draft does not match its history head';
 END IF;
 IF TG_OP = 'UPDATE' AND OLD.template_id = 'contract-of-services' THEN
  IF OLD.head_revision_id IS NULL THEN
   IF NEW.head_revision_id IS NULL OR NEW.revision <> OLD.revision
      OR NEW.content IS DISTINCT FROM OLD.content THEN
    RAISE EXCEPTION 'Contract baseline must be captured without editing its content';
   END IF;
  ELSIF NEW.head_revision_id IS DISTINCT FROM OLD.head_revision_id
        AND (snapshot.parent_id IS DISTINCT FROM OLD.head_revision_id
             OR NEW.revision <> OLD.revision + 1) THEN
   RAISE EXCEPTION 'Contract draft history must advance from its current head';
  ELSIF NEW.head_revision_id = OLD.head_revision_id
        AND (NEW.revision <> OLD.revision OR NEW.content IS DISTINCT FROM OLD.content) THEN
   RAISE EXCEPTION 'Contract draft content cannot change without a new snapshot';
  END IF;
 END IF;
 RETURN NEW;
END;
$$;
