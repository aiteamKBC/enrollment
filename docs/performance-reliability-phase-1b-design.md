# Phase 1B designs for review

Date: 2026-12-04. Branch: `performance-reliability`.
Status: **design only; F03/F05 implementation is not authorized yet**.
The PostgreSQL sandbox is verified for the Phase 1A document tests. This does not
verify the allocation, full wizard projection, or plan approval schemas/workflows.

## F03 — Answer revisions and autosave consistency

### Evidence and invariants

`backend/enrolment_api/extended_ilr.py` serializes draft writes using a learner
row lock, but accepts the caller's previously captured draft without an expected
answer revision. Its unsigned-draft path replaces `wizard_draft`; obtaining a lock
does not make the submitted snapshot current. `layoutVersion`/`layoutToken`
validate the question layout, not the answers. `WizardContext.tsx` queues saves
within one mounted wizard; another tab or staff member has an independent queue.

Preserve the signed ILR snapshot, historical read-only rules, server-owned PLR
keys, ULN compare-and-update, per-record PLR edits, catalogue tokens, module
proposal ownership, submission validation, and existing per-step projections.
Never silently merge signatures, declarations, programme selections, or official
plan changes. Assessment/configuration/layout revisions remain separate concepts.

### Proposed persistence and API contract

1. Add an `Answers_revision bigint NOT NULL DEFAULT 0` to the canonical
   `Extended_ILR` row using a reviewed unmanaged-schema command. No request-time
   DDL. Inventory duplicate/historical learner-kind rows before backfill; do not
   merge or re-key them automatically. Preserve the existing unique identity.
2. Return `meta.answersRevision` as a decimal string from both the ILR and
   bootstrap endpoints. A missing draft has revision `"0"`. Do not use timestamps
   or floating-point JavaScript counters as a concurrency token.
3. Every protected write supplies `expectedAnswersRevision` plus a client-generated
   `mutationId`. After authentication/ownership checks, lock the existing learner
   anchor and draft on **one explicitly selected alias**, compare the revision,
   and reject mismatches before any projection, signature, status or audit write.
   The parent learner lock serializes initial draft creation as well.
4. On success, validate and persist draft, answers, projections, signature state,
   lifecycle changes and revision increment in the same transaction. All helpers
   must accept/use that alias; default-routed reads inside an `enrolment` atomic
   block are not assumed protected. Check finalisation and catalogue constraints
   again after acquiring locks. Return the committed revision and response.
5. A mismatch returns HTTP 409 with a stable `answers_revision_conflict` code,
   current revision and authorized snapshot (or a reload URL). Never return another
   learner's data through a conflict response. A 409 changes no rows.
6. Store bounded mutation receipts in PostgreSQL, keyed by learner identity,
   authenticated actor and mutation ID, with a digest of the operation. An exact
   retry acknowledges the original result without replaying effects; reusing an
   ID with different content is a conflict. Bind receipts to authorization on
   every read. If newer writes exist, return the original accepted revision plus
   `reloadRequired`, not an old snapshot labelled current. Define a retention
   window before implementation; expiry must cause a revision check, not a replay.
   This addresses a timeout after commit without adding a queue or service.

### Frontend save state machine

- Keep the last acknowledged snapshot/revision, current edits and sent snapshot
  separately. At dispatch, attach the latest acknowledged revision; do not freeze
  it when enqueueing a future save. Retain one in-flight write per learner/tab.
- Coalesce only ordinary unsent draft edits for the same learner/layout. Do not
  coalesce finalisation, submission, signatures, ULN or per-record PLR operations.
  Existing module endpoint revision handling stays independent.
- A successful response advances the acknowledged revision only for its own
  mutation. Edits made during the request remain dirty. Use the F02 account and
  resource generation checks before accepting or priming the response.
- On 409, stop dispatching queued snapshots. Keep the unsaved edits in memory and
  show a conflict/reload choice. Compare base, local and server values. A proposed
  automatic merge is allowed only for disjoint, ordinary fields and must be
  resubmitted with the **new** revision. Overlapping fields and protected sections
  require explicit review. No recursive blind retries and no silent last-write-wins.
- On timeout, the outcome is unknown: retry the same mutation ID or reload its
  receipt. Cancelling a browser request does not cancel a committed server write.
  Do not report success merely because a request was queued.
- Warn on navigation while unsaved/conflicted work exists, not just an unfiled
  signature. Do not introduce persistent local storage of learner PII as a shortcut.

### Compatibility and rollout gates

First deploy additive schema and read metadata without changing legacy writes.
Then release the client token support and identify every writer (staff/learner
wizard, imports, projections, finalisation, scripts). Enforce tokens only after
those writers are covered and older tabs receive an explicit refresh response.
This transitional stage is **not** claimed to prevent lost updates while unversioned
writers remain. Do not silently accept missing tokens in the final enforcement mode.

Coordinate lock acquisition with F05 if an ILR submission enters allocation or
approval; a nested service must not acquire a lower-ranked lock while retaining
an outer learner lock. Split preflight from the common outer transaction where
necessary. This is a review dependency, not permission to refactor now.

### Required PostgreSQL and UI tests

Two independent connections submit revision N: exactly one commits N+1; the other
gets 409 without partial projections. Cover concurrent initial creation, staff vs
learner, two tabs, finalise vs autosave, submit vs save, ULN/PLR operations, signed
and ambiguous historical records, duplicate mutation IDs, timeout-after-commit,
connection failure before commit, and a projection failure rolling back revision
and data. Assert database state, receipts and side effects, not just HTTP status.

UI tests must cover typing during a save, queue coalescing boundaries, conflicts,
account switch, navigation, reordered responses and loss/recovery of connectivity.
Measure query counts, payload, p50/p95, lock wait and conflict rate before/after at
1/2/10 concurrent editors. No correctness claim based on SQLite locks.

## F05 — Lock order, allocation, withdrawal and plan approval

### Observed paths

| Path | Current ordering / concern |
| --- | --- |
| `allocation_service.submit_onboarding` / `manual_change` | Assessment → learner → allocation, then shared placement state |
| `allocation_service.withdraw` → `release` | Learner → allocation/profiles → read/write Assessment review; inverse order and an unlocked JSON read |
| `approved_plan.apply` | Assessment → learner → profiles → allocation → programme → pools/groups/deliveries; caller may already hold a report lock |
| `approved_plan.reconcile_finalised_plan` | Assessment → learner → profiles → report → nested application |
| Schema routing | Allocation/approval explicitly use `default`; enrolment models normally route to `enrolment`. Same server/DSN does not make two connections one transaction. |

These are candidate cycles, not a reproduced allocation deadlock. Full mixed-workflow
PostgreSQL testing remains necessary. Do not remove locks merely to suppress waits.

### Proposed transaction and ordering contract

1. Build a lock ledger for **all callers**, including report finalisation,
   programme assignment, catalogue publication/synchronisation, manual moves,
   reconciliation, release and onboarding finish. Record implicit UPDATE locks,
   signal writes and nested helper transactions, not just `select_for_update()`.
2. Use non-locking preflight reads to discover the complete identity set and
   versions. Choose the authoritative database alias explicitly at the outer
   service boundary; pass it through every query, write, audit and callback.
   Validate the required tables exist on that alias. If operational state really
   spans databases, fail closed and present a separate consistency design; do not
   pretend nested `atomic(default)`/`atomic(enrolment)` provides atomicity.
3. Candidate total order, to validate against that ledger before approval:
   **catalogue programmes → allocation pools → catalogue groups → deliveries →
   learner anchors → assessments → reports → learner profiles → allocation rows →
   reservations/plan children**. Within each rank sort by stable primary key.
   Transfers lock old and new programme/pool/group identities together in that order.
   Catalogue-only writers must use the same prefix. This favours simplicity and
   correctness; programme-level contention must be measured before narrowing locks.
4. Under the ordered locks, re-read and verify the preflight identities/versions.
   If a newly discovered identity would require an earlier-ranked lock, roll back
   and return a retryable conflict, or restart the entire bounded operation after
   fresh discovery. Never acquire it out of order or widen locks indefinitely.
   Gather all matching profile identities (including unlinked email/UUID matches)
   before locking profiles, then lock them in one ordered pass.
5. The existing learner anchor protects missing assessment/allocation creation;
   a programme/cohort parent protects missing pool creation. Unique constraints
   are the final duplicate guard. An absent row is not locked by `SELECT FOR UPDATE`.
   Do not introduce advisory locks unless the verified row-anchor design requires it.
6. Nested helpers accept already locked state plus `using`, assert the transaction
   context, and avoid reacquiring a differently ordered graph. Refresh Assessment
   review JSON under lock before modifying approval/release markers. Do not save a
   stale whole JSON object after waiting for another transaction.
7. Capacity checks and reservation writes share the same locked pool/group state.
   Withdrawal updates source status, allocation, profiles, reservations and approval
   markers atomically. Plan approval must recheck withdrawal, protected/manual
   plans, catalogue digest and capacity after locks, preserving existing refusal
   and historical workflows. No automatic application of historical reports.
8. Generate AI/PDF/email outputs outside these locks; where external work is
   required, persist intent and verify revision/digest on completion. An `on_commit`
   callback runs after commit but is not a durable delivery queue. Reuse existing
   outbox facilities only after verifying their alias and idempotency semantics.
9. Initially return bounded lock-conflict errors. If justified, retry only complete,
   idempotent database-only transactions for recognized deadlock/serialization
   failures, with a small attempt budget and jitter. Never retry an external send or
   partly completed multi-database workflow as if it were a safe SQL transaction.

PostgreSQL recommends consistent lock order to reduce deadlocks, and locks are
held until transaction end. [PostgreSQL 18 locking documentation](https://www.postgresql.org/docs/18/explicit-locking.html).
Django's `atomic(using=...)` boundary applies to the selected connection; keep
transactions short and defer dependent actions until commit.
[Django transaction documentation](https://docs.djangoproject.com/en/5.2/topics/db/transactions/).

### Review and acceptance matrix

- Allocation vs withdrawal; approval vs withdrawal; approval vs manual transfer;
  simultaneous final seat allocation; opposite-direction transfers; catalogue
  publication vs approval; duplicate submit/release; missing pool/profile creation;
  report reconciliation vs report finalisation. Use barriers and independent
  PostgreSQL connections with bounded statement/lock timeouts.
- Assert exact capacity totals, a single managed allocation, no reservation for a
  withdrawn learner, no lost review markers, no protected-plan replacement,
  consistent plan mirrors and no duplicate events. Force a mid-operation failure
  and verify rollback on every affected table.
- Exercise genuinely distinct aliases/connections and assert that every critical
  statement uses the intended alias/transaction. Never infer correctness from the
  fact both test aliases happen to address one database.
- Capture lock graphs, query counts, transaction duration, lock wait, deadlocks and
  p95 throughput at mixed staff/learner load. Define production targets only after
  deployment topology and expected peak load are supplied/verified.

## Review decisions still required

Approve the F03 conflict UX and mutation-receipt retention; resolve historical
draft identities and the old-client enforcement window; validate the complete F05
lock ledger and authoritative alias; approve the full synthetic fixtures and
acceptance scenarios before changing either workflow. No F03/F05 code, schema,
permissions, allocation rules or UI has been changed in this phase.
