# Phase 5 — QA verification and compliance validation checkpoint

**Review date:** 12 December 2026  
**Branch:** `feature/ilr-programme-aims`  
**Operational scope:** newly created learners, FM36 apprenticeship standards, 2026/27. Normal application persistence and QA gates remain disabled. All database writes and browser records in this checkpoint used synthetic data in an identity-checked disposable PostgreSQL 18 container.

## Delivered

- The Learner Profile Admin tab now offers structured whole-learner corrections. Staff edit aims through contextual code controls and LARS aim selection, and add/edit learner or aim child records through dialogs. Restart/transfer episodes and continuing component links have controls. The HTTP correction endpoint accepts one typed change, enforces a draft revision token, and reconstructs the canonical whole-learner snapshot on the server. No raw editable snapshot JSON is exposed to staff. The before/after review is shown before the staff confirmation and seal.
- Validation runs against the exact latest sealed candidate. Issues have severity, code, description, field path, episode/aim/record identity and official rule ID where the implemented condition matches the pinned rule. The panel shows counts, release, candidate and a Resolve action. It deliberately states that QA is separate from export, submission and government acceptance.
- An authorised reviewer can verify or reject a candidate with a reason. The server checks the revision UUID and SHA-256, latest validation digest, current source manifest, provider configuration, pinned releases, open correction and batch decisions again under a profile lock. QA events bind rule and engine digests, validation event, source digest, actor and timestamp. The database allows only the first sealed event and one bound QA decision per revision; it rejects direct incomplete decisions and updates/deletes. A changed source, configuration, release, batch intent or open correction makes a previous approval stale. Revalidation of an unchanged verified revision leaves one revision and its original QA decision intact for later monthly returns.
- Learner source projection now includes the PLR ULN and hashes suitability/RPL reports, reductions and signatures, confirmed assessment, ILR/Extended ILR records and installed signed document sources. Source reconciliation retains explicit decisions without changing source or signed records. The reference registry and existing reference allocation remain the authority for new learners.

## Database and API inventory

Phase 4B's twelve-table reporting aggregate and permanent reference registry remain as approved. Phase 5 adds **no table**. Migration `0040_phase5_qa_lifecycle_guard` follows `0039`, declares the `programme_suitability.verify_learner_ilr` permission on `IlrReportingRevision`, and extends the PostgreSQL audit guard for a single verified/rejected sequence-2 event. Its populated reverse deliberately refuses to discard QA history. The complete `programme_suitability` graph has one leaf at `0040`; `makemigrations --check --dry-run` found no model drift.

The existing profile and correction routes remain gated by `ILR_PHASE4B_PERSISTENCE_ENABLED`. Phase 5 adds `GET/POST .../reporting-profile/<year>/validation/` and `POST .../reporting-profile/<year>/qa-decision/`, gated by `ILR_PHASE5_QA_ENABLED`. Staff with learner reporting view access can run validation; QA decisions require the separate admin reviewer role, Django superuser or explicit `verify_learner_ilr` permission. The latter was verified as an actual created database permission and with an assigned synthetic user.

## Pinned official rule coverage

The reviewed input is the DfE 2026/27 **validation rules v5**, dated 22 October 2026, stored at `docs/ilr-reference/2026-27/validation-rules-v5.csv` with SHA-256 `baefb846fce345634df760cad6553bc06af7764577a97cfd853ad9a669afaf65`. `docs/ILR_PHASE_5_RULE_COVERAGE.csv` inventories all **910** official rule rows. The generator checks the input hash and row count before writing the matrix.

| Coverage | Rules | Interpretation |
| --- | ---: | --- |
| Implemented | 8 | Exact checked condition in the current learner/aim preflight: R_07, R_30, R_31, R_43, CompStatus_06, Outcome_09, StdCode_01, HRSType_18. |
| Partially implemented | 9 | A local condition is checked, but exclusions or the official rule's full scope still need verification: R_06, AFinType_02, AFinType_07, AFinType_10, AFinType_13, HRSType_01, HRSAmount_03, LearnDelFAMType_01, LearnDelFAMType_09. |
| Non-applicable to current rehearsal | 96 | Deleted rules and conditional non-HE/out-of-scope rules. Reassess for a changed programme or prescribed HE aim. |
| Return-level | 17 | Requires a complete provider return or file context. |
| Deferred | 780 | Not implemented in the Phase 5 local engine; applicability must be assessed before claiming full compliance. |

The current engine also checks local KBC reservation and UKPRN identity, PLR ULN presence/source agreement, approved configuration and release/source continuity, learner FAM evidence, monitoring, employment effective-date duplication, agreement evidence, cross-aim identity, LARS applicability, programme/component dates, completion/outcome, ACT, financial and hours records, restart/transfer links, and discretionary batch exclusions. It emits blocking errors, warnings and review-required issues. Non-applicability is explicit in the coverage matrix and Phase 2A field requiredness; no full-return or government submission-ready state is asserted.

## Synthetic verification

- Fresh disposable PostgreSQL 18 migration chain `0001` through `0040`, with synthetic unmanaged learner/source tables and an unregistered legacy reference inserted before `0037`: passed. `manage.py check`: no issues. The final permission exists once. A populated `0040` reverse refused and left `0040` applied. An empty reverse/reapply was also exercised earlier in the isolated rehearsal.
- PostgreSQL reference allocator and reporting/QA rehearsal: **25 tests passed** after the final migration replay, covering legacy collisions, repeated and concurrent creation, immutable reference reservation, structured correction and transfer, source reconciliation, source/RPL staleness, verified/rejected QA, actual delegated reviewer permission, concurrent QA/correction, direct SQL protections and monthly reuse.
- Backend database-free catalogue, schema, reference, template and Phase 5 validation suite: **61 tests passed**. Frontend targeted Learner Profile, Admin, programme configuration and board suite: **61 tests passed**. TypeScript type-check, migration-model check and `git diff --check`: passed.
- The complete `LearnerIlrProfile` component was exercised in Edge against the isolated Django API with a synthetic learner. The browser opened a correction, saved a structured planned-end-date change, showed the before/after value, sealed revision 2, ran validation, QA verified it and reloaded to confirm persisted status. Desktop and mobile layouts were inspected. This was a temporary full-profile harness, not a normal authenticated production route.

## Visual evidence

| View | Desktop | Mobile |
| --- | --- | --- |
| Learner Profile Admin | [desktop](ilr-phase5-profile-desktop.png) | [mobile](ilr-phase5-profile-mobile.png) |
| Structured correction | [desktop](ilr-phase5-correction-desktop.png) | [mobile](ilr-phase5-correction-mobile.png) |
| Persisted QA result | [desktop](ilr-phase5-qa-desktop.png) | [mobile](ilr-phase5-qa-mobile.png) |

## Deployment boundary and remaining gates

The separate [database deployment assessment](ILR_PHASE_5_DATABASE_DEPLOYMENT_ASSESSMENT.md) maps checked-in aliases, router behavior and managed/unmanaged schema boundaries. The tested allocator and reporting transaction need colocation; the normal aliases may be physically separate. Actual deployment targets were not queried. Colocation versus a redesigned consistency protocol requires separate approval and an approved clone rehearsal. Enabling the new learner allocator on a split database would fail closed and could block account creation.

This is **partial local validation**. The 780 deferred, 9 partial and 17 return-level rules require an applicability review and, where needed, implementation and independent QA. RPL evidence changes are detected and invalidate QA, but quantitative RPL-to-hours and price reconciliation is not complete. Batch exclusions remain subject to official return obligation review. Historical Aptem accepted returns, original references, future-year catalogues and imported baseline identities remain separate controlled work. The actual production Learner Profile route, XML/XSD, FIS/full-return validation, batch export and government acceptance have not been exercised or represented as complete.

Phase 5 is ready for **review of the isolated implementation** and for planning Phase 6 Individual ILR XML Export. Phase 6, export, deployment and normal gate activation have not begun. No existing learner data was imported or modified; no commit, push or merge was made.
