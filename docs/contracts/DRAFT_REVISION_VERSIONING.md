# Contract Builder draft revision rollout

This change preserves the existing `contract-of-services` active draft and adds
immutable snapshots. The schema was applied to the separately approved
development database; this Git commit does not apply it elsewhere.

## Files and dependencies

- `backend/enrolment_api/contracts/draft_revision_schema.sql` is additive DDL.
  It requires the four existing document-template tables from
  `backend/enrolment_api/document_templates/schema.sql`.
- Apply `backend/enrolment_api/contracts/schema_template_draft_discard.sql`
  after the revision schema and before enabling the application’s Discard draft
  action. It allows the confirmed working draft to be removed while retaining
  its immutable revisions.
- `Document_Template_Draft_Revisions` stores every saved contract draft state.
  `(draft_series_id, revision)` is unique, and database triggers reject changes
  or deletion of snapshots and reject an active draft that does not match its
  history head.
- `Document_Template_Drafts.head_revision_id` retains the existing one-active-row
  API shape. `Document_Template_Versions.source_draft_snapshot_id` links future
  publications to the exact approved snapshot. Both columns are nullable so
  existing generic templates and already published versions remain compatible.
- `CONTRACT_BUILDER_HISTORY_WRITES_ENABLED` defaults to off. Set it to `1` only
  after the schema and baseline checks pass on the approved target. Turning it
  off pauses Builder writes without disabling contract reads or signing.

## Isolated rehearsal

The repository's `test_draft_revisions` suite exercises the revision writer,
history, comparison and stale-write behavior against an isolated test database.
Before any new environment applies the SQL, rehearse its triggers, constraints,
concurrent saves and rollback against a fresh, disposable local PostgreSQL
database using synthetic data. The private development snapshots and one-off
rehearsal scripts are not part of this repository commit.

## Schema rollout in another environment

1. Stop Contract Builder writes with `CONTRACT_BUILDER_HISTORY_WRITES_ENABLED=0`.
   Keep contract reads and existing issued-document workflows available.
2. Take a verified backup or recovery point. Recheck the active row is revision
   1, base `new`, and canonical SHA-256
   `019ad97413e6982a760ed75d6b287b36d2a415398d444c1007bcb6c0ae6aa727`.
   Stop if any value differs.
3. Use an approved **direct**, non-pooled connection and apply
   `draft_revision_schema.sql` inside a transaction with a short lock timeout.
   Verify the new columns, foreign keys, unique constraint and triggers. Do not
   execute the isolated rehearsal script against Neon.
   Apply and verify this additive schema before serving the new backend code:
   the updated ORM and runtime schema gate require the history table and links.
4. On the separately approved target, run the guarded baseline command with
   `--expected-sha256 <approved hash> --apply`. It locks the draft, checks the
   content, preserves original editor and timestamp, inserts the historical
   snapshot, and links the active row in one transaction. A mismatch aborts.
5. Verify revision 1 content and hash again. Enable Builder history writes.
   A separate, explicit fork action creates revision 2; no migration
   automatically changes the active revision or legal wording.

## Recovery and rollback

Set `CONTRACT_BUILDER_HISTORY_WRITES_ENABLED=0` **before** reverting the new
writer. A rollback must leave the history table, snapshots, head links and
source links intact. Never deploy an unrestricted legacy writer against a
contract draft with history; its writes would be rejected by the database guard
and could not be audited. Use the latest verified snapshot to recover by
creating a new revision. Do not drop the history table or rewind revision
numbers. Published versions and issued documents keep their existing immutable
bindings throughout.
