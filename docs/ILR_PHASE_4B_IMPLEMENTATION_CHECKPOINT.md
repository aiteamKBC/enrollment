# Phase 4B implementation review checkpoint

**Branch:** `feature/ilr-programme-aims`  
**Scope:** isolated development for newly created learners, 2026–27 FM36 apprenticeship reporting.  
**State:** implementation and synthetic rehearsal complete for the scope below; normal application persistence and activation remain disabled. This checkpoint does not authorize Phase 5, XML, batch export, or deployment.

## Architecture and migration inventory

The approved twelve-table provider–learner–year aggregate is implemented without a second reference generator or reservation table. The latest reviewed migration graph has `0036_learner_ilr_child_integrity → 0037_ilr_reference_allocation → 0038_phase4b_reporting_aggregate → 0039_phase4b_reporting_guards`.

| Migration | New tables | Main role |
| --- | --- | --- |
| 0037 | `ilr_provider_identity`, `ilr_learner_reference` | Approved provider identity; permanent learner reference reservation and unmanaged `Created_users` guards. |
| 0038 | `ilr_provider_reporting_config`, `ilr_learner_reporting_profile`, `ilr_learner_fam`, `ilr_provider_spec_learner_monitoring`, `ilr_logical_episode`, `ilr_logical_aim`, `ilr_correction_draft`, `ilr_reporting_revision`, `ilr_batch_decision`, `ilr_reporting_audit_event` | Provider configuration; learner Admin; stable episode and aim IDs; correction workspace; whole-learner revisions; batch intent; audit history. |
| 0039 | No new table | PostgreSQL scope, identity, immutability, canonical snapshot, source and predecessor, base freeze, append-only, and populated rollback guards. |

The existing `IlrLearnerReference` registry from 0037 is the sole reservation authority. `EnrolmentUser.save()` calls `learner_api.reference_numbers.save_new_learner` for new rows only when the isolated reference gate is enabled. The allocator uses `secrets.choice` for the exact `KBC` plus nine characters from `ABCDEFGHJKLMNPQRSTUVWXYZ23456789` format. Learner insert and reservation share one PostgreSQL transaction and savepoint retry. A normalized email advisory lock prevents repeated or concurrent ORM account creation for one logical learner; the registry and learner column have independent uniqueness checks, and their trigger checks require the same learner ID, UUID and reference. The registry also rejects a value held by an unregistered legacy learner. Existing references are not backfilled or changed. The learner UUID, ULN and learner reference remain distinct.

The two normal database aliases are physically separate in the current deployment configuration. The allocator and Phase 4B service refuse activation unless learner storage and the registry are colocated on one PostgreSQL database. The normal persistence gates remain off.

## Admin, correction and reporting behaviour

The learner Edit ILR Admin tab now loads and saves a provider/year reporting profile, learner FAM, and provider-specific learner monitoring. Before the first seal, staff can save evidenced `EHC 1` and provider monitoring occurrences A/B with optimistic profile revision checks. The 2026–27 FM36 scope does not enable other learner FAM codes without an applicability review. After seal, edits use one learner-level correction draft. The UI exposes the complete candidate as editable JSON, a source comparison with explicit accept/keep decisions, and a reviewed seal action. Drafts and candidates survive reload; desktop and mobile browser rehearsals saved, reloaded, and sealed against the disposable PostgreSQL API.

The correction service snapshots every episode and learner-level section together. It pins a provider config, reference, source digest and release file hashes, and requires a current candidate, draft revision, source digest, reason and request key at seal. A changed source requires explicit reconciliation. Revision text and hash are immutable. Correction-only episode and aim IDs are allocated under the learner lock at seal, preserving earlier IDs and snapshots. Restart requires closed prior aims and RES 1 on the new programme; transfer creates a new programme and emits a continuing component once. Batch include/exclude rows are append-only intent with learner, episode and aim specificity; they cannot establish official return eligibility. The `sealed` audit event is the only lifecycle transition enabled here. QA, export, submission and acceptance transitions are reserved for later separately approved phases.

## Source of truth

| Item | Authority and Phase 4B use |
| --- | --- |
| Learner account, UUID and new reference | Unmanaged `enrolment.Created_users`, with permanent `ilr_learner_reference` reservation; one transactional allocation. |
| ULN and learner details | Existing wizard ILR learner details; projected into source manifest, never replaced by the reference. |
| Employment | Extended ILR employment history; projected into the candidate and compared at each seal. |
| Assessment and RPL | Existing managed assessment and suitability/RPL rows; source hashes pinned. |
| Signed ILR, agreement and training plan | Existing document tables where present; content/source hashes pinned, no overwrite. |
| Provider UKPRN and year scope | Approved provider identity and versioned reporting config; separate from employer organisation UKPRN. |
| Learner FAM and provider monitoring | New learner-level Admin tables before first seal; reviewed correction overlay after seal. |
| Episode and aim facts | Existing Phase 3A/3B base tables before first seal; stable logical registries and later immutable overlay revisions thereafter. |
| Reporting candidate | Highest numbered `ilr_reporting_revision` canonical whole-learner snapshot; prior revisions never edited. |
| Reporting actions | Append-only `ilr_reporting_audit_event`; batch intent in append-only `ilr_batch_decision`. |

## Synthetic verification

The private, identity-checked PostgreSQL 18 container used only `127.0.0.1:55550`, an approved disposable database name and user, a random private marker, and synthetic unmanaged learner tables. No Neon, production, shared development, or existing learner database was used. The complete real migration chain was applied from zero twice, including a synthetic unregistered legacy reference before the second `0037` application. Empty `0039` and `0038` reversal to `0037` and reapplication passed; populated `0039` reversal refused as designed and left the schema applied.

The final isolated PostgreSQL suite passed **17 tests** covering allocation/retry/permanence, same-email repeated and two-connection creation, unregistered legacy collision, profiles and request-key replay, learner Admin, immutable whole-learner corrections, source reconciliation, transfer, agreed break/restart, config replacement, direct SQL reparent and noncanonical insert rejection, batch precedence, and one open concurrent correction. Database-free catalogue/rules/reporting/reference tests passed **57 tests**; targeted frontend integration tests passed **51 tests**. TypeScript, Django system and migration-model checks, and `git diff --check` passed.

Browser captures from the real isolated Admin API are [Admin desktop](ilr-phase4b-admin-desktop.png), [Admin mobile](ilr-phase4b-admin-mobile.png), [correction desktop](ilr-phase4b-correction-desktop.png), and [correction mobile](ilr-phase4b-correction-mobile.png). The synthetic browser shell rendered the actual Admin component and verified persistence after a fresh reload. It did not exercise the full production Learner Profile route.

## Limits and deployment prerequisites

- Historical Aptem identities and accepted returns require a separate evidenced import/reconciliation process. Existing learner reference values and reporting records were neither regenerated nor migrated in this phase. An ordinary new-learner seal fails closed on reported or mismatched base history.
- The source manifest hashes available source rows, but the current document projection is not a reviewed field-level mapping for every signed document, finance, attendance, or return obligation. Trusted negotiated TNP, payment, delivered-hours and acceptance evidence still require integration or staff review.
- Cross-year profile/reference and logical registry structure is present. An accepted prior-year revision link, historical continuity/mandatory-return calculation, and a later collection-year catalogue require the controlled historical import and Phase 5 rules. They are not asserted as operationally verified by the 2026–27 synthetic tests.
- The JSON correction editor is an internal technical workflow; a field-level staff editor, dedicated source-review permissions, and production privacy/retention controls need review before activation.
- The current normal default and enrolment databases must be placed on one reviewed PostgreSQL transaction boundary, with migrations and unmanaged-table guards assessed against the actual schema. Provider identity, staff permission model, release pinning, backups/encryption and operational rollback need deployment approval. `ILR_REFERENCE_ALLOCATION_ENABLED` and `ILR_PHASE4B_PERSISTENCE_ENABLED` stay off in normal settings.

**Phase 5 handoff:** the schema, immutable candidate, source manifest and audit boundaries are ready for QA Verification and Compliance Validation design and testing once the deployment and historical evidence prerequisites are addressed. Phase 5, XML generation and batch export have not begun.
