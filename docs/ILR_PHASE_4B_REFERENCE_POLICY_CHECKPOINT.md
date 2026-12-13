# Phase 4B new-learner reference policy checkpoint

**Branch:** `feature/ilr-programme-aims`  
**Scope:** New learner accounts only. Existing learner references, Aptem identities, UUIDs and ULNs were not changed.

## Source of truth and creation paths

`ilr_learner_reference` is the permanent allocation ledger. The existing
`enrolment."Created_users"."Reference_number"` is its operational copy used by
current learner screens and documents. One backend allocator in
`learner_api/reference_numbers.py` creates `KBC` plus nine characters selected
with `secrets.choice` from `ABCDEFGHJKLMNPQRSTUVWXYZ23456789`. The learner row
and reservation are inserted in the **same PostgreSQL transaction**. A named
reference uniqueness violation rolls back the savepoint and draws again; other
database errors propagate. The learner UUID stays fixed across retry attempts.

`EnrolmentUser.save()` invokes this allocator for new records when
`ILR_REFERENCE_ALLOCATION_ENABLED` is enabled. This covers the three production
creation paths found in the repository: staff enrolment (including spreadsheet
import), eligible-application invitation acceptance, and adding a learner
record to an existing platform account. The existing email reservation lock
serialises staff and eligible-application creation. The existing-account path
now takes that same lock before rechecking for an enrolment row. Repeated
requests cannot intentionally allocate another reference for the same learner;
the registry also has unique generated-reservation keys for learner ID and UUID.

The ordinary staff create/edit API rejects a supplied or changed reference.
The learner form no longer offers an editable reference field. Historical
reference correction will require the separate evidenced reconciliation route.

## Migration and release boundary

`0037_ilr_reference_allocation` depends on `0036` and creates the first two of
the twelve approved Phase 4B tables. A generated reservation has nullable
provider/year because learner creation can precede provider configuration; the
first reporting profile will pin it by learner ID/UUID without updating it.
The migration adds a global unique reservation value, generated-reservation
uniqueness per learner, an append-only guard, a conditional unique index on the
existing unmanaged learner reference column, an insert-format guard, a
deferred reservation check, and a reference-update guard. It changes **no
existing reference value**. Reverse migration refuses populated reservations.

Allocation stays disabled in normal settings until the reviewed migration and
unmanaged-table preflight are approved for deployment. Enabling it requires
`default` and `enrolment` to resolve to the same PostgreSQL database; the
allocator refuses a split database. Installing `0037` and activating the
allocator must be one coordinated release, since the learner-table insert
guard then requires an allocated KBC reference for every new row.

Before that release, inspect existing references for duplicates and index-name
collisions, confirm the unmanaged learner schema and database alias identity,
and review generated `0037` SQL. No existing database is approved for this
migration. Existing Aptem-era learners will be reconciled later, preserving
their reported reference and identifiers.

## Verification performed

- Eight database-free synthetic backend tests passed: generator format and
  alphabet, retryable versus nonretryable conflicts, retry with the same UUID,
  client-assigned reference rejection, and existing mapper/reference tests.
- Django system check and migration model-state check passed; no model changes
  remain to generate for `programme_suitability`.
- Frontend TypeScript type-check and `git diff --check` passed.
- Read-only Docker access was approved. No prior ILR container or port 55550
  binding remained. A new `postgres:18` container, pinned to the previously
  rehearsed local image digest, used only `127.0.0.1:55550`, a 1 GB tmpfs,
  `purpose=ilr-phase4b-reference-disposable` and no host mounts. The test
  database was `ilr_phase2b_disposable`, owned by `ilr_phase2b`; the settings
  checked its private identity marker, database, user and PostgreSQL major
  version on every connection. The complete unmanaged learner table and all
  inserted people were synthetic.
- The actual managed migration chain ran from zero through `0037`, without
  fake history. Generated `0037` SQL and the migration's trigger SQL were
  inspected before application. Empty `0037` reversal and reapplication
  passed. Populated reversal raised the intended permanent-history refusal.
- Three actual PostgreSQL tests passed: ORM learner-plus-reservation creation,
  forced collision regeneration, permanent reference across programme/employer
  edits, rejected direct SQL reference update and reservation deletion,
  rejected unreserved insert and invalid/mismatched reservation, and a
  two-connection collision with exactly one successful reservation.
- Before cleanup, the exact container ID, purpose label, localhost binding
  and absence of host mounts were rechecked. It was stopped by exact ID and
  removed by `--rm`; port 55550 has no listener. The temporary credential,
  generated SQL and synthetic-table helper files were removed by exact path.

This checkpoint covers the **reference policy**, not the remaining Phase 4B
aggregate implementation. The other ten approved tables and their UI/API,
whole-learner correction, source reconciliation and batch-decision work remain.
