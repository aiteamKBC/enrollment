# RPL assessment review (report-only phase)

This change does not apply report decisions to learner assignments, group seats,
official Training Plans, ILR records or contracts. Submitted learner proposals
remain **Learning Plan Under Review**, including after report finalisation.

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
alternative cards remain lavender. Non-RPL learners receive no new review gate.

PDFs distinguish learner proposals, assessor-recorded decisions, suggestions and
confirmed financial values. Report finalisation is not an allocation operation.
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

Before operational application, separately approve:

* Delivery capacity/attendance rules while retaining the home-group seat.
* Academic equivalence and partial-reduction distribution across activities.
* Transactional application, historical plans and all profile/relational mirrors.
* Document reissue/signature requirements and handling of changed source data.
* Applicable funding-year rules, eligible training costs, negotiated-price
  evidence, employer agreement, EPA treatment and ILR financial mappings.

The financial formula is an internal suggestion, not funding-compliance approval.
Existing legacy report snapshots must be explicitly refreshed or amended before
using the new catalogue assessment controls.

## Verification record (3 December 2026)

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

## Simplified assessor UI and temporary development preview

The compact proposal summary appears inside RPL assessment, immediately before
the two outcome options. Fixed modules, potential exclusions and selected
deliveries/cohorts/dates are advisory. The normal module controls are checkboxes;
there are no partial-hour, delivery-selection or per-module evidence editors.
Existing saved decisions remain intact until explicitly changed. Changed module
selections clear financial confirmation, narrative approval and previously
assessed delivery choices. Differences from the learner's exclusions are shown.
Delivery preferences are not automatically accepted or operationally applied.
Legacy report evidence remains compatible and is not silently refreshed.

The optional GET-only `proposalPreview` response is separate from `evidence` and
the report's `sourceSnapshot`. Submitted `Assessment.review.yourModulesProposal`
takes priority. Only when both Django `DEBUG` and the explicit
`RPL_DEVELOPMENT_PROPOSAL_PREVIEW_ENABLED=true` environment flag are enabled may
the existing Your Modules resolver, screening and validator expose a saved
`ExtendedIlr.wizard_draft.yourModulesProposal`. It is labelled **Draft proposal —
not submitted**. Stale/invalid drafts produce a review message, not accepted
evidence. Finalised reports do not receive live previews.

The flag defaults to false, including in development. For a temporary local
PowerShell session, before the existing backend startup command:

```powershell
$env:RPL_DEVELOPMENT_PROPOSAL_PREVIEW_ENABLED = 'true'
```

Remove that environment override and restart to disable it. No `.env` edit is
needed. The preview helper, GET response field and flag are deliberately isolated
for eventual removal. Production rejects fallback even if the flag is mistakenly
enabled while `DEBUG` is false. The fallback never enters persistence, AI inputs,
PDFs or signatures; it cannot provide formally submitted evidence for issuance.
An assessor may still independently assess a learner without a submitted plan.

Verification used learner 1601's actual response under PostgreSQL read-only
transactions. The browser exercised the real `/users/1601?tab=suitability-rpl`
route on port 3001 with an intercepted test identity and the real read-only
response. Calculation interactions used the production Decimal calculator with
isolated settings. No authenticated live save, Finish, refresh or issue was
performed. Screenshots: `.cache/rpl-simplified-profile-proposal.png`,
`.cache/rpl-simplified-module-reductions.png`,
`.cache/rpl-simplified-financial-suggestion.png`.

Final simplification checks: 186 focused backend tests and 99 focused frontend
tests passed; TypeScript, isolated migration consistency (`No changes detected`)
and `git diff --check` passed. Browser selection/deselection, empty suggestion,
explicit confirmation, override reason and no-RPL checks passed. Both 3001 and
8000 returned HTTP 200. The existing 32 broad-suite frontend failures and 12 older
backend HTTP fixture errors described above were not rerun in this refinement.
The pre-refinement files are preserved in `.cache/rpl-simplify-before/`.

## Final display formatting and Git handover

Training-hour values display an explicit `hours` suffix, including programme
totals and saved partial reductions. Percentages retain `%`; financial values
use `£` in both the UI and newly generated PDFs. Only presentation changes:
stored values, Decimal calculations and existing issued artifacts are unchanged.
The final focused regression checks remained at 186 backend and 99 frontend
tests passing, plus TypeScript, migration consistency and browser checks.
Temporary standalone Your Modules preview HTML, entrypoint and public data
fixture were removed; recovery copies remain outside the tracked source tree.
