# Phase 7 batch architecture review

**Reviewed before migration:** 12 December 2026. This adds to the approved Phase 4B aggregate; it does not change its twelve tables or reference registry.

## Scope and decision

The only generatable type in this phase is `diagnostic_filtered`. It contains a deliberately selected subset of currently eligible new FM36 learners and is never described as a complete provider return. `full_provider` has an independent preview across the provider/year population, but generation remains blocked until Aptem coexistence, all funding scopes, accepted history, return obligations and rule/FIS coverage are resolved. Table filters and pagination never define full-return scope.

The current `IlrReportingRevision` remains the sole learner reporting projection. The existing `IlrBatchDecision` remains the authority for staff inclusion/exclusion intent. This phase adds three distinct immutable records:

| Record | Stored facts | Purpose |
| --- | --- | --- |
| `IlrBatch` | UUID, provider, year, R01–R14 return period, export type, request key/hash, actor, reason, timestamp, preview/scope digest | Durable export identity and idempotency. It cannot imply submission or acceptance. |
| `IlrBatchMembership` | Batch, learner profile, exact reporting revision, reference, snapshot SHA, source digest, validation event/digest, optional QA event, aim count | Exact learner revision membership. Unique batch/profile and batch/reference; no future correction can rewrite it. A revision can appear in several batches. |
| `IlrXmlArtifact` | Exactly one batch **or** one individual diagnostic audit event, exact XML bytes, SHA-256, filename, XSD and rule pins, validation summary, generation timestamp | Secure, byte-for-byte repeat download for both Phase 6 diagnostics and Phase 7 batches. The HTTP layer enforces download permission and never logs bytes. |

Future manual submission attempts and government receipts will be **separate** tables linked to a batch artifact, with their own evidence and states. No fields in these three records claim that a learner revision was submitted, reported or accepted.

## Integrity and transaction review

The generation transaction takes a provider/year advisory lock, then profile locks in stable learner order. For each proposed member it requires the latest revision UUID/hash, an unchanged source digest and validation digest, the applicable provider QA policy, no open correction, and no mandatory aim exclusion. It rejects duplicate learner references and provider/year mismatches. It rechecks all source digests before writing the immutable artifact. One serializer emits a single Header/Provider and one Learner element per unique reference; the complete result is checked against the pinned XSD. The same request key returns the stored bytes and SHA; a different payload using that key fails.

PostgreSQL constraints and triggers reject membership with a foreign provider/year, stale hash, duplicate profile/reference, and changes or deletes to batch, membership or artifact rows. An artifact has exactly one parent (batch or individual diagnostic audit event). The batch and artifact are inserted in one transaction; failures roll back all three records. A deferred constraint verifies that a committed batch has at least one membership and exactly one artifact. No existing learner or Aptem table is migrated.

The current managed reporting and unmanaged learner storage must still resolve to the same identity-checked PostgreSQL database for these locks and rechecks. Normal application flags stay off. Migration `0042_phase7_batch_artifacts` follows 0041 and creates these three tables and PostgreSQL guards. Migration `0043_phase7_unique_artifact_filename` follows 0042 and makes filenames unique; a provider/second scoped advisory lock allocates its two-digit serial across individual and batch diagnostics. Both are rehearsed only on a fresh disposable PostgreSQL 18 instance with synthetic sources.

## Interface review

The central page uses the existing purple, neutral surfaces and type scale. The main information hierarchy is: collection/period and scope controls; status totals; a searchable, paginated learner ledger; then guided preview and immutable export history. It uses one operational table rather than a grid of repeated cards. Mobile keeps the same statuses and actions in stacked rows. The learner action opens the existing ILR Admin experience.

## Known exclusions

Prior attainment requires evidenced `PriorLevel` and `DateLevelApp`; descriptive qualification text cannot be converted automatically. A missing required record blocks the batch. Historical Aptem data is not imported. Full-return FIS validation and government submission are outside this phase; the diagnostic artifact is a local testing file.
