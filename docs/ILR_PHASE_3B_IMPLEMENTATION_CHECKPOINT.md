# Phase 3B — Learner ILR aim child records checkpoint

**Branch:** `feature/ilr-programme-aims`  
**Rehearsal:** 11 December 2026, synthetic data only  
**Status:** Implementation prepared for review. Normal learner ILR persistence remains disabled. No Phase 4, QA, XML or batch work began.

## Implemented

- Reused the Phase 3A `IlrAimFam` relationship for SOF, ACT, RES, EEF, LSF and LDM. Dated FAM records now have stable IDs, revisions, source and evidence. Existing template defaults retain `published_template` provenance. The earlier aim editor now retains FAM IDs when the same SOF, RES or LDM code is saved.
- Added learner-specific financial records for TNP1–4, PMR1–3 and RIP1; hours records for HRS1, HRS3 and HRS4; and optional provider specified delivery monitoring occurrences A–D. Each record is linked to the shared programme/component aim. Prices and payments are separate dated rows. No catalogue price or RPL value is copied into an actual record.
- Added atomic Add/Edit/Delete contracts under `.../aims/{aim_id}/children/{kind}/`. PATCH/DELETE append the record UUID. All writes require staff edit permission, CSRF, a server-derived actor, a reason and the quoted **aim** revision in `If-Match`. The service locks episode then aim, validates the resulting child set, increments aim and episode revisions, and appends a before/after event. Only draft/proposed rows can be changed by this API.
- Integrated record sections inside the existing expandable aim cards. The 2026/27 backend catalogue drives searchable type and dependent code controls; unsupported learner-editor FAM types are hidden while the full catalogue remains available elsewhere. Historical rows display their source and state and have no edit/remove controls. Learning Delivery HE remains unavailable.
- Corrected the pinned provider monitoring occurrence catalogue from numeric 1–4 to official A–D, verified by rebuilding from the pinned source archive. The shared select now renders its option panel inside an active native dialog, so the modal Add/Edit form is keyboard and pointer operable.

## Database architecture

`programme_suitability.0035_learner_ilr_child_records` adds `source` and `updated_at` to `ilr_aim_fam`, plus three `public` tables owned by the migration owner:

| Table | Key fields | Integrity |
| --- | --- | --- |
| `ilr_aim_financial_record` | UUID PK, protected aim FK, type, code, effective/payment date, whole-pound amount, state, source/evidence, revision, actor/timestamps | DB type/code check, amount range, aim/date index; trigger restricts to FM36/PT25 programme aim and checks RIP1 range. |
| `ilr_aim_hours_record` | UUID PK, protected aim FK, HRS type/code, whole hours, state, source/evidence, revision, actor/timestamps | DB HRS1/3/4 check, amount range, unique aim/type/code; programme aim trigger. |
| `ilr_aim_provider_monitoring` | UUID PK, protected aim FK, occurrence A–D, provider value (20 characters), state, source/evidence, revision, actor/timestamps | Unique occurrence per aim, nonempty value and occurrence checks. |

`0035` replaces the FAM reported guard with a shared child guard. It checks the aim and episode under row locks, rejects reparenting, and blocks writes to reported aims/episodes. `programme_suitability.0036_learner_ilr_child_integrity` adds partial unique indexes for singleton SOF/RES/EEF, LDM code, ACT effective start, and TNP code/date, plus FAM date checks and direct SQL protection for confirmed child rows. Existing Phase 3A aim, episode and append-only event triggers remain in place. A future authorised correction must use an audited superseding workflow; no unlock route exists.

Both migrations are additive. `0035` reversed and reapplied successfully with empty child tables. `0036` through `0032` reversed and reapplied on the empty rehearsal schema, retaining the programme catalogue. Reverse functions refuse populated child history. Existing catalogue, learner ILR, Extended ILR and signed-document tables were not changed.

## Official 2026/27 rules covered

- Financial type/code dependencies, TNP initial training and assessment prices, dated replacement/residual prices, PMR payment rows, RIP1 range, and separate historical price rows use the [TNP](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/AppFinRecord/field/AFinType/attribute/TNP), [PMR](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/AppFinRecord/field/AFinType/attribute/PMR) and [RIP](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/AppFinRecord/field/AFinType/attribute/RIP) specifications. ADP and unassigned codes are rejected.
- HRS occurrence, whole-hour, code and aim applicability follow the [Hours Code field](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/HRSRecord/field/HRSCode). HRS3 may be entered while an aim is continuing when staff supply practical-period completion evidence; it is not tied to the later assessment outcome.
- ACT and LSF date requirements use the [Learning Delivery FAM entity](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/LearningDeliveryFAM). ACT new starts use code 1; historic ACT2 remains visible only where applicable. Programme and English/maths component applicability is enforced by the service and PostgreSQL trigger. The final ACT date-to is required by submission preflight when an actual end exists.
- Provider occurrence A–D and the 20-character value follow [occurrence](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/ProviderSpecDeliveryMonitoring/field/ProvSpecDelMonOccur) and [value](https://guidance.submit-learner-data.service.gov.uk/26-27/ilr/entity/ProviderSpecDeliveryMonitoring/field/ProvSpecDelMon).

The shared rules engine remains a **subset preflight** (`submission_ready: false`). Full official validation, RPL approval reconciliation, payment receipt evidence verification, historical identifier reconciliation and provider XML remain later release gates. Staff must enter learner-specific agreed values and source evidence; the system does not infer them from programme costs or overwrite signed/approved material.

## Isolated verification

- A new dedicated `postgres:18` container used only `127.0.0.1:55550`; `ilr_phase2b_disposable` was created inside it. The isolated settings exposed only the `default` alias, loaded no shared `.env`, and checked database name, user, server version and a private per-container marker on every new connection. PostgreSQL reported **18.6**, user/schema owner `ilr_phase2b`. The actual managed migration chain ran from zero through `0034`, then reviewed SQL for `0035` and `0036` was applied. No migration was faked. A minimal synthetic unmanaged `enrolment."Created_users"` table supported the learner identity read.
- **PostgreSQL:** 14 learner persistence/concurrency/API/direct SQL tests passed; 9 existing programme template tests passed; 1 empty rollback/reapply test passed. Direct SQL attempts to reparent, use ADP, duplicate TNP, edit/delete confirmed FAM, and write after reporting were rejected. Separate connections serialised competing child saves and a reported-status transition.
- **Database-free backend:** 43 catalogue/rules/API tests passed, including pinned source checksum verification. An unrelated curriculum cache warm attempt logged a missing unmanaged `programmes` table under the in-memory test settings; it did not fail a test.
- **Frontend:** 127 targeted Learner Profile, ILR, Extended ILR, signature, programme configuration and Edit ILR tests passed. TypeScript, targeted ESLint, Django system check, migration model check and `git diff --check` passed. The UI detector returned no findings.
- **Actual browser persistence:** In a localhost-only synthetic profile shell using the isolated Django API, a staff flow created an episode, added TNP1/TNP2, PMR1, RIP1, HRS1/HRS4, LSF1 and provider A; edited TNP1; added then removed provider B; and reloaded the server state. The episode count changed from zero to one. Desktop and 390px mobile captures were visually inspected: [desktop](ilr-phase3b-desktop.png) and [mobile](ilr-phase3b-mobile.png). The synthetic shell exercises the real Admin component and API; the full production profile route remains covered by frontend tests.

## Remaining gates

The full provider validation rule inventory and XML mapping are not implemented. There is no reported-record correction endpoint, QA revision approval, export, HE support or automatic RPL/contract/learning-plan import. Practical-period completion and payment receipt evidence are staff-supplied; trusted source integration is Phase 4 work. Before deployment to any existing database, review its migration state, possible pre-existing FAM duplicates against the new unique indexes, unmanaged schema dependencies and historical learner returns. Keep normal application persistence disabled pending separate deployment approval.

This checkpoint is ready for Phase 3B review. Phase 4 has not started; no commit, push or merge was made.

## Rehearsal cleanup

The exact dedicated container ID and localhost-only binding were checked before stop and removal. Docker now lists no container with the Phase 3B name, and ports 55550, 8018 and 3002 have no listeners. The four temporary browser harness files and private temp credential file were removed after verifying their paths. The two synthetic screenshots above remain for review. No existing, shared, Neon or production database was connected to or modified.

## Phase 3A visual review refinements completed during Phase 3B

- The approved Edit ILR tabs and existing learner ILR/Extended ILR components remain in place. Programme and component cards now show a larger aim title, the LARS v12 description beside the code, readable label/value rows, and UK display dates. The reporting values remain ISO dates in the API/database. The three desktop information columns stack on mobile.
- The episode response now includes the published template's version number and publication date. The UI shows **Version 1 · 2026-27 · Published** in the synthetic example; the UUID is available under Technical details. The API continues to expose the stable version ID for references.
- Required and non-applicable labels come from the shared backend draft rules. Fields outside the current rule coverage say **applicability pending**, avoiding a false claim that a missing value is optional. Known optional provider monitoring is labelled separately. Full field classification remains part of the submission validation gate.
- Financial, Hours, ACT, Funding/Monitoring, and provider monitoring are separate expandable sections within each applicable aim. Reported, confirmed, draft, and proposed template rows have distinct group headings. Historical rows remain visible even where that child type is no longer applicable to a new component record; adding and editing there is disabled. The browser shows ACT defaults under **Proposed template defaults**; no confirmation action is implied. History remains collapsed until requested.
- The database schema and triggers did not change in this refinement. Migration `0034` and its reported aim/FAM protection remain intact. A future authorised correction must supersede reported values while retaining aim IDs, previous export snapshots, and append-only audit events; it must not update or delete protected reported rows in place.

### Populated visual captures

All captures use an isolated synthetic learner and the real Admin component/API. The aim captures include both programme and component aims.

| Surface | Desktop | Mobile, 390px |
| --- | --- | --- |
| Programme and component aims | [Desktop aims](ilr-phase3b-aims-desktop.png) | [Mobile aims](ilr-phase3b-aims-mobile.png) |
| Edit financial record | [Desktop financial](ilr-phase3b-financial-desktop.png) | [Mobile financial](ilr-phase3b-financial-mobile.png) |
| Edit hours record | [Desktop hours](ilr-phase3b-hours-desktop.png) | [Mobile hours](ilr-phase3b-hours-mobile.png) |
| Edit ACT record | [Desktop ACT](ilr-phase3b-act-desktop.png) | [Mobile ACT](ilr-phase3b-act-mobile.png) |

The isolated browser saved a component's planned end date and verified the new value after a fresh server reload. The full production Learner Profile route could not be exercised against this minimal isolated URL configuration: it intentionally omits the existing ILR, Extended ILR, wizard layout, and broader profile APIs. The temporary shell renders the real `LearnerIlrProfile` and its live Admin API, while the existing BoardPage and wizard tests cover integration and the other two tabs. The isolated browser itself confirmed all three tab controls were present; it did not establish end-to-end browser operation of the ILR and Extended ILR tabs.

### Follow-up verification

A new dedicated PostgreSQL 18.6 container was verified with the `purpose=ilr-phase3b-visual-disposable` label and `127.0.0.1:55550` binding. Its `ilr_phase2b_disposable` database used a private marker checked by the isolated Django settings. The actual migration chain ran through `0036`, with a minimal synthetic unmanaged identity table. After screenshot capture, the disposable database was recreated for clean tests. **24 PostgreSQL** persistence and concurrency tests, **43 database-free backend** tests, and **143 targeted frontend** tests passed. New frontend tests check that reported and confirmed records remain visible and read-only beside draft and proposed rows, including historical records on a component. TypeScript, targeted ESLint, `git diff --check`, and the UI detector passed. An initial unrestricted parallel frontend run had one mock timing failure; the focused rerun with two workers passed all 143 tests. A curriculum cache warm attempt under the in-memory backend test settings logged its known missing unmanaged `programmes` table without failing a test. The verified disposable container and six temporary harness/credential files were removed; ports 55550, 8018 and 3002 are closed.

The roadmap still includes learner-level Admin identity, prior attainment, health/disability, employment and learner monitoring records; full submission rule coverage; controlled reported-record correction; and historical return/export reconciliation. These remain separate gates before provider reporting. No Learner Profile implementation beyond the Phase 3B approved scope was started.
