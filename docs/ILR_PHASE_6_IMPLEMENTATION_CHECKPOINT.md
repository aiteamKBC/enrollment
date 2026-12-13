# Phase 6 — individual ILR XML diagnostic review checkpoint

**Review date:** 12 December 2026  
**Branch:** `feature/ilr-programme-aims`  
**Scope:** new FM36 apprenticeship standard learners in 2026/27; synthetic data and an identity-checked disposable PostgreSQL 18 database only. Normal application reference allocation, reporting persistence, QA and diagnostic activation remain off.

## Delivered

- Provider configuration may set `reporting_scope.human_qa_required`. The default is optional human review. Local validation of the exact sealed candidate remains mandatory; an explicit rejection, stale QA/source/configuration/release, open draft, blocking issue or unresolved reporting obligation blocks XML. Optional QA never creates a verified event.
- Structured correction uses Learning start, Funding and monitoring, and Learning end editors, official descriptions beside codes, UK dates, GBP amounts, readable before/after labels, higher table-header contrast and expandable technical details. Changes to an existing original start or planned end require documented administrative-error evidence. Previously reported originals remain fixed. Evidence stays in the sealed draft and append-only sealed audit event; the canonical revision schema remains unchanged.
- `phase6_xml.py` serializes one sealed whole-learner snapshot into one `Learner` with every applicable aim, in official element order. It checks learner-wide aim IDs/sequences, required facts, the pinned January 2026/27 XSD ZIP hash, the member XSD, and the finished XML. Missing mandatory facts fail with a field path; malformed codes fail XSD validation. The sample [synthetic XML](ilr-phase6-synthetic.xml) passes that XSD.
- `phase6_export.py` rechecks the latest candidate UUID and snapshot SHA, source digest, current validation digest, provider policy and QA under a profile lock. An append-only `diagnostic_xml` event binds the artifact SHA-256, candidate, source/configuration, validation event, rule and XSD pins, actor, reason and request key. Repeat keys return the same artifact. The event does not change revision reporting state.
- Learner Profile Admin presents collection year, revision, local validation status, policy, blockers, prior diagnostic status, XML preview and download. GET status and POST generation use `.../reporting-profile/<year>/diagnostic-xml/`, with the new `export_learner_ilr` permission (or admin/superuser) for generation. CSRF and the Phase 6 gate apply. [Field-to-source mapping](ILR_PHASE_6_XML_FIELD_MAPPING.md) records emitted and omitted entities.

## Migration and validation inventory

The complete `programme_suitability` chain has one leaf at `0041_phase6_diagnostic_xml_guard`, following `0040_phase5_qa_lifecycle_guard`. Phase 6 adds **no table**. Migration 0041 adds the export permission and narrows the PostgreSQL audit trigger to diagnostic events bound to the latest sealed candidate, validation event and artifact hash, with no submitted/accepted state. Direct incomplete audit inserts and mutations fail. A populated reverse was attempted on the disposable database; it refused and left 0041 applied. `makemigrations --check --dry-run` found no model changes; `manage.py check` found no issues.

The pinned official 2026/27 v5 CSV still contains **910** rule rows. The updated [coverage matrix](ILR_PHASE_5_RULE_COVERAGE.csv) records 12 exact local conditions, 10 partial, 96 deleted or outside the initial scope, 17 return-level and 775 deferred. Four added exact checks cover `LLDDHealthProb_04/_06` and `LearnPlanEndDate_02/_03`; `LearnStartDate_05` is partial because source birth date may be absent. Local checks also require schema-mandatory ethnicity, sex, disability indicator and postcodes. Of the deferred rows, 751 concern potentially applicable learner, aim, employment, cross-record or field-definition rules; 24 require derived/external/FIS scope review. These are **unresolved**, not represented as passed government compliance.
Each of the 10 partial rules now has a specific scope and dependency note in the matrix, including full-return duplicate-reference checking, assessment-price conditions, restart hours exclusions, combined-authority SOF treatment and source birth-date availability. The 775 deferred rules are conservatively triaged by official category rather than assumed inapplicable; their rule-by-rule determination is a production blocker.

The schema ZIP SHA-256 is `a19e9933b156cc3908f8f3ac224dcfb068e2ff38ce5e336b72d96638e4c77d3a`; its January XSD member SHA-256 is `ffdc38e373f85a5eb5fb0ab7acf9de2c18fc9192c5dcaa4ad4f21d538d086c29`. The rules CSV SHA-256 is `baefb846fce345634df760cad6553bc06af7764577a97cfd853ad9a669afaf65`.
The repository ignore rules now explicitly retain the pinned schema ZIP, official rules CSV and generated coverage CSV for review and future versioning.

## Synthetic verification

- Full disposable PostgreSQL migration chain through 0041: passed, including pre-0037 unregistered legacy reference collision fixture. **30 PostgreSQL tests passed** for reference allocation, reporting revisions, correction date evidence, optional/mandatory QA, stale/rejected export, direct SQL guard, idempotency and immutable history.
- **66 database-free backend tests passed** for catalogue, rules, reporting snapshots, reference format, local validation and XML. XSD tests covered one learner across two episodes/four aims, learner/employment/provider child entities, missing mandatory values, invalid codes and duplicate sequences.
- **61 targeted frontend tests passed** across six files. TypeScript type check, Django system check, migration-model check and `git diff --check` passed.
- A real Edge browser loaded the complete `LearnerIlrProfile` component against the disposable Django API. Both desktop and mobile generated XSD-valid preview XML, downloaded the diagnostic file and reloaded to show persisted candidate status. A separate browser inspection opened the grouped correction editor. The browser shell was a temporary synthetic harness; the normal authenticated production route was not exercised.

| View | Desktop | Mobile |
| --- | --- | --- |
| Learner Profile with XML preview | [desktop](ilr-phase6-desktop.png) | [mobile](ilr-phase6-mobile.png) |
| Grouped correction editor | [desktop](ilr-phase6-correction-desktop.png) | [mobile](ilr-phase6-correction-mobile.png) |

## Boundaries and next phase

The file is an **individual diagnostic artifact**. XSD validity and the implemented local subset do not establish complete provider-return business-rule validity, FIS results, funding correctness or government acceptance. There is no batch file, government submission, accepted/returned state, production activation or historical Aptem import. Descriptive prior qualification text lacks confirmed ILR prior-level/date coding, so no `PriorAttain` element is invented. External reference and historical applicability, RPL hours/price reconciliation, return obligations and the remaining rule matrix need further review.

The separate [database deployment assessment](ILR_PHASE_5_DATABASE_DEPLOYMENT_ASSESSMENT.md) still governs the managed/unmanaged database boundary; the allocator and reporting transaction require an approved colocation or consistency design before any normal activation. No existing application database was connected to or changed. Phase 6 is ready for **review and Phase 7 planning**; Phase 7 ILR Management and Get ILR Batch has not begun. No commit, push or merge was made.
