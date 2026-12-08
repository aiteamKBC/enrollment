# PCP pathways by cohort — implementation and activation

Implemented 6 December 2026. Existing uncommitted work was preserved. This change does not publish configuration or migrate learner records.

## Administrator workflow

Programme Structure → Project Controls Professional Level 6 → Cohorts → a cohort now has **Groups** (default) and **Pathways**. The programme-level Pathways tab has been removed. Other programmes retain their existing cohort pages.

The existing three-card editor is reused. Labels, ordering, Add module and up/down controls remain available. New cohort configurations use the rules explicitly requested in the latest attachment:

| Pathway | Mandatory modules | Optional selections | Required credits |
|---|---:|---:|---:|
| Operational | 3 | 2 | 6 |
| Strategic | 3 | 2 | 6 |
| Chartered | 5 | 1 | 6 |

The picker reads only active scheduled curriculum within the exact local programme/cohort. It groups repeated deliveries of the same academic module ID into one choice while retaining group, delivery and pinned revision IDs. Different IDs with the same title remain separate choices with their groups displayed; names alone are never treated as academic equivalence. Selecting a mapping preserves the editable pathway label.

The server rejects foreign cohort identities and foreign/inactive revisions. Unmapped drafts can be saved; publication requires valid mappings, established credit rules and verified KSB coverage. A module delivered using multiple revisions across groups retains all those revision bindings, then resolves the learner's existing home curriculum group at selection time.

## Storage and publication

No new database table or migration is required. The existing `programme_modules_admin_drafts` table stores independent private records under `actor:cohort-pathways:<cohort UUID>`. Each contains:

- Cohort record: `programmeId`, `cohortId`, `cohortName`, pathway definitions, module labels/order/credits and explicit `catalogueBindings` (`moduleId`, `revisionId`).
- Publication base version and a fingerprint of that specific cohort's published content.
- Previous draft content in `reviews` when an administrator explicitly reconciles a stale cohort draft.

The existing wizard publication JSON stores `programmeModules` → PCP → `cohortPathwaysVersion: 1` and `cohortPathways[]`. Each published cohort record contains a server-created `catalogueSnapshot`: programme-wide KSB definitions, per-module coverage, exact cohort ID and scoped delivery/group identities. The existing wizard publication and learner pin remain the version authority.

Enrolment Form Builder lists saved cohort drafts. **Review [cohort] → Include this cohort in publication review → Publish changes** is the explicit publication route. Including a cohort preserves other cohorts, the historical global PCP definition and current unrelated wizard edits. Missing mappings block publication. A changed cohort fingerprint requires an explicit comparison with the current publication; saving an old draft alone never rebases it. Unrelated wizard version changes do not replace that cohort's published content.

The global private draft at base version 8 and published wizard version 28 were inspected before implementation. Version 28 uses the earlier whole-pathway, all-required configuration (7 total credits in each pathway); the old private draft differs and has incomplete selection settings. Neither was overwritten. The standard six-credit rules apply to **new cohort drafts**, as requested. Existing stable definition IDs retain their labels/order where possible. The four custom Chartered IDs in the old global version cannot safely be equated with standard definitions by name: their old configuration is preserved, and new cohort bindings require explicit review.

## Learner integration

The existing home-cohort resolver is reused without changing its dates, placement or reference-group rules. Eligible new configurations resolve only the publication for that exact programme/cohort. Pending placement or an unpublished/incomplete cohort returns an explanation and no fallback to another cohort.

Existing pinned learner configurations remain unchanged. After an eligible learner saves a new cohort pathway, the existing controlled pathway-change service pins its definitions, selected academic IDs and home curriculum revisions, archives previous preferences and reconciles affected Skills Radar/delivery/calendar preferences. It does not assign academic modules.

Skills Radar keeps the complete mandatory programme KSB catalogue; module coverage comes only from the selected pathway and selected mandatory/optional modules. Existing scoring and Potential Prior Learning calculations are unchanged. Your Modules filters the home academic requirements but preserves the existing eligible alternative deliveries from other cohorts and their existing academic-equivalence checks. Teaching sessions and support preferences continue through the existing calendar services.

## Verification

- Backend: **131 tests passed**, covering 12 new cohort tests plus pathway, safe programme-change, personal-calendar and wizard-progress regressions.
- Focused frontend suites: **59 tests passed** in pathway/editor/persistence tests; **98 tests passed** in catalogue, Groups, navigation and step regressions. Four cohort tests overlap between these runs (153 distinct passing tests).
- Wider frontend run initially exposed 40 failures. Eight obsolete expectations were addressed while preserving legacy editor behavior. The remaining **32 failures reproduce in the separate HEAD baseline**, in pre-existing Radar UI expectations and incomplete wizard test mocks. Baseline: 72 tests, 40 passed / 32 failed. No Radar calculation or wizard workflow was changed to accommodate these failures.
- `npm run type-check` passed (`tsc --noEmit --project tsconfig.app.json`). Production build passed; the existing Vite plugin timing warning is informational.
- Browser against isolated in-memory learners: all three pathway choices saved through Next, Skills Radar loaded, reload persistence passed, home cohort stayed unchanged, Your Modules and six selected teaching sessions appeared in the calendar.
- Actual running administrator application: October 2026 and February 2027 passed default Groups, scoped picker identities/counts, Pathways reload persistence and return-to-Groups checks. No browser JavaScript errors or draft/publication requests occurred. Before/after comparisons confirmed published settings, private drafts and all protected Programme Structure rows were unchanged; the temporary authentication session was revoked.
- Source integrity: 66 protected files match the start-of-task hashes, including formal RPL, module assignment/allocation, scheduling services and Programme Structure models/synchronisation. The earlier academic protection check also passed.

Evidence is under `private/cohort-pathways-*`. Backend tests and isolated browser runs use test databases only. Actual administrator screenshots use the running application and real Programme Structure data, with no draft/publication writes.

Screenshots:

- [October 2026: cohort Pathways](../private/cohort-pathways-screenshots/october-2026-pathways-actual.png) and [scoped module picker](../private/cohort-pathways-screenshots/october-2026-picker-actual.png).
- [February 2027: cohort Pathways](../private/cohort-pathways-screenshots/feb-2027-pathways-actual.png) and [scoped module picker](../private/cohort-pathways-screenshots/feb-2027-picker-actual.png).
- Isolated learners: [pathway selection](../private/cohort-pathways-screenshots/02-learner-pathways-isolated.png), [Skills Radar](../private/cohort-pathways-screenshots/03-skills-radar-isolated.png), [Your Modules/calendar](../private/cohort-pathways-screenshots/04-your-modules-isolated.png).

## Activation and remaining configuration

The live source inspection found **18 distinct module IDs in October 2026** and **4 in Feb 2027**, scoped to their applicable groups. February's current scheduled module choices are:

- Ray-Project Management Office(PMO) copy
- Risk Management copy
- Stakeholder Management & Reporting copy
- Stephen-Portfolio Management copy

Those names are evidence of available choices, not automatic matches to pathway requirements. There is no complete verified cohort mapping yet. Staff must review the academic identities, provide any missing scheduled curriculum through their existing process, save each cohort's mappings and explicitly approve publication. Incomplete cohorts remain blocked for new selections. Previously pinned learners require a separately authorised transition if they are to adopt the new configuration; this implementation does not silently upgrade them.

The running local application also exhibited slow catalogue reads (approximately 27–45 seconds for programme details during this verification). The browser checks completed, but this separate performance issue remains; catalogue loading/synchronisation logic was not changed in this task.

No live migration, configuration publication, LMS connection/write, assignment change, Training Plan edit, Microsoft Calendar/Teams integration, commit or push was performed. Only temporary administrator authentication sessions were issued and revoked for live UI verification.
