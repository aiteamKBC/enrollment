-- Additive Contract Builder history. Apply only to a separately approved target.
-- Existing published versions, issued documents and draft content are untouched.
CREATE TABLE IF NOT EXISTS enrolment."Document_Template_Draft_Revisions" (
 id uuid PRIMARY KEY,
 template_id varchar(120) NOT NULL,
 document_key varchar(64) NOT NULL,
 draft_series_id uuid NOT NULL,
 revision integer NOT NULL CHECK (revision > 0),
 parent_id uuid REFERENCES enrolment."Document_Template_Draft_Revisions"(id) ON DELETE RESTRICT,
 restored_from_id uuid REFERENCES enrolment."Document_Template_Draft_Revisions"(id) ON DELETE RESTRICT,
 base_version varchar(100) NOT NULL,
 copied_from_version_id uuid REFERENCES enrolment."Document_Template_Versions"(id) ON DELETE RESTRICT,
 content jsonb NOT NULL,
 content_hash varchar(64) NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
 created_at timestamptz NOT NULL DEFAULT now(),
 created_by text NOT NULL,
 action varchar(16) NOT NULL CHECK (action IN ('baseline','fork','save','restore')),
 UNIQUE (draft_series_id, revision),
 CHECK ((revision = 1 AND parent_id IS NULL) OR (revision > 1 AND parent_id IS NOT NULL)),
 CHECK (action <> 'baseline' OR revision = 1)
);

ALTER TABLE enrolment."Document_Template_Drafts"
 ADD COLUMN IF NOT EXISTS head_revision_id uuid
 REFERENCES enrolment."Document_Template_Draft_Revisions"(id) ON DELETE RESTRICT;
ALTER TABLE enrolment."Document_Template_Versions"
 ADD COLUMN IF NOT EXISTS source_draft_snapshot_id uuid
 REFERENCES enrolment."Document_Template_Draft_Revisions"(id) ON DELETE RESTRICT;
CREATE INDEX IF NOT EXISTS document_template_draft_revision_history
 ON enrolment."Document_Template_Draft_Revisions"(template_id, draft_series_id, revision DESC);
CREATE INDEX IF NOT EXISTS document_template_draft_revision_recent
 ON enrolment."Document_Template_Draft_Revisions"(template_id, created_at DESC, revision DESC);
CREATE INDEX IF NOT EXISTS document_template_published_source_draft
 ON enrolment."Document_Template_Versions"(source_draft_snapshot_id)
 WHERE source_draft_snapshot_id IS NOT NULL;

CREATE OR REPLACE FUNCTION enrolment.contract_draft_revision_insert_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE parent_row enrolment."Document_Template_Draft_Revisions"%ROWTYPE;
BEGIN
 IF NEW.template_id <> 'contract-of-services' OR NEW.document_key <> 'contract-of-services' THEN
  RAISE EXCEPTION 'Contract draft history has an invalid template identity';
 END IF;
 IF NEW.parent_id IS NOT NULL THEN
  SELECT * INTO parent_row FROM enrolment."Document_Template_Draft_Revisions" WHERE id = NEW.parent_id;
  IF NOT FOUND OR parent_row.template_id <> NEW.template_id
     OR parent_row.draft_series_id <> NEW.draft_series_id
     OR parent_row.revision + 1 <> NEW.revision
     OR parent_row.base_version <> NEW.base_version THEN
   RAISE EXCEPTION 'Contract draft history has an invalid parent';
  END IF;
 END IF;
 IF NEW.action = 'restore' AND NEW.restored_from_id IS NULL THEN
  RAISE EXCEPTION 'A restored contract revision needs its source snapshot';
 END IF;
 IF NEW.action <> 'restore' AND NEW.restored_from_id IS NOT NULL THEN
  RAISE EXCEPTION 'Only a restore can reference a restored source';
 END IF;
 IF NEW.restored_from_id IS NOT NULL AND NOT EXISTS (
  SELECT 1 FROM enrolment."Document_Template_Draft_Revisions" source
  WHERE source.id = NEW.restored_from_id AND source.template_id = NEW.template_id
 ) THEN
  RAISE EXCEPTION 'Restored source belongs to another template';
 END IF;
 IF NEW.copied_from_version_id IS NOT NULL AND NOT EXISTS (
  SELECT 1 FROM enrolment."Document_Template_Versions" source
  WHERE source.id = NEW.copied_from_version_id AND source.template_id = NEW.template_id
 ) THEN
  RAISE EXCEPTION 'Copied source belongs to another template';
 END IF;
 IF NEW.copied_from_version_id IS NOT NULL
    AND (NEW.action <> 'fork' OR NEW.revision <> 1) THEN
  RAISE EXCEPTION 'Only a new draft cycle can copy a published version';
 END IF;
 RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS contract_draft_revision_insert_guard ON enrolment."Document_Template_Draft_Revisions";
CREATE TRIGGER contract_draft_revision_insert_guard BEFORE INSERT
 ON enrolment."Document_Template_Draft_Revisions" FOR EACH ROW
 EXECUTE FUNCTION enrolment.contract_draft_revision_insert_guard();

CREATE OR REPLACE FUNCTION enrolment.contract_draft_revision_immutable()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 RAISE EXCEPTION 'Contract draft history is immutable';
END;
$$;
DROP TRIGGER IF EXISTS contract_draft_revision_immutable ON enrolment."Document_Template_Draft_Revisions";
CREATE TRIGGER contract_draft_revision_immutable BEFORE UPDATE OR DELETE
 ON enrolment."Document_Template_Draft_Revisions" FOR EACH ROW
 EXECUTE FUNCTION enrolment.contract_draft_revision_immutable();

CREATE OR REPLACE FUNCTION enrolment.contract_active_draft_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE snapshot enrolment."Document_Template_Draft_Revisions"%ROWTYPE;
BEGIN
 IF TG_OP = 'DELETE' THEN
  IF OLD.template_id = 'contract-of-services' AND NOT EXISTS (
   SELECT 1 FROM enrolment."Document_Template_Versions" version
   WHERE version.template_id = OLD.template_id
     AND version.source_draft_snapshot_id = OLD.head_revision_id
  ) THEN
   RAISE EXCEPTION 'Contract draft can only be removed after linked publication';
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
DROP TRIGGER IF EXISTS contract_active_draft_guard ON enrolment."Document_Template_Drafts";
CREATE TRIGGER contract_active_draft_guard BEFORE INSERT OR UPDATE OR DELETE
 ON enrolment."Document_Template_Drafts" FOR EACH ROW
 EXECUTE FUNCTION enrolment.contract_active_draft_guard();

CREATE OR REPLACE FUNCTION enrolment.contract_published_source_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.template_id = 'contract-of-services' AND
    (NEW.source_draft_snapshot_id IS NULL OR NOT EXISTS (
     SELECT 1 FROM enrolment."Document_Template_Draft_Revisions" source
     WHERE source.id = NEW.source_draft_snapshot_id
       AND source.template_id = NEW.template_id
   ) OR NOT EXISTS (
     SELECT 1 FROM enrolment."Document_Template_Drafts" draft
     WHERE draft.template_id = NEW.template_id
       AND draft.head_revision_id = NEW.source_draft_snapshot_id
    )) THEN
  RAISE EXCEPTION 'Published contract must reference the active draft snapshot';
 END IF;
 RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS contract_published_source_guard ON enrolment."Document_Template_Versions";
CREATE TRIGGER contract_published_source_guard BEFORE INSERT
 ON enrolment."Document_Template_Versions" FOR EACH ROW
 EXECUTE FUNCTION enrolment.contract_published_source_guard();
