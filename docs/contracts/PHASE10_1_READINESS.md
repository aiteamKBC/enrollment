# Phase 10.1 — Contract of Services readiness review

Reviewed 1 December 2026 on branch `contract`. This is a handoff for approval, not a release authorization. All database writes and browser journeys in this review targeted the marked local PostgreSQL instance `127.0.0.1:55477/contract_phase7_isolated`. No shared database schema, connection string, backfill, real email delivery, live BKSB attempt, commit, push, merge, or deployment was changed.

## Decision and scope

**Not ready for production activation.** The original Terms remain incomplete and unapproved; three of four supported programmes have no matching local Catalogue data for a full source-data demonstration; and the broad Document Templates suite remains red. The focused contract and BKSB suites, isolated PostgreSQL integrations, normal Admin Portal and Learner Profile browser checks, and a fictional full signing journey pass. The normal learner wizard correctly refuses direct access to Contract of Services until preceding onboarding steps are complete.

## Final packaging update (1 December 2026)

The production build now excludes the two local PDF fixtures and the dedicated fixture routes/chunks. The PDFs are retained under ignored `frontend/dev-fixtures/` and served only by Vite's development server. The production build contains no known fixed OTP, preview token, fictional contract names or fixture PDF. The normal frontend and backend contract flags remain opt-in and OFF by default. `npm run build`, `npm run type-check`, focused frontend contracts/wizard tests (46/46), and focused Django contracts/BKSB tests (133/133) passed after the packaging changes. The nine ESLint warnings are the same nine on unchanged HEAD. A later full frontend run after the selector fixes had 95 failures, 1,854 passes and 10 uncaught errors; its two current-only timeouts passed together when targeted (33/33). The Document Templates comparison using the same repaired harness found 69 current failures and one error versus 83 failures and 11 errors on unchanged HEAD; the current failing test set was a strict subset of baseline. These broad suites remain release quality-gate issues and should not be described as green.

No shared database schema, connection string, real backfill, legal approval, live rollout, email delivery or deployment changed during packaging. The generated artifact inspection applies to `frontend/out/`; test-only Python modules and local settings must be kept out of any separately assembled backend deployment package.

This review did not add product features. It corrected two stale frontend test selectors, a stale Phase 7 integration assertion, three isolated Document Templates fixture prerequisites, and browser smoke selectors. It added a fail-closed guard against issuing a fictional legal template in a standard environment and removed one exact, confirmed fictional QA section with two fields from the isolated canonical working draft. That draft changed from revision 18 to 19 through the existing optimistic save path. Published versions, issued documents and signatures were untouched.

## Functional verification

| Area | Evidence and result | Limit |
| --- | --- | --- |
| Central Contracts and sidebar | Normal `/users/contracts` browser login, All Contracts search/status filter, detail and Builder **passed** against real local HTTP/PostgreSQL. [Contracts screenshot](screenshots/simplified-admin-contracts-normal.png), [detail screenshot](screenshots/simplified-admin-detail-normal.png). | Fictional local data. |
| Dynamic Builder | Contract-focused backend/frontend tests passed; normal browser Builder and live PDF canvas loaded. Draft label/options/custom field/order/visibility/version isolation are covered by contract tests and prior [populated Builder screenshot](screenshots/dynamic-builder-populated.png), [form preview](screenshots/dynamic-builder-employer-form.png), [PDF preview](screenshots/dynamic-builder-pdf-preview.png). | Do not replay scripts that add fictional questions to the canonical draft. The QA fields were removed in this review. |
| Programme Structure | Catalogue migrations 0013–0019 are installed in the isolated database. The resolver and PDF tests pass. All supported codes (`PCP_L6`, `MM_L6`, `ME_L4`, `APM_L4`) appear in published wizard layout 4. `ME_L4` has a matching active Catalogue programme and cohort: £12,500, 1 February 2027 to 31 October 2028, 21 months including 3 months EPA. | The other three codes have no matching local Catalogue record; their price/cohort resolution cannot be demonstrated with real local source rows. Do not invent values. |
| Funding | Levy, Non-Levy and Levy Transfer selection, protected option codes, editable descriptions and PDF mapping are covered by focused tests and [funding Builder screenshot](screenshots/programme-funding-builder-options.png). | No live employer levy transfer was exercised. |
| Employer invitation, OTP, corrections, autosave | Phase 7 PostgreSQL integration **passed**: one-time invitation/OTP, read-only prefill, correction review, draft resumption and legal replacement. Contract frontend tests also passed. | Test OTP exists only in isolated settings; no real email was sent. |
| Employer and KBC signatures | Phase 8 and 9 PostgreSQL integrations **passed**. A fresh fictional normal-route browser journey completed employer signing, manager provisioning, later provider signing, and separate PDF hashes. BKSB endpoint became available after employer signing while KBC was still pending. | The fixture starts with a synthetic approved test version and prefilled answers; it is not the incomplete original legal version. |
| Immutable PDF/terms | Tests verify issued unsigned hash binding, employer-signed artifact, final signed artifact and pinned template content. The real original draft stays blocked. | No final business PDF can be issued until clauses 17 remainder and 18–20 are supplied and legally approved. |
| Learner onboarding | Contract appears after Policies and before Initial Assessments. The normal browser redirected a new fictional learner from a direct contract URL to Personal Details, with later steps locked. Its contract status was visible through the normal authenticated status route after signing. | The browser fixture did not fill every preceding learner step. Do not treat it as proof that the full learner form can be skipped. |
| Learner Profile Documents | Normal browser **passed**: old contract-tab URL redirects to Documents; Contract of Services is first in Compliance Documents; no standalone tab; system PDF preview; external PDF browser preview/download; ON/OFF override with reasons, restored OFF. [OFF](screenshots/contract-document-profile-off.png), [ON](screenshots/contract-document-profile-on.png), [external PDF preview](screenshots/contract-document-external-preview.png). | Fictional learner 360 and isolated staff account. |
| External uploads and assessment exception | PostgreSQL integrations **passed**: role/file validation, review/approval audit, original artifact immutability, no BKSB/account/signature side effect; default OFF, reason/permission/revision controls, three BKSB endpoints, active/completed attempt protection, historical learner policy. | External approval alone never satisfies the contract gate. |

## Automated test ledger

| Command or suite | Current result | Baseline / classification |
| --- | --- | --- |
| Contract Django suite (`settings_test`) | 78/78 pass | Contract implementation checks. |
| Contracts + BKSB Django | 132/132 pass | Includes the three assessment entry paths. |
| Login API gate | 35/35 pass | Authentication/authorization focused. |
| Wizard layout + entry | 55/55 pass | Onboarding placement focused. |
| Programme Structure, Catalogue, RPL and auth URLs | 51/51 pass with standard `settings_test` URLconf | A first attempt with the narrow suitability URLconf missed `/learner_api/enrollment-csrf/`; test configuration, not a contract regression. |
| Isolated PostgreSQL scripts | Phase 7, 8, 9, override, external documents: all pass | Actual local PostgreSQL and HTTP/binding behavior. |
| Focused frontend contracts/wizard | 46/46 pass; four suspect files targeted separately 20/20 pass | Two contract test selectors were stale after Builder wording changes and were fixed. Two unrelated failures only appeared under full-suite load and passed targeted. |
| Full frontend Vitest before selector fixes | 97 failed, 1,852 passed, 10 uncaught errors, 1,949 tests; 27 failed files | Unchanged HEAD archive: 93 failed, 1,771 passed, 10 uncaught errors, 1,864 tests; 26 failed files. Four current-only failed files: two fixed contract selectors; `documentHeader` timeout and `normalSchedulingTimeline` region query both passed targeted. Three baseline-only Catalogue files did not fail in the current run. The full suite was not rerun after these fixes; do not report it green. |
| TypeScript type-check and production build | Pass | Build had a Vite timing warning only. |
| ESLint `--max-warnings 0` | Fails: 0 errors, 9 warnings | Exact unchanged HEAD archive also fails with the same 9 warnings in unchanged Programme Structure files. Pre-existing quality gate. |
| Document Templates isolated SQLite suite | 232 tests: 69 failures, 1 error | Unchanged HEAD: 222 tests, 25 failures, 78 errors. The local fixture now provides `to_regclass`, Curriculum module columns, and an empty review template table, allowing 10 more tests to run. Remaining failures center on Training Plan's confirmed programme/cohort context and old template count/issuance expectations. Some failures are newly exposed after baseline setup errors; absence of a contract regression is **not proven** for this suite. No shared database was used. |
| `git diff --check` | Pass | No whitespace defects in tracked diff. |

The full frontend run has ten identical uncaught mock errors in both current and baseline (`No "request" export defined on "../api" mock`). A broad mixed Django test command was unsuitable as a gate because its `SimpleTestCase` database and MD5 password settings conflict with other suites; focused suites above use their declared settings. Do not silently classify that broad run as passed.

## Database installation and verification plan — future approval only

1. Identify the exact target connection, owner and database name. Verify a restorable backup and record schema hashes, row counts, current migration history and document/signature artifact hashes. Keep all contract flags OFF.
2. Verify parent tables and permissions: `Created_users`, `Organisations`, `Employers`, `login.Login_accounts`, wizard layout/assignment tables and document-template storage. Do not use the isolated compatibility overlay on a shared target.
3. Review and apply the existing Programme Catalogue migration graph in order through `programme_suitability` 0013–0019, including its 0012 dependency. The isolated target has 0013–0019 applied; 0020–0022 are unrelated and not part of this contract prerequisite. Verify Catalogue programme, cohort, cost, duration, dates, and published `programmeStructure` snapshot alignment before creating new contracts.
4. Review and install `backend/enrolment_api/document_templates/schema.sql` and, where required by the existing document system, its `revision_schema.sql`/`discard_draft_schema.sql` in their documented dependency order. Verify `Document_Template_Versions`, `Drafts`, `Issues`, `Render_History`, and document revision tables before contract DDL.
5. Review and install the additive `backend/enrolment_api/contracts/schema.sql` once. It contains the original nine contract tables, assessment override audit table, and external document/evidence tables, with FKs, unique indexes and immutability triggers. `schema_assessment_override.sql` and `schema_external_documents.sql` are **incremental alternatives** for an older installation; do not blindly apply them after the consolidated schema. The consolidated schema was executed within a transaction and rolled back successfully on the marked local PostgreSQL database.
6. Verify table and constraint existence, trigger behavior, account subject alignment, one active membership/manager assignment per scope, invitation hash uniqueness, immutable issue/template hashes and PDF retrieval. Current isolated inventory: 11 core contract/template tables, 32 FKs, 30 indexes and five noninternal triggers in the audited set. This inventory does not count every later external/override table.
7. Audit existing manager links read-only before any backfill. Final **fictional isolated** audit after the browser fixtures: 197 legacy manager rows, 177 aligned, 20 conflicting, zero duplicate account emails. These totals include test records and do not estimate the shared database. Resolve conflicts individually with staff; do not infer an employer representative or manager from email or a group alone. Only an independently approved, idempotent batch may add verified memberships/assignments, with per-batch before/after checks and legacy access comparison. No backfill ran here.
8. Publish a new wizard layout/version for selected learners only after legal, programme, schema and authorization gates pass. Preserve historical assignments and all pinned/issued versions. Do not promote the isolated fictional template catalogue: it contains synthetic published versions and the real original draft is unapproved.

**Rollback:** Disable new invitations, issuance, signing and onboarding rollout flags first. Revert the application release and new layout assignment for future learners only; preserve active attempts and all issued/signed PDF, signature, audit, uploaded-document and override evidence. Restore a database backup only under a separately reviewed recovery plan that reconciles immutable evidence created after the backup. Do not drop contract tables or delete signed artifacts as an ordinary rollback.

## Production safety and open blockers

- Frontend contracts and signing flags default OFF. Standard backend runtime requires explicit schema/runtime flags; signing/onboarding are separate opt-ins and rollout applies only to explicitly listed learner IDs. Isolated code verifies a localhost host, exact port/database and marker. Its fixed OTP is used only when `CONTRACT_PHASE7_ISOLATED` is true. Fictional Terms versions are now rejected for issuance on a standard database.
- Original legal text remains at draft revision 19, `legalStatus=draft`, complete parts 1–4; remainder of 17.1, further clause 17 subclauses and clauses 18–20 are missing. No legal approval, business issue or signing is possible on this version. The isolated synthetic approved test versions must never be copied to a shared target.
- Only `ME_L4` has complete matching local Catalogue/cohort rows. Add verified Catalogue data for the other supported programmes before claiming all-programme end-to-end source coverage.
- Document Templates and full frontend quality gates remain red as described above. Resolve or explicitly waive their baseline failures before a release. The remaining Document Templates differences need owner review; this review did not alter unrelated product behavior to make old expectations pass.
- The final `frontend/out` build excludes the two fictional PDFs and fixture-page chunks. Local fixtures remain available through the development server only. Recheck the artifact manifest during the eventual release build.
- `.gitignore` correctly excludes the personal-information/signature reference PDF `docs/contracts/reference/Employer Agreement Form (1).pdf`. Review all screenshot/PDF/JSON artifacts for personal information before any later staging. The local-only settings and bootstrap script contain known fictional OTP and Docker credentials; keep them out of a production package. No real credentials were printed in this report.

## Working tree and proposed review set

The original review found 31 tracked modified files and a large number of untracked implementation, test and local artifacts. The inventory was historical; use `git diff --cached --name-status` and `git status --short -uall` for the final reviewed commit. `docs/contracts/PHASE10_FILES.md` and `PHASE10_1_FILE_MANIFEST.md` are stale snapshots and are excluded from release staging.

**Reviewed source set:** tracked routing/auth/BKSB/onboarding/sidebar/profile changes; `backend/enrolment_api/contracts/` implementation, SQL and tests; `frontend/src/features/contracts/`, API and wizard integration; the document-template test-fixture corrections; and this report plus non-sensitive legal source documentation. The original legal text Markdown remains incomplete and unapproved in the application.

**Exclude from a production commit/package:** `docs/contracts/reference/*.pdf`, generated `docs/contracts/preview/**` and `docs/contracts/screenshots/**` except any explicitly reviewed design reference, `frontend/public/contract-phase8-*.pdf`, local `frontend/out/**`, `.cache/**`, demo settings (`settings_contract_phase7/9/10.py`), local bootstrap/seed/fixture scripts and any generated login/OTP output. Preserve isolated test utilities in a separate reviewed test-only change if needed; never distribute their hardcoded credentials or synthetic legal data as production configuration.

## Local review commands

First verify the existing Docker container is the marked isolated instance: `powershell -File tools/bootstrap_contract_phase7.ps1` only accepts an existing container with the expected marker. Do not run it against another database. The current local session already has that container and servers running.

Backend, from `D:\Enrolment\enrollment` in one PowerShell terminal:

```powershell
$env:FRONTEND_URL='http://localhost:3001'
.\backend\.venv\Scripts\python.exe backend\manage.py runserver 127.0.0.1:8000 --settings=enrollment_service.settings_contract_phase10 --noreload
```

Frontend, from `D:\Enrolment\enrollment` in another terminal:

```powershell
$env:VITE_API_TARGET='http://127.0.0.1:8000'
$env:VITE_CONTRACTS_ENABLED='1'
$env:VITE_CONTRACT_SIGNING_ENABLED='1'
Remove-Item Env:VITE_CONTRACT_PREVIEW -ErrorAction SilentlyContinue
npm --prefix frontend run dev -- --host localhost --port 3001 --strictPort
```

Open `http://localhost:3001/login`, `http://localhost:3001/users/contracts`, `http://localhost:3001/users/programme-structure`, and the fictional learner profile at `http://localhost:3001/users/360?tab=documents&document=contract-of-services`. The backend is `http://127.0.0.1:8000`; local PostgreSQL is `127.0.0.1:55477`. A new fictional account can be created only with the marked isolated seed script; keep its printed password private. Do not use a production or shared connection string with these local settings.

## Recommended pull request description — draft, do not submit

**Title:** Integrate versioned Contract of Services into onboarding and Admin Portal

**Summary:** Add the existing Contract of Services lifecycle to the normal learner wizard, Admin Contracts/Builder, Learner Profile Documents, Programme Structure prefill, secure employer invitation and OTP, corrections/autosave, immutable issue/signature PDFs, Line Manager provisioning, BKSB prerequisite and audited individual assessment exception. Keep the original incomplete legal draft unapproved and all standard-environment flags OFF.

**Verification:** Link this report. Focused contract/BKSB/auth/wizard/programme tests and five isolated PostgreSQL integrations pass; normal Admin/Profile browser checks and fictional employer/provider signing browser journey pass. Type-check/build pass. Full frontend and Document Templates suites retain the documented baseline and newly exposed failures; ESLint has nine unchanged warnings.

**Deployment:** Additive schema and migration plan above; no shared installation or backfill in this PR. Legal completion/approval, Catalogue data, artifact hygiene and quality-gate disposition are prerequisites for activation. Roll back by disabling rollout/issuance flags and reverting code/layout assignments while preserving immutable evidence.

## Approval boundary

The subsequent packaging task explicitly authorized a verified commit and push to `origin/contract` for manual Pull Request creation. Shared schema, backfills, legal publication, real email, live BKSB, merge and deployment still require separate authorization.
