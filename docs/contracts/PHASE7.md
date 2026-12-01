# Contract of Services — Phase 7 delivery

The Terms and declarations follow-up is documented in [PHASE7_TERMS_REFINEMENT.md](PHASE7_TERMS_REFINEMENT.md).
The later import of the original incomplete source is documented in [PHASE7_ORIGINAL_TERMS_IMPORT.md](PHASE7_ORIGINAL_TERMS_IMPORT.md).

Phase 7 adds an isolated admin management and employer HTTP flow on the `contract` branch. The feature is off by default. No shared database, real mailbox, Employer Representative account, Line Manager account, signature, final submission, onboarding gate, commit, push or deployment was used.

## Changed files

| Area | Files |
| --- | --- |
| Backend routing and isolation | `backend/enrolment_api/urls.py`, `backend/login/api_gate.py`, `backend/enrollment_service/settings_contract_phase7.py`, `backend/enrolment_api/contracts/urls.py`, `backend/enrolment_api/contracts/http_api.py` |
| Contract services and legal templates | `backend/enrolment_api/contracts/services.py`, `backend/enrolment_api/contracts/invitation_workflow.py`, `backend/enrolment_api/contracts/template_management.py` |
| Backend tests | `backend/enrolment_api/contracts/tests.py`, `backend/enrolment_api/contracts/test_phase4.py`, `backend/enrolment_api/contracts/test_phase7.py` |
| Frontend routing and profile | `frontend/src/App.tsx`, `frontend/src/router/enrollmentRoutes.tsx`, `frontend/src/mocks/navigation.ts`, `frontend/src/pages/users/BoardPage.tsx` |
| Contract frontend | `frontend/src/features/contracts/ContractPreviewPage.tsx`, `frontend/src/features/contracts/types.ts`, `frontend/src/features/contracts/httpClient.ts`, `frontend/src/features/contracts/httpClient.test.ts`, `frontend/src/features/contracts/admin/ContractAdminPage.tsx`, `frontend/src/features/contracts/admin/LearnerContractTab.tsx`, `frontend/src/features/contracts/admin/contractAdmin.css`, `frontend/src/features/contracts/admin/contractAdmin.test.tsx` |
| Local setup and browser verification | `tools/bootstrap_contract_phase7.ps1`, `tools/contract_phase7_isolated_compat.sql`, `tools/run_contract_phase7_integration.py`, `tools/seed_contract_phase7_demo_admin.py`, `tools/prepare_contract_phase7_demo_invitation.py`, `frontend/scripts/contract-admin-screenshots.mjs`, `frontend/scripts/contract-phase7-live-smoke.mjs`, `frontend/scripts/contract-phase7-employer-smoke.mjs` |
| Review material | `docs/contracts/PHASE7.md`, six `docs/contracts/screenshots/phase7-admin-*.png` screenshots |

Earlier uncommitted Phase 1–6 files remain in the worktree. The reference PDF is ignored and must not be committed because it contains a real person’s information and signature.

## Admin routes and components

`/users/contracts` is the flagged authenticated management route. `ContractAdminPage` contains three tabs: searchable/filterable contracts, correction review, and legal template management. The Contracts tab shows learner, organisation, programme, status, outstanding requirements, invitation history and audit events. It offers isolated invitation prepare, resend, regenerate and revoke controls. It also shows controlled manager/source review and correction-resume actions. The existing Learner Profile adds a flagged **Contract of Services** tab through `LearnerContractTab`, filtered by that learner’s ID.

`/contract-admin-preview` is a fictional, read-only development preview with no API requests. Its controls are disabled. `/contract-preview` remains the Phase 6 fictional employer preview. `/contract-invitation/:invitationId` uses `HttpContractApi` when `VITE_CONTRACT_PHASE7=1`; it bypasses the general Login Account provider and requires the separate contract OTP/session. The link secret stays in a URL fragment, is removed from browser history after capture, and is never put in local or session storage.

Screenshots, all captured with fictional data and no API access:

| View | Desktop | Mobile |
| --- | --- | --- |
| Contracts | [desktop contracts](screenshots/phase7-admin-desktop-contracts.png) | [mobile contracts](screenshots/phase7-admin-mobile-contracts.png) |
| Corrections | [desktop corrections](screenshots/phase7-admin-desktop-corrections.png) | [mobile corrections](screenshots/phase7-admin-mobile-corrections.png) |
| Templates | [desktop templates](screenshots/phase7-admin-desktop-templates.png) | [mobile templates](screenshots/phase7-admin-mobile-templates.png) |

Browser capture checked for page errors, API calls from the fictional preview, and horizontal overflow at 1440 px and 390 px; none were found.

## Correction review and approval

The employer can submit a correction request for a populated source field. The backend records original and proposed values, reason, source entity/field/record, requester, sensitivity, timestamps, decisions and audit events. A populated master value cannot be changed by a draft PATCH. Missing contract information can be entered directly and does not update master data.

An authorised admin can approve or reject with a mandatory note. Approval compares the current canonical value against the original and marks a concurrent change **stale**. A stale request can be closed with another recorded note; a fresh request is then needed. For an approved field correction, the existing staff workflow updates the canonical record first. `confirm_correction_applied` locks and checks that the canonical value equals the approved proposal, then refreshes the draft value and provenance, invalidates the affected section confirmation, and records an event. Sensitive unresolved requests block issue. After they are resolved, a noted admin action resumes the invited draft.

Changing the **legal employer** is separate from correcting the existing organisation’s fields. The employer can request review by naming the proposed legal employer. After approval, staff must reassign that one learner through the existing controlled staff workflow. The replacement service verifies the new linked organisation matches the approved request, cancels the old unissued contract, supersedes its scope, revokes its invitations/sessions and creates a fresh prefilled draft. The old contract remains reviewable with its audit; no other learner’s organisation assignment is touched. Issued or signed content cannot be replaced through this path.

Changing the representative’s name or email revokes all previous invitations and verified sessions for the contract. A new invitation and email verification are required. Existing Line Manager replacement remains an explicit staff review before future submission; no Line Manager account is provisioned during Phase 7.

## Legal template management

The editor uses the existing `Document_Template_Drafts`, `Document_Template_Versions` and `Document_Template_Issues` infrastructure. Staff can create/save a draft, edit Terms, mark review of all five legal parts, set mandatory and optional declaration wording, configure whether a provider signature is required, preview saved content, inspect version history, and explicitly publish with a written approval note. Employer Representative signature and the authority, employer and terms declarations remain mandatory. Optional consent cannot be made mandatory. Unsaved edits cannot be previewed or published.

Publishing creates a new immutable version; prior versions are superseded by reference, not edited. Contracts and test issued documents remain linked to their original version. The incomplete `docs/contracts/reference/Contract Terms.md` is **not** published or treated as approved legal wording. The isolated integration script creates synthetic Terms labelled `SYNTHETIC TEST CONTENT. NOT APPROVED FOR BUSINESS USE.` solely to exercise persistence and immutability; that fixture is not a business or legal approval.

## HTTP endpoints

All paths are under `/enrolment_api/contracts/`. Routes are installed only when `CONTRACT_PHASE7_API_ENABLED=1`; every view then verifies `settings_contract_phase7`, the exact local PostgreSQL engine/name/host/port, and a database marker.

| Route | Methods | Purpose |
| --- | --- | --- |
| `admin/` | GET, POST | List/filter contracts; create a prefilled draft from a linked learner and approved template version |
| `admin/<contractId>/` | GET | Detail, draft progress, invitation history, corrections and audit |
| `admin/<contractId>/invitation/` | POST | Prepare, resend/regenerate or revoke a local invitation |
| `admin/<contractId>/corrections/` | GET | Correction history |
| `admin/<contractId>/corrections/<correctionId>/` | POST | Approve, reject, apply, close stale, or replace legal-employer draft |
| `admin/<contractId>/manager-review/`, `source-review/`, `resume/` | POST | Noted controlled review and correction resume |
| `admin/templates/` | GET, POST, PUT | Overview, create and save draft |
| `admin/templates/preview/`, `publish/` | POST | Preview saved draft; publish complete legally reviewed version |
| `admin/templates/versions/<versionId>/` | GET | Read immutable version |
| `external/csrf/` | GET | Issue CSRF cookie before anonymous invitation mutations |
| `external/invitations/<invitationId>/otp/` | POST | Request/verify initial or resume OTP |
| `external/draft/` | GET, PATCH | Read and save only the verified contract’s draft |
| `external/draft/confirm/`, `external/draft/corrections/` | POST | Section confirmation and correction request |
| `external/session/` | DELETE | Server-side Save & Exit; rotate session generation and clear cookie |

Admin endpoints require an active **admin** Login Account with an enrolment or super-admin staff grant. Anonymous or lesser roles are refused. External endpoints have no Login Account: they require a valid invitation token for initial OTP or an email re-verification challenge for resume, then a signed, contract-scoped 15-minute HttpOnly, SameSite=Strict cookie. It is Secure outside local `DEBUG`. The API gate opens only the narrow `/enrolment_api/contracts/external/` prefix when flagged; each view verifies the isolated target and session itself. Mutations use CSRF protection. Invitation/OTP service cooldowns, attempt caps and expiry apply. Save & Exit, invitation revocation/regeneration, representative identity change and status checks invalidate prior access. Responses carry `Cache-Control: private, no-store` and `Referrer-Policy: no-referrer`. No real email transport is invoked in isolated settings. The local test OTP is `123456` only in `settings_contract_phase7.py`.

## Isolated database and exact startup

The local PostgreSQL 18 container is named `contract-phase7-pg`, bound only to `127.0.0.1:55477`, database `contract_phase7_isolated`. The bootstrap script refuses an existing unmarked container. It loads the repository snapshot, reference schema, existing document-template schema and proposed contract schema **only there**. `database/schema.sql` predates several current model columns, so `tools/contract_phase7_isolated_compat.sql` adds only the missing relevant columns and relationships to this local container. The first six `programme_suitability` schema migrations create its optional assessment table, without running data migrations or backfills. The marker is written last; the HTTP API refuses any unmarked or unexpected target. This represents the relevant existing learner, organisation, login, assessment and template tables plus real contract constraints; it is not a full production data clone.

From the repository root in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\bootstrap_contract_phase7.ps1
.\backend\.venv\Scripts\python.exe .\tools\run_contract_phase7_integration.py
.\backend\.venv\Scripts\python.exe .\tools\seed_contract_phase7_demo_admin.py
```

The seed command prints a unique fictional admin email and password for manual local review. In terminal 1, start the isolated backend:

```powershell
$env:DJANGO_SETTINGS_MODULE='enrollment_service.settings_contract_phase7'
$env:CONTRACT_PHASE7_API_ENABLED='1'
$env:FRONTEND_URL='http://localhost:5174'
.\backend\.venv\Scripts\python.exe .\backend\manage.py runserver --noreload 127.0.0.1:8007
```

In terminal 2:

```powershell
cd .\frontend
$env:VITE_API_TARGET='http://127.0.0.1:8007'
$env:VITE_CONTRACT_PHASE7='1'
$env:VITE_CONTRACT_PREVIEW='1'
.\node_modules\.bin\vite.cmd --host 127.0.0.1 --port 5174 --strictPort
```

Open `http://127.0.0.1:5174/login` with the fictional admin credentials, then `http://127.0.0.1:5174/users/contracts`. For a fresh fictional employer link, run:

```powershell
.\backend\.venv\Scripts\python.exe .\tools\prepare_contract_phase7_demo_invitation.py
```

The command prints a one-time link and the local test OTP. No email is sent. The original fictional previews remain at `http://127.0.0.1:5173/contract-preview` and `http://127.0.0.1:5173/contract-admin-preview`; the isolated live routes are on port 5174. The current local servers were left running for review: preview 5173, isolated backend 8007 and isolated frontend 5174.

## Verification and limits

| Check | Result |
| --- | --- |
| Existing contract Backend tests including Phase 7 guards | **48/48 passed** |
| Contract frontend tests including admin and HTTP adapter | **18/18 passed** |
| TypeScript | Passed |
| Targeted ESLint of modified frontend | Passed with **0 warnings** |
| Isolated real HTTP + PostgreSQL integration | Passed: auth, CSRF refusal, scoped OTP, persistence/resume, read-only prefill, correction decisions, concurrent changes, legal-employer replacement, account count and immutable template/issued snapshot |
| Browser live admin and external invitation smoke tests | Passed against local PostgreSQL API; external Save & Exit and reload remained in contract flow without a Login Account |
| Admin desktop/mobile screenshots | Six captured; no page errors or horizontal overflow |

The Phase 6 isolated HEAD comparison found **94** pre-existing general frontend failures. The two additional full-suite failures were timeouts in unchanged programme-catalogue tests under parallel load; their focused rerun passed **21/21**. The **9** full-project ESLint warnings are the same baseline warnings in programme-structure files. The general suite and full-project lint were not rerun in Phase 7; no unrelated feature changes were made. See `PHASE6_REFINEMENT.md` for the comparison evidence.

The legal source remains incomplete, so no genuine legal template, issue, signature or submission is enabled. The live routes are confined to a default-off local sandbox. The current admin listing scans at most 300 recent contracts before text filtering; pagination or database-side search would be needed before wider rollout. Isolated test records persist inside the disposable local container for review. Phase 8 has not started.
