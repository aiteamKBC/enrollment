# RPL assessment review and first official Training Plan approval

For new catalogue learners, Wizard Finish allocates the home group and submits
onboarding but does not assign modules. All new learners, including those without
Potential Prior Learning, see **Training Plan Under Review** until the assessor
successfully finalises the existing Suitability & RPL Report. Finalisation applies
the approved modules atomically. Financial decisions remain report-only: ILR
records, employer contracts and funding amounts are not updated.

## Evidence and persistence

New report evidence uses the learner's confirmed Programme Structure programme,
home cohort and the existing common/reference/assigned curriculum resolver.
Module hours, durations, KSBs and content come from each delivery's pinned
`CatalogModuleRevision`, never an unrelated latest revision or the legacy learner
plan. Module, delivery, revision, group and cohort identities are frozen alongside
programme price and EPA cost. Missing values remain missing; zero is valid.

The existing report stores are reused; **no migration is required**:

* `source_snapshot.trainingPlan`: frozen standard curriculum, candidate deliveries
  and programme pricing.
* `source_snapshot.proposedPlan`: the submitted learner proposal, when present.
* `source_versions.catalogueBaselineHash`: optimistic protection against changed
  catalogue evidence between initial display/calculation/save.
* `source_versions.rplAssessment`: schema-versioned assessor delivery decisions,
  decimal calculation results, financial confirmation and reviewer/time metadata.
  This metadata is distinct from the evidence snapshot and its hash.
* Existing `SuitabilityRplReduction` rows: full or partial assessor reductions.
* `source_versions.evidenceRefreshHistory`: explicit refresh reason, actor, time,
  previous evidence hash and complete previous draft evidence/decisions/approvals.

An existing draft is never silently refreshed. The administrator must provide a
reason and confirm resetting current reductions/approvals. Narratives remain for
review, and the previous draft is retained in refresh history. Incomplete new
evidence aborts refresh. Finalised reports require the existing amendment flow;
issued artifacts and signatures remain unchanged.

## Calculations

`programme_suitability.rpl_review.calculate` is shared by server previews and
report saving. Decimal values are serialized as strings in assessment metadata.

```
original hours = sum of standard pinned module OTJ hours
RPL hours = sum of assessor reductions
remaining standard hours = original hours - RPL hours
ratio = RPL hours / original hours
percentage = ratio * 100
training cost = programme price - EPA
suggested discount = round_half_up(training cost * ratio, 2)
adjusted price = programme price - explicitly confirmed discount
delivery difference = selected delivery hours - corresponding standard hours
projected delivery hours = remaining standard hours + delivery differences
```

The percentage is not rounded before calculating money. Zero original hours has
no calculable ratio. Missing pricing/hours never produces a fabricated suggestion.
A blank financial input is `null`, not zero. Entering an amount or choosing **Use
suggested amount** is explicit confirmation; a non-suggested amount requires a
reason. Negative, non-finite, over-precision and excessive amounts are rejected.
EPA is unchanged. A context fingerprint binds confirmation to baseline, reductions
and delivery selections. Changed inputs require financial review again.

The normal assessment interface selects full-module reductions with checkboxes.
Existing partial reductions and their evidence remain unchanged and are labelled
read-only; unchecking explicitly removes them, and checking again selects full
hours. The backend retains partial-hour support for compatibility.
Changes to reductions/evidence/delivery selections invalidate the RPL narrative
approval. The backend independently validates duplicates, bounds, pinned candidate
identities and the existing two-calendar-month overlap limit.

## APIs and UI

Existing report APIs, finalisation, amendments, PDF issuance and signing remain.
Two administrator-only, CSRF-protected actions are added under the existing report
URL:

* `POST calculations/`: calculate against server evidence without saving.
* `POST refresh-evidence/`: revision-checked explicit draft refresh.

Your Modules returns the persisted proposal snapshot after successful learner
Finish instead of reconciling it against today's catalogue. Its controls are
read-only. Home-cohort cards remain dark purple independently of selection;
alternative cards remain lavender. Non-RPL learners do not receive proposal
selection controls; they share the new assessor approval gate after Finish.

PDFs distinguish learner proposals, assessor-recorded decisions, suggestions and
confirmed financial values. First report finalisation applies the official plan
only for learners enrolled in the new approval workflow.
AI uses frozen catalogue content/mappings and advisory proposal evidence; it does
not approve or apply reductions, prices or assignments.

## Verification and operational boundaries

Run backend tests only with the memory-only, network-blocking runner:

```
cd backend
.venv\Scripts\python.exe -B manage.py test programme_suitability.test_rpl_review programme_suitability.test_rpl_report programme_suitability.test_your_modules programme_suitability.test_your_modules_proposal programme_suitability.test_wizard_finish programme_suitability.test_server_pdf programme_suitability.test_signature_workflow programme_suitability.test_allocation_service programme_suitability.test_rpl_workflow_regressions --settings=programme_suitability.test_settings --noinput
```

Frontend coverage includes `RplPlanReview.test.tsx`, existing report/signature tests,
Your Modules, timeline and learner-step gating tests. TypeScript and migration
consistency checks are also required. Browser verification uses the production
components on port 3001 with intercepted API requests and isolated calculations;
it does not submit or save the live learner.

The read-only Marketing Executive example gives 358.00 original hours, 109.99 RPL
hours, 248.01 remaining hours, GBP 1,566.90 suggested discount and GBP 4,433.10
suggested adjusted price. An alternative with 11.75 fewer hours changes projected
delivery hours to 236.26 without increasing the RPL discount. These are test
examples, not programme-specific production constants.

Before downstream financial application or advanced reconciliation, resolve:

* Academic equivalence for unverified cross-cohort candidates and distribution
  of partial reductions across individual activities. The system does not infer
  either from names or proportionally rewrite week/component evidence.
* Controlled amendments/reassignment of an already approved operational plan.
* Document reissue/signature requirements and handling of changed source data.
* Applicable funding-year rules, eligible training costs, negotiated-price
  evidence, employer agreement, EPA treatment and ILR financial mappings.

The financial formula is an internal suggestion, not funding-compliance approval.
Existing legacy report snapshots must be explicitly refreshed or amended before
using the new catalogue assessment controls.

## Verification record (3 December 2026)

The following records describe the preceding report-only phase, before the
first-plan application workflow below.

* Focused backend: 180 passing tests. The final report/PDF/signature subset was
  rerun after preserving financial reviewer metadata in previews: 86 passed.
* Focused frontend: 96 passing tests across six files.
* Broader frontend: 484 passed, 32 failed and six unhandled errors. The preserved
  pre-change source with identical dependencies produced 476 passed, the same 32
  failures and six errors. The eight added tests pass; no new failing test names.
  Existing failures are in Skills Radar/step-visibility fixture expectations.
* The older HTTP integration suite has 12 setup errors involving the SQLite
  `Wizard_Cv_Job.id` fixture. All 12 reproduce against the pre-change source.
* TypeScript, `git diff --check` and isolated migration consistency passed.
* Real catalogue data for learner 1601 was inspected in PostgreSQL read-only
  transactions. The learner was not submitted, refreshed, edited or saved.

Browser screenshots under `.cache/` mount the production components on the
existing port 3001 with intercepted requests. Calculations execute the real
Python decimal function against an isolated fixture; no shared writes occur.
Submitted-proposal demonstrations are simulated because the inspected learner has
not completed Finish. Existing draft reports remain unchanged until an authorised
administrator explicitly refreshes their evidence.

## Files changed in this phase

Backend (under `backend/programme_suitability/`):

* `rpl_review.py` (new), `rpl_report.py`, `server_pdf.py`, `urls.py`.
* `your_modules.py` (extends the existing uncommitted implementation).
* `test_rpl_review.py` (new), `test_rpl_report.py`, `test_your_modules.py`.

Frontend (under `frontend/src/`):

* `api/suitabilityRplReport.ts`.
* `pages/users/suitability-rpl/SuitabilityRplReportTab.tsx`.
* `pages/users/suitability-rpl/RplPlanReview.tsx` and `RplPlanReview.test.tsx` (new).
* `pages/users/wizard/steps/YourModules.tsx`.
* `features/programme-suitability/your-modules/ModuleTimeline.tsx`,
  `ModuleTimeline.module.css`, `model.ts`.
* `features/programme-suitability/__tests__/yourModules.test.tsx`.

This document is new. Other pre-existing uncommitted implementation files were
preserved, with a recoverable pre-change copy in `.cache/rpl-review-before/`.

## Simplified assessor UI

The compact proposal summary appears inside RPL assessment, immediately before
the two outcome options. Fixed modules, potential exclusions and selected
deliveries/cohorts/dates are advisory. The normal module controls are checkboxes;
there are no partial-hour, delivery-selection or per-module evidence editors.
Existing saved decisions remain intact until explicitly changed. Changed module
selections clear financial confirmation, narrative approval and previously
assessed delivery choices. Differences from the learner's exclusions are shown.
Delivery preferences are not automatically accepted or operationally applied.
Legacy report evidence remains compatible and is not silently refreshed.

The temporary development proposal fallback has been removed from code and
runtime configuration. Only submitted proposals frozen into report evidence are
shown. Wizard draft saving is unchanged; an unsubmitted proposal is not report
evidence. No additional environment flag is required.

## Final display formatting and Git handover

Training-hour values display an explicit `hours` suffix, including programme
totals and saved partial reductions. Percentages retain `%`; financial values
use `£` in both the UI and newly generated PDFs. Only presentation changes:
stored values, Decimal calculations and existing issued artifacts are unchanged.
The final focused regression checks remained at 186 backend and 99 frontend
tests passing, plus TypeScript, migration consistency and browser checks.
Temporary standalone Your Modules preview HTML, entrypoint and public data
fixture were removed; recovery copies remain outside the tracked source tree.

## Runtime AI and preview corrections

The observed `POST .../suitability-rpl/ai/rpl/` 500 originated in Azure's
`BlobServiceClient`: the local runtime had neither `AZURE_STORAGE_ACCOUNT` nor
`AZURE_STORAGE_KEY`. The SDK raised `Unable to determine account name for shared
key credential` before reaching the AI provider. Storage now validates its
configuration before SDK construction; CV extraction returns a domain error and
the report endpoint returns an actionable 503 without changing the report.
Missing CV evidence is not ignored or replaced with cached/unverified text.

The frontend previously saved only if no report existed. An existing draft's
changed outcome was therefore not saved before AI generation. RPL generation now
awaits the existing validated, revision-checked draft save and stops if it fails.
AI drafts still clear narrative approval. The CV is extracted once per narrative
request and its version is captured afterwards. The narrative validator also
rejects internal catalogue/calculation field names; human review remains required.

The observed PDF API requests returned 200. The frontend opened a new window
only after awaiting that request, losing browser user activation. It now opens a
blank tab during the click, severs its opener, then navigates to the returned PDF;
blocked popups and API failures are surfaced. The renderer previously omitted
unapproved narrative text even in a draft preview. Draft previews now show it
under an explicit awaiting-approval heading; finalised-report approval rules and
issued artifacts remain unchanged. A no-RPL preview displays the unchanged
programme price rather than an unconfirmed adjusted-price placeholder.

The development proposal helper, response field, feature setting, frontend state
and runtime override have all been removed. Submitted snapshots and normal wizard
draft persistence remain unchanged.

Verification: the user restored local Azure and AI configuration. Actual Azure
downloads and both live AI outcomes succeeded with extraction writes confined to
in-memory SQLite. An unsafe provider response was rejected by narrative validation;
valid standard and adjusted drafts subsequently passed. Real preview views returned
200 for both scenarios against PostgreSQL READ ONLY transactions; the report hash
was unchanged. Both seven-page PDFs were rendered and visually inspected, including
hours, currency, percentage, narratives and signature sections. They are local
draft scenarios, not finalised/issued learner documents:

* `.cache/rpl-runtime-review/standard-no-rpl.pdf`
* `.cache/rpl-runtime-review/adjusted-social-media-excluded.pdf`

The actual profile frontend route was exercised with read-only endpoint responses
and a browser test identity; the PDF tab opened and fallback labels were absent.
No authenticated autosave was executed against shared data. The full backend suite
passed 191 tests, followed by 22 focused report tests including the additional
missing-storage endpoint regression. Frontend: 104 tests passed. TypeScript,
migration consistency and Git whitespace checks passed. No migration is required.

Runtime-fix files:

* `backend/enrollment_service/settings.py`
* `backend/learner_api/evidence_storage.py`
* `backend/programme_suitability/cv_extraction.py`, `rpl_report.py`, `server_pdf.py`
* `backend/programme_suitability/test_cv_extraction.py`, `test_rpl_review.py`, `test_server_pdf.py`
* `frontend/src/api/suitabilityRplReport.ts`
* `frontend/src/pages/users/suitability-rpl/RplPlanReview.tsx`, `RplPlanReview.test.tsx`
* `frontend/src/pages/users/suitability-rpl/SuitabilityRplReportTab.tsx`, `SuitabilityRplReportTab.signing.test.tsx`
* This document.

## First official plan on assessor finalisation — 4 December 2026

This phase supersedes the earlier report-only operational boundary for new
catalogue apprenticeship learners. Existing assigned plans and historical
reports retain their previous behaviour. It does not apply financial decisions
to ILR, employer contracts or funding records.

### Workflow and storage

1. Programme Suitability and provisional curriculum selection remain unchanged.
2. Learner Finish retains cohort rollover, required curriculum review, home-group
   allocation, capacity safeguards, submission and proposal snapshot persistence.
   It does not write the first official module plan. Staff completion and manual
   placement also defer first assignment. A learner without a home-group seat
   remains pending until controlled manual placement succeeds.
3. `Assessment.review.trainingPlanApproval` records `awaiting_assessment`.
   The profile Modules tab shows programme/home placement and **Training Plan
   Under Review** instead of presenting baseline curriculum as assigned modules.
4. Existing Finalise report validates onboarding, placement, report permissions,
   revision, narrative approvals, financial confirmation, frozen source evidence,
   proposed exclusions, exact deliveries, curriculum identity, dates and capacity.
   The confirmation dialog lists the remaining plan; an incompatible proposal
   requires explicit confirmation rather than silent schedule substitution.
5. No relevant prior learning assigns the full home-group plan. Relevant prior
   learning excludes fully reduced modules, retains partial reductions, and uses
   compatible verified delivery selections. Home placement remains unchanged.
6. Report finalisation, plan assignment, reservations and projections use one
   `default` transaction. The existing assignment database guard verifies aliases;
   a live read-only check also confirmed both aliases address the same physical
   Enrolment database. No LMS writes occur.
7. The canonical plan is persisted in `Created_users.Learning_plan`, mirrored to
   `Learner.learners.learning_plan`, relational module/week/component projections,
   planned hours and legacy title projections. If the permanent profile does not
   yet exist, a linked onboarding-status profile is created atomically, without
   activating the learner or bypassing document prerequisites. An unlinked profile
   with the same UUID/email blocks approval for controlled reconciliation.
8. Immutable report `source_versions.planApplication` records the exact applied
   plan, hash, report version/revision, assessor, timestamp, assigned hours and
   guest-delivery reservations. The assessment marker references that report.
   Duplicate identical finalisation requests return the existing result.
9. Profile and Training Plan readers use the saved assignments and exact pinned
   revisions, including cross-cohort delivery identities. Subsequent catalogue
   revisions and schedule changes do not silently change the approved snapshot.
   The original standard baseline remains frozen in report evidence.

There is no new table or migration. Missing/zero values and the existing monetary
calculations remain distinct. Full exclusions and alternative delivery-hour
differences remain separate. Operational plan amendments and direct edits are
blocked until an explicit controlled reconciliation workflow is provided; old
reports are never automatically applied.

### Capacity and remaining limitations

The existing cohort pools and group locks serialize home and guest allocations.
Guest reservations reference immutable applied reports, avoiding another official
plan store. Capacity checks count verified home members plus distinct guests for
the actual delivery. Home admissions and capacity changes also account for the
largest delivery guest load. Withdrawal releases guest reservations while retaining
the historical plan. This is conservative when a home member has an RPL exclusion.

The two-connection race fixture passed on file-backed SQLite: one available guest
seat produced one approved report/plan/reservation and one capacity rejection.
PostgreSQL row-lock concurrency has **not** been rehearsed with writes in this
phase. That remains a rollout verification requirement. The reservation lookup
currently reads approved assessment/report JSON and should be measured at scale.

The subsequently approved alternative-delivery rule below replaces the initial
curriculum-equality restriction. No shared learner was assigned an alternative
during verification. Partial reductions retain the pinned source
week/component evidence; they do not invent a distribution of reduced hours
across individual activities. Downstream activity apportionment requires a
separate agreed rule where needed.

### Verification and review artifacts

The focused backend regression run passed 189 tests, covering report application,
allocation, Wizard Finish, RPL evidence/calculations, AI/CV validation, PDF rendering,
Your Modules and proposals. Separate document-reader tests passed 55 tests and
signature/workflow suites passed 20 tests. Frontend targeted suites passed 132
tests. Contracts/ILR: 84 passed, seven failures and two errors; the same nine issues
reproduced against the unchanged HEAD archive using identical dependencies and
test settings. They were not repaired as unrelated work.

The real report view for learner 1601 returned 200 within explicit PostgreSQL
READ ONLY transactions. The source fingerprint was unchanged and the development
proposal fallback was absent. The backend health endpoint returned 200; the
frontend runs on port 3001 and proxies to backend port 8000. No shared finalisation,
autosave or synthetic learner creation was performed.

Actual frontend screenshots use backend-produced isolated fixture board responses,
not a saved change to the shared learner. The fixture runs real finalisation,
canonical writes and profile/document readers before exporting the responses:

* `.cache/approved-plan-review/pending-modules.png` — no official assignments.
* `.cache/approved-plan-review/standard-modules.png` — three modules, 358 hours.
* `.cache/approved-plan-review/adjusted-modules.png` — two modules, 248.01 hours.

The numerical examples use synthetic catalogue records and are not hardcoded into
application logic. Browser requests that could mutate shared data were blocked.
Live API checks and isolated persistence tests complement these fixture screenshots;
an authenticated shared-data finalisation was intentionally not attempted.

Reproduce backend checks with the existing virtual environment:

```powershell
backend\.venv\Scripts\python.exe backend/manage.py test programme_suitability.test_approved_plan programme_suitability.test_allocation_service programme_suitability.test_wizard_finish programme_suitability.test_rpl_review programme_suitability.test_rpl_report programme_suitability.test_server_pdf programme_suitability.test_cv_extraction programme_suitability.test_your_modules programme_suitability.test_your_modules_proposal --settings=programme_suitability.test_settings --noinput
backend\.venv\Scripts\python.exe backend/programme_suitability/approved_plan_concurrency_fixture.py
backend\.venv\Scripts\python.exe backend/manage.py makemigrations --check --dry-run --settings=programme_suitability.test_settings
```

Frontend checks (from `frontend`):

```powershell
npm.cmd test -- src/pages/users/suitability-rpl src/features/programme-suitability/__tests__/yourModules.test.tsx src/pages/users/__tests__/boardPage.test.tsx src/pages/users/wizard/__tests__/finishModuleAssignment.test.tsx --maxWorkers=2
npx.cmd tsc -p tsconfig.app.json --noEmit
```

### Files changed for operational plan application

In addition to the preserved runtime-fix files listed above:

* `backend/programme_suitability/approved_plan.py` — lifecycle, atomic application,
  report audit, guest capacity and protected edit checks (new).
* `backend/programme_suitability/allocation_service.py`, `wizard_finish.py`,
  `your_modules.py`, `rpl_review.py` — deferred assignment, placement/capacity and
  authoritative baseline integration.
* `backend/learner_api/active_users.py`, `catalogue_training_plan.py`,
  `learning_plan.py`, `mappers.py`, `module_shift.py`, `training_plan_activities.py`,
  `views.py` and `backend/enrolment_api/document_templates/learner_sources.py` —
  canonical projections, pinned readers, status and edit protection.
* `backend/programme_suitability/test_approved_plan.py`,
  `approved_plan_concurrency_fixture.py` (new), `test_allocation_service.py`,
  `test_wizard_finish.py`, `test_runner.py` — isolated regression coverage.
* `frontend/src/features/programme-suitability/modules/ApprovedPlanModules.tsx`
  (new), `your-modules/model.ts`, `__tests__/yourModules.test.tsx` — approval display.
* `frontend/src/pages/users/BoardPage.tsx`, `types.ts`, `__tests__/boardPage.test.tsx`,
  `wizard/steps/YourModules.tsx`, `frontend/src/api/trainingPlan.ts` — profile and
  wizard integration. Existing report UI files handle finalise confirmation and
  refresh the parent profile after success.

All work remains uncommitted on `rpl-analysis-fix-modules`; no shared migration or
shared learner write was performed. Existing environment files are unchanged.

## Alternative cohort curricula — approved clarification, 4 December 2026

Different cohorts may have different module IDs, revisions, KSB mappings, content,
hours and durations for the same academic requirement. Finalisation now reuses
the existing Your Modules `required_module` binding, including its unambiguous
candidate matching, instead of requiring `equivalence == verified` and identical
curriculum signatures. The existing resolver is unchanged: ambiguous/unresolved
matches cannot be applied, and the candidate must belong to the same programme.
No permanent equivalence record or separate approval interface is introduced.
Finalise report approves only the selected delivery in this report/plan.

The existing Your Modules `options` validator also checks the selected sequence
against fixed modules, current eligibility, programme/home window and two-calendar-
month overlap. Non-excluded requirements remain assigned. Exact delivery IDs,
revision IDs, dates, duration and source week/component identities are retained.
All capacity, locking, stale-evidence, historical-plan, idempotency and transaction
checks remain in place. Financial calculations are unchanged.

Read-only inspection of learner 1601 confirmed the actual catalogue baseline is
138.00 + 109.99 + 110.01 = 358.00 hours. Your Modules already matches October 2026
MarTech (98.26 hours, 10 June–15 September 2027, 14 weeks) to the home requirement.
The separate module and revision IDs are retained rather than aliased or rewritten.

An isolated persistence regression now finalises a submitted proposal with these
values and differing content/KSBs/module IDs/revisions/durations. It verifies:

* Social Media is excluded for 109.99 hours of approved RPL.
* Remaining standard hours are 248.01; alternative delivery difference is -11.75.
* Official assigned hours are 236.26 in both canonical stores and profile readers.
* Suggested and confirmed discount remain £1,566.90; EPA remains £900.
* The home placement remains February 2027 / G1.
* The actual alternative's content, KSBs and components are retrieved through the
  pinned Training Plan reader. Relational projections contain two modules.
* Duplicate finalisation does not add another reservation or assignment.
* Closed groups and invalid chronological sequences still roll back finalisation.

The generated PDF labels applied deliveries as approved by Finalise instead of
showing the discovery-time equivalence flag as an unresolved approval. Historical
report/PDF paths without an applied plan keep their existing rendering. The report
proposal summary describes alternatives as alternative cohort curriculum.

Verification: 192 focused backend tests passed; 30 application/PDF tests passed
after the PDF-label change. All 132 frontend tests passed on the complete rerun.
One pre-existing timeline test intermittently observed its mock's initial empty
proposal on the first run; it passed independently and in the full rerun without
changing that test. The isolated two-connection SQLite race now uses the different-
curriculum MarTech alternative: one approved 236.26-hour plan, one full rejection,
one reservation. No local PostgreSQL process, listener or retained test-cluster
configuration was available; PostgreSQL row-lock verification remains outstanding.

Review artifacts (synthetic persisted fixtures on the existing frontend, no shared
learner mutation):

* `.cache/approved-plan-review/cross-cohort-modules.png`
* `.cache/approved-plan-review/cross-cohort-modules-panel.png`
* `.cache/approved-plan-review/cross-cohort-evidence.json`

Files changed for this clarification: `approved_plan.py`, `test_approved_plan.py`,
`approved_plan_concurrency_fixture.py`, `server_pdf.py`, `RplPlanReview.tsx`,
`RplPlanReview.test.tsx`, `boardPage.test.tsx`, and this document. The original local
work was backed up in `.cache/before-alternative-delivery-approval` before edits.

## Legacy plan reconciliation and real PDF transport — 4 December 2026

Read-only diagnosis of learner 1601 found finalised report 6, revision 14, with
109.99 approved RPL hours and 248.01 remaining standard hours. It has no
`planApplication` audit or `trainingPlanApproval` marker. Its canonical plan still
contains legacy `programme_suitability_fixed` assignments totalling 346.75 hours;
the linked profile has no plan or relational module rows. The Users board is
correctly displaying that persisted legacy plan, not a cached response. The
historical-plan guard skipped operational application during report finalisation.

The new controlled reconciliation service is deliberately separate from
re-finalisation. Its management command defaults to a read-only preview:

```powershell
backend\.venv\Scripts\python.exe backend/manage.py reconcile_assessor_plan --report-id 6
```

Application requires an active administrator ID, the reviewed preview hash, an
explicit reason and `--apply`. It locks the learner, assessment, profile and
report, repeats the safety checks, and reuses the existing atomic plan application
and capacity validation. It preserves the finalised report row, issued artifacts
and signatures. The existing assessment audit stores the prior canonical/profile
plans, actor, time, reason, report snapshot identity and application details.
Exact retries do not duplicate assignments or reservations. No new migration,
table, approval bypass or automatic legacy backfill is introduced.

Only demonstrably automatic, unchanged, pre-delivery legacy assignments can pass.
Unknown or active delivery, existing relational assignments/progress, unavailable
progress/document stores, an existing approved operational plan, stale curriculum,
conflicting mirrors, or existing Training Plan documents block replacement.
Missing onboarding submission or verified allocation also blocks it. A finalised
apprenticeship report now explicitly says when its plan has not been applied;
commercial report workflows are unchanged.

**1601 remains blocked and unchanged.** Onboarding submission and an assigned
allocation ledger entry are absent. The expected learner progress table is not
available. Source Training Plan `460da9a7-651f-464c-a6d8-39d9631d46ee` is active
and apprentice-signed, with employer/provider signatures outstanding; it was
issued as `253f8a3d-673d-4757-b553-ec5f37654b1e`. This existing agreement needs a
controlled amendment/supersession decision and verified placement/progress before
any shared-data reconciliation. Its signature is not proof that the newer RPL
assessment was applied. No existing document is rewritten by this correction.

The isolated legacy-shaped fixture reconciles to Marketing Impact and Planning
138 + home MarTech 110.01 = 248.01 hours. Both canonical JSON fields, the profile,
relational module rows, Users board plan serializer and Training Plan reader
agree. Rollback, retries, missing prerequisites, progress, manual edits and prior
approved plans are covered. The 1601-shaped unsafe fixture remains blocked.

### PDF diagnosis and verification

The authenticated browser received HTTP 204 with no Content-Type and zero bytes
while Django logged a successful PDF response. Direct HTTP returned HTTP 200,
`application/pdf`, valid `%PDF-1.4` bytes. The same browser-only behaviour also
affected a separate existing PDF URL, including with browser proxy use disabled.
The responsible local interception component has not been identified; the
evidence does not indicate an authentication, report renderer or incorrect Vite
target problem.

The preview endpoint now negotiates a JSON envelope containing the **same** PDF
bytes, byte length and SHA-256. The frontend verifies the envelope, length, hash,
PDF signature and EOF marker before creating its PDF Blob. Binary clients retain
the existing binary response. Issued previews use the exact immutable artifact,
not regenerated content. Requests bind to the displayed report ID/version/revision
and issued-document ID where present; changed identities return 409. Signature
consent is enabled only after successful exact-PDF preview, never on a failed
request or blocked popup. Historical artifacts and links remain intact.

Real learner 1601 preview was verified through the authenticated application:
HTTP 200 JSON, 803,601 decoded PDF bytes, valid checksum and no preview error.
Draft Preview PDF and Download draft were then exercised through frontend 3001
and the real Django endpoint/renderer on backend 8000 against an isolated
in-memory database. Session and CSRF validation were used; no browser response
interception supplied the PDFs. Both standard and adjusted PDFs opened in Edge's
PDF viewer and downloaded successfully. Screenshots and downloaded PDFs retain
hours, £ and %, the financial breakdown, narratives and signature sections.
The normal backend was restored with its original settings on port 8000.

The approval-state investigation also found that Decimal reductions persisted as
`100.00` could compare unequal to frontend numeric `100` when compared as text.
Comparisons now use Decimal values. Semantically unchanged resaves keep approval;
actual outcome/hour/delivery changes still invalidate it. No human approval is
manufactured. Report 6 already has its human RPL approval recorded.

### Verification and limitations

* Focused backend: 167 passing allocation/report/Your Modules/AI/PDF tests;
  4 additional reconciliation tests and 13 RPL signature tests pass. The final
  PDF identity guard has a separate regression test covering changed report and
  issued-document identities.
* Focused frontend: 34 passing report, financial review, PDF transport and consent
  tests. TypeScript and migration consistency checks pass; no migration required.
* Broader frontend: 538 passing, 32 failing. All 32 failures were reproduced by
  exact test name and first-line error against unchanged HEAD
  `cc8f82ccb98f2c32c719303770ff547aa0da8b34`, using the same dependencies. They
  concern existing radar/step test fixtures and mocks, including missing mocked
  `request`; no new failing cases were introduced.
* Broader document suites: 68 cases include 20 errors from absent SQLite
  `enrolment.Organisations`; the same cases fail at HEAD. Initial/pending signing
  suites have 3 failures and 5 errors involving unavailable SQLite `to_regclass`,
  also reproduced at HEAD. These legacy fixture failures were not hidden or fixed
  by changing unrelated application logic.
* PostgreSQL transaction/row-lock rehearsal remains outstanding. SQLite proves
  transactional rollback and persistence here, not PostgreSQL concurrency.
* The report/plan discrepancy for shared learner 1601 is diagnosed but not
  reconciled. The existing signed Training Plan and missing prerequisites require
  controlled review before any shared-data change.

Local review files (ignored, not implementation files):
`.cache/learner-1601-finalised-preview.pdf`,
`.cache/standard-real-http-download.pdf`,
`.cache/adjusted-real-http-download.pdf`,
`.cache/live-report-after-preview.png`,
`.cache/adjusted-real-http-pdf-viewer.png`, and
`.cache/reconciled-24801-modules.png`.

Files changed for this correction (earlier uncommitted work is preserved):

* `backend/programme_suitability/approved_plan.py`
* `backend/programme_suitability/rpl_report.py`
* `backend/programme_suitability/management/commands/reconcile_assessor_plan.py`
* `backend/programme_suitability/test_plan_reconciliation.py`
* `backend/programme_suitability/test_pdf_transport.py`
* `backend/programme_suitability/test_rpl_review.py`
* `frontend/src/api/suitabilityRplReport.ts`
* `frontend/src/api/suitabilityRplReport.pdf.test.ts`
* `frontend/src/pages/users/suitability-rpl/SuitabilityRplReportTab.tsx`
* `frontend/src/pages/users/suitability-rpl/SuitabilityRplReportTab.signing.test.tsx`
* `frontend/src/pages/users/suitability-rpl/RplPlanReview.tsx`
* `frontend/src/pages/users/suitability-rpl/RplPlanReview.test.tsx`
* `docs/rpl-assessment-review.md`

Final verification confirmed the shared learner's canonical fields, profile plan,
relational assignment count and report 6 evidence/revision/approval timestamp
are unchanged. Standard frontend/backend health endpoints both return HTTP 200.
## Official Learning Plan readers and new Training Plan captures

New Training Plan documents use the canonical saved assignment list only:
`stored_training_plan` reads `Training_plan` when it contains a list (including
an intentional empty list), otherwise `Learning_plan`. No columns are removed
or backfilled. The Users board's raw plan and approved profile view now use
that same reader. Learners awaiting their first assessor-approved plan show no
official assignments, including between Suitability confirmation and Finish.

Training Plan capture continues using the existing curriculum/activity builder,
with the approved delivery and pinned revision identities, saved dates and
module hours. It cannot add group/Aptem presets or substitute a replacement
offering. Historical deleted offerings require explicit reconciliation before
a new document can include a replacement; existing documents remain frozen.

New captures retain the approval hash in their existing JSON evidence. Official
issuance and revision finalisation reject pending approval or a stale/missing
approved-plan capture, including custom drafts. Recapture a new draft rather
than silently rewriting an older reviewed draft. Signed artifacts and their
signature/version history are not updated. Legacy display inheritance outside
the approved-plan path is retained; it does not populate new Training Plans.

## Final delivery verification (4 December 2026)

Programme Suitability now reuses the Your Modules confirmed-programme and saved
cohort resolver. Its informational table contains only home-cohort deliveries,
in schedule order, using pinned revision names and durations. Missing or
unverified cohort curricula return an explicit error instead of programme-wide
templates or LMS fallback offerings. This read creates no module assignments.
The authenticated local browser returned exactly the three Feb 2027 Marketing
Executive modules (20, 14 and 15 weeks), matching Your Modules' home deliveries.

The final branch includes main `033334046a775b3bf25c45bfa0d6b51029b7b772`.
Verification results:

* Backend: 271 passing core tests plus 30 passing document/reconciliation tests.
* Twelve RPL authenticated HTTP tests fail during fixture setup because SQLite
  lacks `enrolment.Wizard_Cv_Job.id`. All twelve test names and exceptions were
  reproduced against the unchanged main commit above with the same dependencies
  and test settings. These unrelated fixture failures remain unresolved.
* Frontend: 231 passing focused tests covering modules, report review, PDF
  transport, profile display, login and admin routing.
* TypeScript, migration consistency and Git whitespace checks pass. No migration
  is required by this delivery.
* The repeatable `approved_plan_concurrency_fixture.py` test passed with two
  isolated SQLite connections: one approved plan, one full-capacity rejection,
  one guest seat and 236.26 assigned hours. PostgreSQL row-lock verification
  remains outstanding; this fixture does not establish PostgreSQL concurrency.

Recovery archives, exported baseline code, logs, screenshots, local databases
and actual environment files remain local and are excluded from the commit.
No shared learner records or issued documents were changed during delivery.
