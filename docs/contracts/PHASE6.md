# Contract of Services — Phase 6 employer frontend

## Scope and preview

The external contract wizard is available only in a local Vite development build with `VITE_CONTRACT_PREVIEW=1`. It uses fictional, in-memory data through `FixtureContractApi`; no shared database, email transport, account creation, signing, or submission is used. The normal application routes and Employer Portal authorisation are unchanged.

From PowerShell at the repository root:

```powershell
cd frontend
$env:VITE_CONTRACT_PREVIEW='1'
node node_modules/vite/bin/vite.js --host=127.0.0.1 --port=5173
```

Open **http://127.0.0.1:5173/contract-preview** and enter preview OTP **123456**. The default scenario shows the incomplete Terms gate. Add `?scenario=approved` to see fictional approved legal content; `?scenario=missing` shows an editable missing learner phone; `?scenario=invalid`, `?scenario=expired`, `?scenario=revoked`, and `?scenario=consumed` exercise invitation errors or resumption. The preview flag is default-off. A page refresh resets the local fixture, including its draft; Save & Exit and re-verification work within the same open tab. The preview deliberately does not represent server persistence.

The `/contract-invitation/:invitationId` development route renders the same preview component while endpoints are absent. It is not a live invitation route and must not be used with real invitation links.

## Structure and behaviour

The wizard has six sections: Employer and organisation, Learner, Programme and schedule, Line Manager and preferences, Declarations and Terms, and Review and signature. `catalogue.generated.json` is exported from the Phase 4 backend field catalogue; `fields.ts` maps every catalogue field to exactly one section and supplies labels and step validation. Existing frontend `Panel`, type styles and colours are reused, with responsive layout in `contract.css`.

The access screen reveals no contract data until OTP verification. The preview consumes its simulated link token, then allows a new challenge at the same saved recipient after session expiry. It holds the token and code only in component memory and removes any fragment from the address bar. The fixture's 15-minute session and OTP are simulations. No token, OTP or credential is placed in `localStorage` or `sessionStorage`.

All populated values from representative, organisation, learner and programme sources are read-only, labelled neutrally as Prefilled, and have a correction action. The employer page hides technical source paths while the backend retains provenance. Missing non-derived fields may be entered into the draft without changing master data. One checkbox confirms each relevant information section; there are no individual field confirmations. Contract-specific questions and Line Manager nomination remain editable. Corrections retain original/proposed values, reason, provenance and pending status, and an unresolved request blocks issuance even after section confirmation. Continue checks required values and section confirmation; the section navigation cannot skip forward. Save & Exit ends the simulated session, and a fresh OTP restores the same in-memory draft and revision. A revision conflict is reported with a reload action. Unsaved changes trigger the browser's leave warning.

The manager section displays existing manager information, supports a replacement and representative self-nomination, and states that changes require staff review. It does not create a Login Account. The Terms section renders versioned legal content supplied by the adapter; its default incomplete state prevents acceptance. The approved scenario contains clearly fictional fixture text only. Mandatory terms acceptance is separate from optional logo and data-processing choices. The final page summarises answers, but PDF preview, signature capture and submission are disabled.

## Backend integration status

The Phase 5 backend invitation service remains a service interface without mounted HTTP endpoints. Phase 6 adds `request_resume_otp` and `verify_resume_otp` in `invitation_workflow.py`: a previously verified, still-active invitation can receive a new code only at its stored recipient email; the consumed link token stays invalid. Rate limits, expiry, contract status, organisation scope, revocation and recipient consistency are checked again. A successful code creates a new short-lived session. The refinement adds backend guards against direct sourced-master edits, `confirm_section`, separate correction and required-field issuance gates, and provenance checks on corrections. The frontend has a typed `ContractApi` contract, but its sole implementation is the isolated fixture. Future HTTP routes must use reviewed Secure, HttpOnly, SameSite cookies, CSRF protection, no-referrer policy, scope checks and server revision checks before this interface may connect to real data.

## Files in Phase 6

- Backend: `backend/enrolment_api/contracts/invitation_workflow.py`, `test_phase5.py`, `catalogue.py`, `prefill.py`, `services.py`, `test_phase4.py`.
- Catalogue export: `tools/export_contract_catalogue.py`, `frontend/src/features/contracts/catalogue.generated.json`.
- Frontend: `frontend/src/features/contracts/{types.ts,fixtureApi.ts,fields.ts,ContractPreviewPage.tsx,contract.css,contracts.test.tsx}`, `frontend/src/App.tsx`, `frontend/src/router/enrollmentRoutes.tsx`.
- Preview capture: `frontend/scripts/contract-preview-screenshots.mjs` and twelve PNG files in `docs/contracts/screenshots/` (plus a contact sheet).
- Documentation: this file, `PHASE6_REFINEMENT.md`, and the Phase 5 resume-service update.

## Screenshots

| Section | Desktop | Mobile |
| --- | --- | --- |
| Employer | [PNG](screenshots/desktop-1-employer.png) | [PNG](screenshots/mobile-1-employer.png) |
| Learner | [PNG](screenshots/desktop-2-learner.png) | [PNG](screenshots/mobile-2-learner.png) |
| Programme | [PNG](screenshots/desktop-3-programme.png) | [PNG](screenshots/mobile-3-programme.png) |
| Line Manager | [PNG](screenshots/desktop-4-manager.png) | [PNG](screenshots/mobile-4-manager.png) |
| Terms | [PNG](screenshots/desktop-5-terms.png) | [PNG](screenshots/mobile-5-terms.png) |
| Review | [PNG](screenshots/desktop-6-review.png) | [PNG](screenshots/mobile-6-review.png) |

The capture script runs against the local preview, blocks backend API requests, and fails on page errors or horizontal overflow at 1440×900 and 390×844. [Contact sheet](screenshots/contact-sheet.png).

## Verification and remaining work

The contract backend regression suite runs without a shared database. The Phase 6 frontend tests cover catalogue completeness, OTP and invitation states, corrections, required fields, existing/new/self Line Manager choices, Save & Exit, session expiry, legal gating and disabled signing.

| Check | Result |
| --- | --- |
| Contract backend regression | 43 passed |
| Phase 6 frontend tests | 14 passed |
| Frontend TypeScript | Passed |
| Targeted ESLint for new contract code and route | Passed |
| Full frontend tests | Comparison run: 1814 passed, 96 failed across 183 files. The final added Phase 6 test passed in the targeted run. See `PHASE6_REFINEMENT.md` for the HEAD baseline comparison. |
| Full frontend ESLint | 9 existing warnings in `pages/users/programme-structure`, treated as failure by `--max-warnings 0`; no warnings in new contract files. |

The full-suite baseline investigation is in `PHASE6_REFINEMENT.md`. The guarded preview route is disabled unless the development flag is set; the failing tests do not import the new contract component.

Before live integration, mount and security-review HTTP endpoints and cookie handling, complete and approve the full legal template, implement server-backed correction and draft APIs, and integrate final signature/PDF and account provisioning in the later authorised phase. No real email, shared schema change or deployment was performed here.
