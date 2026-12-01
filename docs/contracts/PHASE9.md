# Contract of Services — Phase 9 local review

## Delivered

The learner's existing onboarding wizard now has a Contract of Services step after Policies and before Initial Assessments. It reads the current contract from the isolated backend, creates one prefilled draft when necessary, and shows the organisation, representative, programme, invitation state, expiry, corrections, provider signing state and completed PDF. Learners initiate and track the contract; the verified Employer Representative reviews and signs through the separate invitation flow. A representative receives no Login Account solely for signing.

The central prerequisite is `backend/enrolment_api/contracts/prerequisite.py`. It verifies the active learner/organisation/programme scope, mandatory contract answers and section confirmations, resolved corrections, approved immutable legal issue, the Employer Representative signature bound to the issued SHA-256, the persisted employer-signed PDF, and the nominated manager's verified membership, account and active assignment. Provider countersignature and manager account activation are not prerequisites for Initial Assessment. The contract remains `awaiting_provider_signature` until authorised KBC staff countersign; only then is it fully executed and the final signed PDF generated. The prerequisite is enforced on all three BKSB learner endpoints: assessment status, direct launch and account auto-login. The shared service is disabled unless Phase 7, Phase 8 and Phase 9 flags are on **and** the database is the exact marked localhost PostgreSQL instance.

Requirements are persisted in `Contract_onboarding_requirements`. The explicit `CONTRACT_PHASE9_ROLLOUT_MIN_LEARNER_ID` threshold covers newly allocated learner IDs from Eligibility and ordinary staff creation. Earlier IDs retain their historical layout and have no new requirement. A learner with existing Initial Assessment evidence remains unblocked. A missing requirement row for a covered ID is created under an advisory lock before the gate can pass. A satisfied scope is recorded for audit, but each new assessment request rechecks current evidence. Superseding the contract, changing the employer or programme, losing the active manager assignment, or opening a blocking correction closes access for an assessment not yet started; an assessment already started remains available and its evidence is never changed.

An explicit new isolated wizard layout version contains the step. Existing published rows and pinned assignments were not altered. The local preview records the historical layout version; older unpinned learners resolve to it. A hidden or reordered step has no effect on the backend prerequisite. No manual completion bypass was introduced.

The existing Contracts administration tab on the Learner Profile and the Contracts management pages remain the staff route for invitation history, corrections, provider signing and signed PDF access. The employer portal still authorises a manager through their Login Account subject ID and the learner's legacy `Employer_id`, while Phase 8 provisioning creates the verified organisation membership and manager assignment. Existing legitimate `Employer_id` access remains; a representative-only contact has no portal identity. Before a live rollout, the historical `Employer_id` assignments must be audited against membership and assignment records. Any necessary mapping is a separately reviewed migration; no backfill was run here.

## Phase 8 PDF refinement

New fictional signed PDFs open with a **FULLY SIGNED AGREEMENT** cover, followed by the exact visual pages of the immutable unsigned issue, then a distinctly titled final signature certificate. The original issued artifact and SHA-256 remain separate and unchanged. The original issued signatory/verification headings differ from the final certificate headings. Clause headings keep with their opening paragraph where possible. Every page of the fictional unsigned, signed and incomplete original-text review PDFs carries **FICTIONAL TEST DOCUMENT — NOT FOR BUSINESS USE**. The original source Terms remain incomplete and unapproved, so they cannot be issued or signed.

## Files

Backend: `contracts/prerequisite.py`, `contracts/phase9_api.py`, `contracts/urls.py`, `contracts/pdf.py`, `contracts/test_phase8.py`, `bksb.py`, `wizard_layout.py`, and `settings_contract_phase9.py` under `backend/enrolment_api` or `backend/enrollment_service` as appropriate.

Frontend: `src/api/contractOnboarding.ts`; `src/pages/users/types.ts`, `wizard/WizardContext.tsx`, `wizard/WizardShell.tsx`, `wizard/layout/registry.ts`, `wizard/layout/resolve.ts`, `wizard/layout/StepItems.tsx`, `wizard/steps/ContractOfServices.tsx`, `wizard/__tests__/contractOfServices.test.tsx`, `wizard/__tests__/wizardStepOrder.test.ts`; `src/pages/learner/onboarding/page.tsx`; `src/features/learner-enrolment/EnrolmentVisuals.tsx`; and `src/features/contracts/admin/LearnerContractTab.tsx`.

Tools and artifacts: `tools/run_contract_phase9_integration.py`, `tools/prepare_contract_phase9_demo.py`, `tools/check_contract_pdf_layout.py`, `frontend/scripts/contract-phase9-screenshots.mjs`, `docs/contracts/preview/phase9-demo-config.json`, refreshed PDFs in `docs/contracts/preview/`, and `docs/contracts/screenshots/phase9-contract-*.png`.

## Local preview

The isolated demo currently runs at:

- Learner login: `http://127.0.0.1:5175/login`
- Real integrated step: `http://127.0.0.1:5175/learner/onboarding/contract-of-services?phase9Preview=1`
- Isolated backend: `http://127.0.0.1:8008/`
- Earlier fictional employer preview: `http://127.0.0.1:5173/contract-preview?scenario=phase8-fictional`
- Earlier isolated admin preview: `http://127.0.0.1:5174/contract-admin-preview`

`phase9Preview=1` only skips earlier wizard navigation checks in a Vite development build with `VITE_CONTRACT_PREVIEW=1`; it does not alter contract or BKSB backend checks. Remove the query string to walk the normal learner journey. The learner credentials are printed once by `tools/prepare_contract_phase9_demo.py`; the generated config stores only fictional IDs and a template ID.

To restart the current isolated preview in two PowerShell windows:

```powershell
cd D:\Enrolment\enrollment
.\backend\.venv\Scripts\python.exe backend/manage.py runserver 127.0.0.1:8008 --settings=enrollment_service.settings_contract_phase9
```

```powershell
cd D:\Enrolment\enrollment\frontend
$env:VITE_API_TARGET='http://127.0.0.1:8008'
$env:VITE_CONTRACT_PHASE7='1'
$env:VITE_CONTRACT_PREVIEW='1'
.\node_modules\.bin\vite.cmd --host 127.0.0.1 --port 5175 --strictPort
```

The optional preparation command `\.\backend\.venv\Scripts\python.exe tools/prepare_contract_phase9_demo.py` creates a **new** fictional learner, isolated approved fictional template and one-time password. It publishes the Phase 9 layout in the marked local database only. Do not rerun it merely to restart the servers: each run raises the local learner-ID rollout floor and creates another fictional fixture.

## Verification and screenshots

- Backend contract, BKSB and wizard-layout tests: 159 passed.
- Frontend contract, new wizard and learner navigation tests: 36 passed; TypeScript and targeted ESLint: passed with zero warnings.
- Isolated Phase 7, Phase 8 and Phase 9 PostgreSQL journeys: passed. Phase 9 covers historical and new IDs, repeat draft reads, real invitation issuance and renewal, expiry, cross-learner denial, correction, manager change, supersession, employer signing, Line Manager provisioning, BKSB unlock while provider countersignature and account activation remain pending, later provider signing, separate employer and final signed PDFs, and direct BKSB denial/unlock. Email and BKSB provider calls were not made.
- PDF checker: 15-page original-text preview and 12-page fictional signed contract passed page bounds, complete available legal wording, hyperlink, acceptance, signature and page-label checks. The first signed page and final certificate were visually inspected.
- The real isolated not-sent learner page and six labelled UI state fixtures were captured at desktop size. Not-sent and completed were also captured at mobile size with no horizontal overflow or runtime errors. The six state variants use browser response interception for screenshot coverage only; the product UI uses the backend response.

Screenshots: `docs/contracts/screenshots/phase9-contract-not-sent-desktop.png`, `phase9-contract-awaiting-employer-desktop.png`, `phase9-contract-correction-pending-desktop.png`, `phase9-contract-awaiting-employer-signature-desktop.png`, `phase9-contract-awaiting-provider-signature-desktop.png`, `phase9-contract-completed-desktop.png`, `phase9-contract-expired-desktop.png`, `phase9-contract-not-sent-mobile.png`, and `phase9-contract-completed-mobile.png`.

## Readiness blockers

The original contractual text is still missing the rest of clause 17 and clauses 18–20 and has no legal approval. It remains unapproved. The local test version is labelled fictional and must never be used for business contracts. Shared database schema installation, legal approval, live email delivery, live BKSB validation, live rollout configuration and the manager access audit are separate decisions. No shared database was changed, no existing signed artifact was modified, and no live rollout, commit, push or deployment occurred.

## Employer draft auto-save refinement

The representative draft now saves editable answers and section progress to the contract's existing `draft_answers` and `draft_source` JSON fields in the isolated PostgreSQL database. The progress includes the last visited section, highest section reached and unfinished correction request text. Text and correction text use a one-second debounce; checkboxes, dates, dropdown changes, section navigation and Save & Exit flush immediately. Incomplete answers can be saved. The UI shows Saving, All changes saved and Unable to save, retries transient failures with bounded backoff, and warns before leaving while local changes remain unsaved.

Every save requires the verified invitation session and the current contract revision, including progress-only writes. A stale tab receives 409 and must explicitly load the latest draft; it cannot silently overwrite another device. The original invitation token remains consumed after verification. A returning representative uses a new email code tied to the same invitation ID. Save & Exit invalidates the session. If a session expires while unsaved edits remain in the open tab, re-verification keeps those edits visible and checks for a newer revision before retrying. Once an immutable document is issued, both the API and UI reject draft editing and progress saves. The progress write does not touch master records, provision accounts, issue documents or sign contracts. Submitted correction requests remain in the controlled review workflow; their unfinished text is removed after submission.

The updated preview is available at `http://127.0.0.1:5176/contract-preview` (frontend) with its isolated backend at `http://127.0.0.1:8009/`. The earlier previews remain available. The updated preview uses the same marked localhost PostgreSQL sandbox and no live email or signing.

For the end-to-end network test, `tools/prepare_contract_autosave_smoke.py` creates a fictional isolated invitation and prints its link. Set `CONTRACT_AUTOSAVE_SMOKE_LINK` to that link and run `node frontend/scripts/contract-autosave-live-smoke.mjs` from the repository root or `node scripts/contract-autosave-live-smoke.mjs` from `frontend`. The test waits for the real one-minute verification-code cooldown before its second-device check.

Verification: 58 backend contract tests passed; the isolated Phase 7 integration covered saved incomplete progress, unfinished correction text, Save & Exit, cross-device resumption, session rotation, stale revision rejection and correction submission. The isolated Phase 8 integration confirmed issued-document save refusal, and the Phase 9 integration passed. The 27 targeted frontend contract and wizard tests covered one-second auto-save, status, before-unload warning, network retry, revision conflict, correction draft restoration, last-section resumption and consumed-link re-verification. A real Edge browser smoke test against the marked PostgreSQL sandbox blocked the first draft PATCH, observed automatic retry, closed that browser context, then reopened the consumed invitation in a new context and verified the saved answer was restored after a fresh email code. TypeScript and targeted ESLint passed without warnings. No shared database, schema, existing issued artifact, deployment or repository history was changed.
