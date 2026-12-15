# Employer Contract form: presentation, editing and validation

Implemented locally on 14 December 2026. No shared records, invitations, legal
templates, published content, migrations or email deliveries were changed.

## Editing and provenance

The seven existing sections remain bound to the invitation's published version.
Runtime presentation rules supplement the bound field definitions; they do not
rewrite `formLayout`, contractual wording, content hashes or revision history.
Existing invitations require neither republication nor replacement.

Ordinary sourced fields (organisation address, headcount, levy status,
representative phone/position and learner phone) accept inline **proposed** edits.
These edits autosave through the existing `representative_progress.correctionDrafts`
store. They are displayed to the representative without replacing canonical draft
answers or source provenance. A single section-level reason and **Send changes for
review** action submits the existing correction workflow in one atomic request.
Pending values are visible and protected against another competing submission.
Required staff approval and application of corrections remain unchanged.

Missing ordinary fields save directly into the contract draft through the existing
save API, without creating a master-data relationship or updating master records.
Linked legal employer, learner identity, representative identity/email and
authoritative programme values retain their existing protection. Protected
prefilled fields have a small field-specific **Request correction** action using
the existing permission/security path. The modal identifies the field and current
value directly, with no field selector. Pending requests display **Pending review**
beside that field instead of another action.

The correction endpoint accepts its original single-field payload and an additive
batch payload. Batches require the verified invitation session, CSRF, current
revision, unique visible ordinary fields and valid proposals. Contract row locking,
all-or-nothing rollback, real source comparison, per-change audits and pending
review protection are retained. No schema changes are needed.

R5 groups party fields under `agreement`. Correction/source refresh and application
now invalidate that confirmation rather than the obsolete `employer`/`learner`
confirmation. Legacy layouts retain their original mapping. Applied corrections
retain their original contact/source provenance for subsequent requests.

## Inputs and presentation

- Canonical levy choices come from existing backend constants: `Levy`, `Non levy`.
  Historical aliases are displayed canonically without silently rewriting values.
- Employee count: positive integer. CRN: optional, eight alphanumeric characters
  containing a digit (including existing UK prefix/suffix formats).
- Email, telephone, integer, date and configured choice validation is consistent
  with the existing backend typed validation and the added runtime input policy.
  Incomplete drafts remain saveable; required completion/issuance rules remain.
- New format checks apply to edits/corrections and new issuance; existing immutable
  PDFs and historical signature/prerequisite checks are not retroactively altered.
- Continue highlights invalid fields and focuses the first, opening a collapsed
  Terms part when needed. Unsent proposals require explicit review submission.
- Save & Exit preserves unfinished proposals without submitting corrections and
  ends the verified session; email verification is still required on return.
- Uses the existing `/kbc-logo.png`, KBC colours, aligned paired controls, readable
  review labels, desktop sticky navigation and mobile horizontal progress.
- Removed internal draft/version/issue identifiers and repeated source badges.
  Correction actions sit beside protected fields. Signing still submits exact issue/hash/version
  evidence internally. Published declarations and Terms bodies are unchanged.

## Verification

Final backend contract regression: **176 passed**. Final frontend contract,
Builder, learner invitation and onboarding regression: **117 passed / 16 files**.
Includes missing-value entry, grouped proposals, optional clearing, stale/duplicate
batches, malformed payloads, unchanged sources, validation focus, autosave and
Save & Exit/resume, all seven sections, original legal text and signing protection.

Disposable local PostgreSQL rehearsal: actual external correction handler,
verified-cookie and CSRF guards, representative source row lock, two pending
corrections/two audit records, atomic rollback, stale/pending rejection, correct
R5 confirmation invalidation and unchanged source/contact/invitation identity.
Academic layout and learner identity projection were fictional fixtures; no real
OTP or email was transmitted. The disposable database was removed afterward.

Actual application component checked in Chrome at **1440 × 1040** and **390 × 844**
with isolated fictional API implementation and all real API/external requests
blocked. All seven sections, first-error focus, two-field consolidated submission,
Save & Exit/reverification, sticky desktop sidebar, paired controls and no page
horizontal overflow passed. No browser errors or real API requests occurred.
These are UI checks, not another live invitation/signing acceptance test.

Read-only Enrolment reference check for learner 1631 confirmed seven-section
compatibility, same invitation and expiry, unchanged contract/event counts and
unchanged published/source R5 hashes against prior evidence. SQL mutations were
explicitly blocked and the transaction was read-only.

- Published hash: `8b8c92c517c705bc1d58c8961dd20432144a70251db151f3c023577b7c02ff9f`.
- Source R5 hash: `aeacbb6f73f1c2d186351c422594370f1e802063d04618a96457b1a490901d6d`.

Production build passed. Contract-specific TypeScript check passed. The full
application TypeScript check still reports **13 pre-existing Personal Calendar
errors** (test fixture types, unsupported testing-library `exact` options and
`findLastIndex` under ES2022); none are in this change's contract files.

Sanitized local evidence is in ignored `private/employer-form-review/`:
`backend.log`, `frontend-regression.log`, `contracts-typecheck.log`, `typecheck.log`,
`build.log`, `postgres-result.json`, `reference-result.json`, `browser-result.json`
and desktop/mobile screenshots for sections 1–7, validation and pending review.

## Changed implementation areas

- Backend: `contracts/input_rules.py`, `http_api.py`, `services.py`, `phase8.py`;
  `test_employer_inputs.py` and isolated `test_runner.py` fixture support.
- Frontend: `ContractPreviewPage.tsx`, `contract.css`, `employerFields.ts`,
  `fields.ts`, `httpClient.ts`, `types.ts`, `fixtureApi.ts`; contract tests and
  synthetic employer-form/layout fixtures.

No migrations, new dependencies, real messages, shared-data changes, legal
approval/publication, commit or push were performed. Existing unrelated
uncommitted implementation was preserved.

## Targeted correction-request follow-up — 15 December 2026

Removed the global identity-correction entry point and modal field-selection
dropdown. Each protected prefilled field, including programme values and the module
schedule, now opens its own existing correction modal. The review summary uses the
same action. Ordinarily editable fields retain direct editing and grouped review
of sourced proposals. Both proposed value and reason are required in the modal.
Unfinished text still uses existing autosave/resume storage.

Single-field and batch requests now share the existing unresolved-request guard.
Under the already-held contract row lock, another pending/approved/stale request
for that field is rejected. Rejected/applied historical requests remain intact and
do not block a later legitimate request. No approval or master-update operation
was added or changed.

Focused regression: **43 frontend tests and 37 backend tests passed**. Scoped
contract TypeScript and production build passed. The earlier full-project
TypeScript limitations above remain outside this change.

Disposable PostgreSQL verified two concurrent single-field HTTP requests return
**201 and 409**, with exactly one additional correction and one audit event,
unchanged canonical answers/contact and the same invitation. Existing batch
rollback and session/CSRF tests also passed. No shared database was used.

Chrome desktop/mobile checks verified nine protected-field modal entry points,
absence of global action/field selector, required inputs, one submission, pending
status after Save & Exit/resume, retained editable controls and no page overflow.
All transport was fictional and real API requests were blocked. Screenshots and
sanitized test evidence are in ignored `private/employer-correction-review/`.
