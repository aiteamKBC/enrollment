# Phase 7 implementation checkpoint — isolated review

**Date:** 12 December 2026. **Branch:** `feature/ilr-programme-aims`. Phase 7 stops at local diagnostic batch review. Normal application persistence and Phase 7 activation remain disabled; there is no submission, historical import, commit, push or merge.

## Delivered

- The staff ILR Management page is linked in the existing navigation. It provides provider, 2026/27 year, R01–R14 period, diagnostic/full scope, name/reference search, programme/cohort/status filters, counts, pagination, learner reporting links, inclusion/exclusion actions, preview, generation and immutable history. Learners without a profile or current candidate and learners needing historical reconciliation remain visible. Programme/cohort display uses the confirmed episode where present.
- The ordinary reporting view displays the current effective sealed candidate and identifies original base aim drafts as historical. Validation and XML use that same candidate. A controlled correction can record evidenced prior attainment, employment/Agreement ID and provider monitoring A/B and delivery monitoring A–D while retaining old revisions.
- Individual and multi-learner diagnostic XML share the same serializer. The header uses actual preparation/generation time, software supplier/package/release, and a unique two-digit serial. Diagnostic filenames are prefixed `DIAGNOSTIC-`. The selected R-period cutoff rejects later aim and financial dates. One Message has one Header and LearningProvider and one Learner per unique reference, with all applicable aims.
- The full provider return is explicitly blocked. Its preview derives a provider/year internal count independent of the table filters or selected page, and lists Aptem, accepted history, other funding scopes and obligation blockers. It never produces an export.

## Database and API inventory

The existing approved Phase 4B twelve-table aggregate and `ilr_learner_reference` registry are reused. The actual `programme_suitability` migration chain has one leaf, `0043_phase7_unique_artifact_filename`, and applies cleanly from 0001 through 0043 in the identity-checked disposable PostgreSQL 18 database. `0037` remains reference allocation; `0038`/`0039` are Phase 4B, `0040` QA, `0041` individual XML. `0042_phase7_batch_artifacts` adds `ilr_batch`, `ilr_batch_membership` and `ilr_xml_artifact`, direct SQL guards and generate/download/exclusion permissions. `0043` adds global filename uniqueness for the shared individual/batch artifact table. An earlier populated reverse of 0042 refused and left it applied. No existing learner reference or reporting record was backfilled or rewritten.

| Route | Method and capability | Result |
| --- | --- | --- |
| `/enrolment_api/ilr/management/` | GET, reporting view | Provider/year learner ledger, statuses, counts and export history. |
| `/enrolment_api/ilr/batches/preview/` | POST, reporting view | Exact candidate preview or blocked full-provider assessment. |
| `/enrolment_api/ilr/batches/` | POST, `generate_ilr_batch` or admin | Rechecks under locks; stores exact batch membership and XML atomically. |
| `/enrolment_api/ilr/batches/<uuid>/download/` | GET, `download_ilr_batch` or admin | Stored exact XML bytes, private/no-store response. |
| Existing learner batch-decision route | POST, reporting edit plus `manage_ilr_exclusion` or admin | Audited include/exclude intent and reason. |

All Phase 7 routes also require the Phase 4B and Phase 7 feature flags. Their only enabled settings module is the synthetic disposable rehearsal. The individual Phase 6 diagnostic download has its own export permission and returns stored bytes. Batch, membership, artifact, QA decision, future submission attempt and future government receipt are separate identities; creating a diagnostic batch never changes a revision to reported/submitted/accepted.

## Source and compliance evidence

The [source map and Aptem contract](ILR_PHASE_7_SOURCE_AND_APTEM_CONTRACT.md) records authoritative fields and future amalgamation gates. The [architecture review](ILR_PHASE_7_BATCH_ARCHITECTURE_REVIEW.md) was recorded before 0042. The [rule coverage matrix](ILR_PHASE_7_RULE_COVERAGE.csv) preserves all 910 distinct pinned official rule IDs: 7 new exact local checks, 12 previously implemented, 10 partial, 17 return-level, 96 non-applicable to current scope and 768 deferred. NI, prior attainment and A/B or A–D monitoring checks were added; current FM36 employment agreement evidence is a local review gate. Rules requiring external, historical, accepted-return or FIS facts remain unresolved. Local validation and XSD validity are not government acceptance.

The [synthetic two-learner XML](ilr-phase7-synthetic-batch.xml) contains one Header, one LearningProvider, two unique Learners and four LearningDelivery elements; the pinned January 2026/27 XSD accepted the whole document. Artifact SHA-256: `423db28b490afb38abe163644dbf5932f420f98aadb7a6b34b1f74c0b685fb88`; XSD member SHA-256: `ffdc38e373f85a5eb5fb0ab7acf9de2c18fc9192c5dcaa4ad4f21d538d086c29`. This file contains synthetic data only.

## Verification

- Disposable PostgreSQL 18, identity marker and synthetic unmanaged source tables created before migration: full 0001–0043 chain applied. **31 rehearsal tests passed**, covering reference allocation, Phase 4B aggregate, source/candidate staleness, multiple learner serialization, XSD, R-period cutoff, filtered/full scope, repeated R05 revision reuse, concurrent same-key generation, exact download, direct SQL and append-only guards, and incomplete/historical visibility. A populated 0042 rollback was rejected as designed before 0043 was applied.
- **68 database-free ILR backend regression tests, 2 Phase 7 permission tests and 17 employment/identifier regression tests passed.** `makemigrations --check --dry-run` reported no changes; Django system check reported no issues. Normal-application Phase 7 endpoints return disabled; staff generation/download permissions are separate.
- **74 targeted frontend tests passed** across learner ILR, shell navigation, Board and programme configuration. TypeScript `tsc --noEmit` and `git diff --check` passed.
- The real Vite UI against the local isolated Django API was exercised in headless Edge at 1440×900 and 390×844. An R04 synthetic diagnostic batch was previewed, stored and downloaded through its new history link: HTTP 200, 3,415 exact XML bytes, no browser JavaScript errors. The full-provider preview displayed its independent blockers.

Screenshots: [desktop ledger](ilr-phase7-desktop.png), [desktop preview](ilr-phase7-workflow-desktop.png), [mobile filters](ilr-phase7-mobile.png), [mobile preview](ilr-phase7-workflow-mobile.png), [blocked full return](ilr-phase7-full-return-blocked.png).

## FIS status and release prerequisites

The official 2026/27 FIS 2627.3 environment was not installed locally, so no FIS result is claimed. For independent verification, obtain that release from the [official desktop downloads](https://submit-learner-data.service.gov.uk/publicdownloads/desktop) on an approved isolated workstation; import only `ilr-phase7-synthetic-batch.xml`; record FIS version, input SHA-256, error/warning report and any rule-specific resolutions; rerun after corrections. FIS checks still cannot establish accepted provider history or government acceptance on their own.

Production activation needs an approved same-database managed/unmanaged transaction boundary, reviewed migrations and permissions, secure artifact retention/access policy, provider configuration and applicable official rules, independent FIS evidence, and the separately approved Aptem/year-to-date reconciliation and submission/receipt contract. Full provider returns remain blocked until those obligations are proved. Phase 8 and submission work have not begun.
