# Contract of Services — Phase 10 handoff

Status: **local implementation and isolated verification complete; production release blocked**. This work remains on branch `contract`. No shared database, live email, live BKSB, live learner rollout, commit, push or deployment was used.

## Architecture and lifecycle

The Contract of Services is a versioned, organisation-linked agreement with one or more learner and programme scopes. Prefill snapshots freeze the sources shown to the employer. The Employer Representative remains an organisation contact; a representative-only contact receives no Login Account. An approved template version is bound to the contract at issuance, and the unsigned issued PDF and SHA-256 cannot be replaced. Employer and provider signatures each bind to that issue and hash. A separately persisted employer-signed PDF records the interim state; a different final PDF is produced only after provider countersignature. Original issued pages remain unchanged within both artifacts.

The lifecycle is `draft → invited → ready_to_issue → awaiting_employer_signature → awaiting_provider_signature → completed`, with correction, cancellation and supersession branches. `awaiting_provider_signature` means **the onboarding contract requirement is satisfied** when all evidence and Line Manager provisioning checks pass. `completed` means **fully executed** after the provider signs. The Admin Contracts interface continues to show the former as awaiting provider signature. The learner can enter Initial Assessment while provider signing or manager account activation is pending. The exact central decision is in `backend/enrolment_api/contracts/prerequisite.py`; the guard is called from the three BKSB status, launch and account endpoints in `backend/enrolment_api/bksb.py`.

Draft saves write contract answers and progress to PostgreSQL with revision compare-and-swap. Text and unfinished correction request text use a roughly one-second debounce; selection and navigation flush immediately. Save & Exit flushes and ends the verified session. The server accepts incomplete drafts, rejects direct edits to populated master-data fields, and rejects all draft changes after issue. A stale revision returns 409 and requires an explicit reload. Transient network failures show retry and unsaved status; `beforeunload` warns while edits are pending. Returning on another device uses a fresh email code for the same invitation ID. A consumed link token is never reused. Draft saves neither change master data nor create accounts, issue documents or sign.

The provider signs later against the original issue. The employer-signed artifact remains stored and retrievable after final execution; the final artifact is separate. The learner PDF route returns the employer-signed artifact while provider signature is pending, then the final PDF. The frontend sends `Accept: application/octet-stream` for the authenticated in-page fetch and validates `%PDF-` before constructing a PDF Blob. Normal direct document URLs still return `application/pdf`. This resolves a local headless-browser response interception that returned an empty 204 for inline PDFs.

## Database architecture and installation review

The proposed additive contract DDL is `backend/enrolment_api/contracts/schema.sql`. Its nine new tables are `Contract_of_services`, `Contract_scopes`, `Employer_organisation_memberships`, `Learner_line_manager_assignments`, `Contract_invitations`, `Contract_corrections`, `Contract_signatures`, `Contract_onboarding_requirements`, and `Contract_events`. Existing `Document_Template_Versions`, `Document_Template_Issues`, and `Document_Template_Render_History` hold versioned legal content, the immutable issued artifact and render history; existing `Organisations`, `Employers`, `Created_users`, and `Login_accounts` remain parent records. No new representative account table or duplicate representative contact is introduced. The current code uses the existing `Employers`/`Login_accounts` relationship only when that person is nominated as Line Manager.

Foreign keys prevent detached contract scopes, organisation memberships, assignments, signatures and issue records. Partial unique indexes limit one active manager assignment per learner and one active membership per employer/organisation. Check constraints cover statuses, JSON shape, revisions, accepted authority and correction reasons. Triggers reject signature/event mutation and changes to issued contract answers or binding fields. The isolated catalog audit counted 11 relevant tables, 32 foreign keys, 30 indexes and five non-internal triggers across contract and document-issue evidence tables. These counts include existing document-template objects and should be checked again against the intended target before installation.

Installation order for a **future separately approved** release: back up and verify the target; verify existing learner, organisation, employer and login tables; review current `backend/enrolment_api/document_templates/schema.sql` against the target; install compatible document-template DDL; review and install the additive contract DDL; run catalog and FK/index/trigger verification; only then run an approved legacy mapping. `tools/bootstrap_contract_phase7.ps1` demonstrates that order with `database/schema.sql`, `database/reference-schema.sql`, the isolated compatibility overlay, document-template schema and contract schema. The compatibility overlay exists solely for the representative local snapshot and must not be applied to a shared database without a fresh review. The reviewed schema SQL was rehearsed inside a rollback-only transaction on the marked isolated database; no schema change remained from that rehearsal.

The legacy Line Manager dry run is `tools/contract_phase10_db_readiness.py`; its machine-readable result is `docs/contracts/preview/phase10-backfill-dry-run.json`. At the time of the final run, 133 **fictional isolated** learners had a legacy manager: 120 aligned, 13 conflicting, zero orphaned, zero ambiguous, and zero duplicate account emails. The 13 conflicts need case-by-case review; no backfill was applied. These counts rose during fictional integration tests and are not estimates for the shared database. A safe future backfill must first snapshot `Created_users.Employer_id`, employer group membership, organisation ID and any active new assignment; classify conflicts; obtain an approved resolution for each; insert verified memberships and assignments idempotently under a transaction; compare counts and access for every affected learner; and retain the original legacy relationship until the portal authorization change is separately approved. Never infer a manager from email alone. Existing manager access continues through its legacy authorization path during this phase.

Post-installation checks should verify table/constraint/index/trigger presence, one active assignment per learner, assignment membership matching learner organisation, assignment employer matching `Created_users.Employer_id`, account subject ID matching the manager, issued issue IDs matching stored SHA-256 and template version, and zero orphaned signatures/render history. The schema and current read-only audit script supply the catalog checks; the remaining data checks require target-specific reviewed SQL. Rollback after a release must disable the contract feature flags, restore the previous onboarding layout for **new** assignments only, stop new issuance and preserve all issued/signed evidence. Restore a database backup only under a separate incident decision that accounts for post-backup contractual evidence; do not delete contract tables or overwrite signed PDFs.

## HTTP inventory

All routes below use `/enrolment_api/contracts/` as prefix. `admin/` lists contracts; `admin/{id}/` reads a contract; `admin/{id}/invitation/`, `corrections/`, `corrections/{correctionId}/`, `manager-review/`, `source-review/` and `resume/` manage invitation, controlled changes and review. `admin/templates/`, `templates/versions/{versionId}/`, `templates/preview/` and `templates/publish/` manage legal versions with a separate approval gate. `admin/{id}/issue/`, `pdf/`, `signatures/` handle issuance and evidence. `provider/{id}/pdf/`, `review/`, `sign/` handle authorised provider countersignature. `external/csrf/`, `invitations/{invitationId}/otp/`, `draft/`, `draft/confirm/`, `draft/corrections/`, `session/`, `pdf/`, `pdf/review/`, `sign/` are the invitation-scoped employer flow. `learner/{kind}/{id}/`, `invitation/`, `pdf/` provide learner-scoped status, invitation initiation and document retrieval. The older `learner/status/` route remains. Initial Assessment is guarded at `/enrolment_api/wizard/{kind}/{id}/initial-assessments/`, `/bksb-account/`, and `/{subject}/launch/`. Exact methods and routes are in `backend/enrolment_api/contracts/urls.py` and `backend/enrolment_api/urls.py`.

## Account provisioning and security review

Only a valid employer signature attempts Line Manager provisioning. It creates or reuses the manager contact and Login Account, verifies organisation membership, creates the learner assignment and updates the legacy manager link in the same database transaction as signature and employer-signed PDF persistence. A provisioning or PDF failure rolls the transaction back. Existing users are never deleted or disabled. Self-nomination is allowed in the manager capacity. Manager activation delivery is a later retryable action and is suppressed in the isolated settings.

Contract endpoints are disabled unless explicit flags are set **and** the connection is the exact marked `127.0.0.1:55477/contract_phase7_isolated` PostgreSQL database. Admin routes enforce staff enrolment access; learner routes check the authenticated learner ID; external routes use a contract-scoped, email-verified, HttpOnly, SameSite=Strict cookie. CSRF protection covers mutations. Invitations store only token hashes, enforce expiry, revocation and request limits; OTP codes are hashed, expire and have attempt limits. A successful OTP rotates the token generation. PDF retrieval and signature review require the relevant verified context; signature submission checks the issue, SHA-256, terms version, acceptance and authority declaration. Database constraints and transactions provide concurrent account/signature protection. Contract events and signatures are insert-only. The backend rechecks the BKSB prerequisite, so UI navigation cannot bypass it.

The fixed OTP, fictional template and suppressed email delivery are restricted to the isolated settings and marked database. This **local-only guard cannot be used as a production rollout configuration**. Before any live release, a separately reviewed production enablement path, production OTP/email delivery, cookie/origin configuration, monitoring, identity review and authorization tests are required. No live access rules were enabled here. API/log review found no invitation token or OTP in normal response bodies or audit event details; local one-time fixture output is intentionally treated as test-only secret material.

## Legal content and PDFs

The available original text in `docs/contracts/reference/Contract Terms - Original Text.md` is imported verbatim into an unapproved version. It still lacks the rest of clause 17 and clauses 18–20. It cannot be published for signing. The five parts, existing available paragraphs, hyperlinks, headings, numbering and acceptance records appear in the unsigned original-text preview. The isolated browser journey instead uses a clearly labelled fictional approved template. The final fictional PDF starts with **FULLY SIGNED AGREEMENT**, contains the exact unsigned issued pages before a separate Final Signature Certificate, and is watermarked **FICTIONAL TEST DOCUMENT — NOT FOR BUSINESS USE** on every page. The employer-signed interim PDF says provider countersignature is pending and is never labelled fully signed.

Artifacts: `docs/contracts/preview/phase8-original-incomplete-unsigned.pdf` and `docs/contracts/preview/phase8-fictional-signed-contract.pdf`. The PDF layout checker verified 15 and 12 A4 pages respectively, 217 available original legal paragraphs in the unsigned preview, page bounds, all five parts, labels, acceptance evidence and signature ordering. The final PDF was regenerated by the isolated Phase 8 integration run. The personal-information reference PDF remains ignored by Git and must not be committed.

## Verification results and limits

| Check | Result |
| --- | --- |
| Contract backend unit tests | 58 passed, zero failures |
| Focused contract/wizard/frontend tests | 78 passed across 9 files |
| Phase 8 isolated PostgreSQL integration | Passed, including concurrent account creation, rollback, manager identity cases, PDF evidence and binary fetch transport |
| Phase 9 isolated PostgreSQL integration | Passed, including direct BKSB denial before signature and access after employer signature while provider and activation remain pending |
| Phase 10 browser journey | Passed with real frontend, HTTP and isolated PostgreSQL: learner login, employer OTP, admin issue, exact PDF review, employer signature, BKSB unlock, pending admin state, provider countersignature, distinct final PDF |
| Draft autosave browser smoke | Passed previously: network retry, browser closure, renewed verification and cross-device answer restoration; see `PHASE9.md` |
| PDF layout and source check | Passed: 15-page original preview, 12-page fictional final, 217 available legal paragraphs |
| TypeScript and production build | Passed |
| Targeted ESLint | Passed with zero warnings |
| Full ESLint | Fails the strict zero-warning gate on the same nine programme-structure warnings present before contract work |
| Full frontend suite | 1,834 passed, 96 failed, 10 run-time errors across 1,930 tests; strict suite remains red |
| Broad backend compatibility suite | 249 tests attempted in current tree; 17 errors and one failure. The isolated unchanged baseline had the same 17 errors and one failure (test settings password hasher, absent management commands, and stale `SimpleNamespace` fixture). |
| Full document-template Django test label on isolated PostgreSQL | Could not start: the inherited `programme_suitability.test_runner.SuitabilityRunner` refuses every non-SQLite database. Overriding it with Django's standard runner created an isolated test database but migration setup failed because the unrelated `Coach` schema is absent. That temporary test database was removed after verifying its exact localhost connection and owner. The Phase 8/9 PostgreSQL integrations did exercise real template issuance, render history, binding and PDF retrieval. The 232 document-template tests are **not** reported as passed. |

An isolated unchanged `HEAD` checkout was used for the baseline comparison, then removed. The earlier full frontend run had 100 failures out of 1,929 tests; unchanged `HEAD` had 95 out of 1,897, with 94 identical failing test names. Five changed wizard expectations were corrected and passed focused tests; one catalog timeout passed focused rerun. The final full run had 96 failures out of 1,930: 1,834 tests passed, 26 files failed, and ten run-time errors were reported. Four wizard-builder cases failed only in the broad run but passed in the focused 78-test run, indicating order, timing or shared-fixture sensitivity; this is not certified as resolved. The baseline itself was red and its failures include environment-related test setup errors. We cannot attribute every final broad failure definitively without a stable baseline rerun under identical worker timing. No unrelated features were changed to suppress them, and these broad failures are not reported as passing.

The local browser journey starts with a prepared fictional learner and contract rather than creating that learner through the Eligibility or admin creation UI. Eligibility, employer portal, profile, RPL and template compatibility were covered by the broader baseline comparison and existing focused integrations, but no live external email/BKSB system was exercised. The isolated database is representative, not a production clone. The 13 legacy relationship conflicts and incomplete original legal text remain unresolved. No destructive migration or actual backfill was tested.

## Local manual review

The running local services are frontend `http://127.0.0.1:5177/` and Django `http://127.0.0.1:8010/`, both using the marked isolated PostgreSQL instance on `127.0.0.1:55477`. The staff account is `phase7-demo-cda74c70@example.test` with the local fictional seed password printed by `tools/seed_contract_phase7_demo_admin.py`. For a fresh fictional learner, invitation and one-time password, run `backend\.venv\Scripts\python.exe tools\prepare_contract_phase10_demo.py` from the repository root; keep its JSON output private. It creates a new local fictional fixture but sends no email. The printed invitation URL opens employer verification, and `http://127.0.0.1:5177/users/contracts` is the Admin Contracts page. The isolated OTP is `123456`. Admin issue and provider signing are explicitly gated to the isolated settings; the prepared fictional template is the only signable legal content.

The normal learner wizard now remains available in full. The isolated database has a published apprenticeship layout with Contract of Services after Policies and before Initial Assessments. The older `phase9Preview=1` test bypass is retained only for isolated automation. For the standard application routes and startup, see `STANDARD_APP_INTEGRATION.md`.

Current examples: learner `261` and contract `a9be4553-ffa0-4599-a11d-d8ac5d7815a0` are an unissued invitation for draft/auto-save review; learner `246` and contract `1f7fb055-0de6-428b-a0d8-153d0feb795d` are awaiting provider signature; learner `247` and contract `39309c8b-48c9-4132-8e1f-0af7c3c17356` are fully executed. Use a newly prepared invitation for fresh link-token review because old tokens are consumed. The local test passwords and URLs are printed when each fixture is created; no real identity is involved.

To restart the preview in separate PowerShell terminals without preparing new data:

```powershell
cd D:\Enrolment\enrollment
$env:DJANGO_SETTINGS_MODULE='enrollment_service.settings_contract_phase10'
$env:CONTRACT_PHASE7_API_ENABLED='1'
$env:CONTRACT_PHASE8_SIGNING_ENABLED='1'
.\backend\.venv\Scripts\python.exe backend\manage.py runserver 127.0.0.1:8010 --noreload
```

```powershell
cd D:\Enrolment\enrollment\frontend
$env:VITE_API_TARGET='http://127.0.0.1:8010'
$env:VITE_CONTRACT_PHASE7='1'
$env:VITE_CONTRACT_PHASE8='1'
$env:VITE_CONTRACT_PREVIEW='1'
.\node_modules\.bin\vite.cmd --host 127.0.0.1 --port 5177 --strictPort
```

Useful repeatable isolated checks: `backend\.venv\Scripts\python.exe tools\contract_phase10_db_readiness.py`, `tools\run_contract_phase8_integration.py`, `tools\run_contract_phase9_integration.py`, and `tools\check_contract_pdf_layout.py`. The browser script is `frontend/scripts/contract-phase10-e2e.mjs`; it requires fresh `PHASE10_*` fixture values and seeded staff credentials. It consumes its invitation token and finishes the case, so it is not a read-only check. No test command above targets the shared database.

## Release and rollback checklist — plan only

1. Review and approve a backup/restore plan; take a verified backup and record table counts and schema hashes.
2. Review additive document-template and contract DDL against the actual target; install under a change window with all contract flags off; verify FK, check, unique indexes and triggers.
3. Audit legacy Line Manager links, resolve all conflicting and orphaned cases, rehearse an idempotent mapping in a fresh isolated copy, and obtain separate approval before a shared backfill.
4. Deploy code with every contract and BKSB gate flag off; run smoke tests for legacy authentication, employer portal, Eligibility, wizard, BKSB and documents.
5. Receive missing original legal clauses, verify their exact wording, obtain legal approval, then approve/publish a complete versioned template. Do not issue under an incomplete version.
6. Publish a new onboarding layout version only after the legal and data gates pass; preserve pinned and historical layouts.
7. Pilot selected new learners with monitored invitations, corrections, signature binding, manager provisioning, BKSB access before provider signature, and later countersignature.
8. Reconcile manager membership, assignment and legacy portal access; monitor duplicate identities, failed activation delivery, PDF hashes, OTP/rate-limit events, revision conflicts and BKSB denials.
9. Expand activation gradually with an explicit cohort policy and incident owner.
10. On incident, disable new invitations/issuance and the new rollout gate, preserve all evidence, retain access to already started assessments, and coordinate any database restore around issued/signed artifacts. Never delete immutable evidence as a routine rollback.

The working-tree file inventory is in `PHASE10_FILES.md`. No shared schema installation, real backfill, legal publication, live signing or deployment has occurred.
