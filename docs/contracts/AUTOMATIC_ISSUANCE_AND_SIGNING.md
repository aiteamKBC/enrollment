# Contract Review & Sign: automatic issuance

Implemented locally on 15 December 2026. No contract wording, published version,
invitation, permission, signature or shared database record was changed manually.

## Established runtime cause

Read-only inspection of learner 1631 found contract
`1d243f26-7dd1-4291-ab5b-fa2bf4d0fa46` at revision 55, status `invited`, with no
issued document and no signatures. Its existing invitation
`4c14fc22-1bb1-4c64-9a9d-a09f8d590f52` remains linked to the same contract and active
learner scope, expiring 21 December 2026 at 22:05:54 UTC.

All persisted prerequisites checked passed:

- Published version `d3561bc1-8eef-4462-9829-b43f006530f4`, sourced from draft
  Revision 5; unchanged hash
  `8b8c92c517c705bc1d58c8961dd20432144a70251db151f3c023577b7c02ff9f`.
- Legal status approved, all five Terms parts present, and the authorised
  accepted-unchanged review decision valid against the published source.
- Required answers/declarations, authority, programme, funding, Manager nomination
  and agreement/programme section confirmations complete; input formats valid.
- Exact Terms hash/version acceptance and all-five-part acceptance audit evidence
  present; provider signature rule matches the published version.
- No correction requests, programme mismatch, identity discrepancy or Manager
  change needing review. Existing backend signing gate enabled.

The page's generic unavailable text did not describe a genuine legal blocker.
The implementation exposed issuance only through the Admin endpoint; the external
representative had no issuance route and the frontend never requested issuance.
Reaching Review & Sign therefore could not produce the `document` required by
the existing PDF review/signing controls.

No obsolete legal-review gate was found to be blocking this published version.
The existing `approved_terms` and issued-PDF renderer both recognise valid
authorised acceptance while preserving retained findings. They were not bypassed,
weakened, or changed.

## Correction

`POST /enrolment_api/contracts/external/draft/issue/` accepts only the current
contract revision. It requires the existing signing gate, CSRF and the verified,
unexpired contract-scoped invitation session. It derives contract, invitation and
representative identity exclusively from that session.

The handler holds the existing contract row lock and calls the existing
`phase8.issue_contract` service. All readiness, publication/hash, correction,
confirmation, manager/identity and curriculum checks still run. Rendering and
binding remain one transaction. Repeated/concurrent requests verify and return
the same immutable artifact rather than create a replacement. Issuance audit
records the actual verified representative email, without inventing an Admin
identity.

The live representative frontend requests issuance once when Review & Sign is
open, saved data is complete and no known blockers or unfinished correction
proposals remain. Draft GET requests never issue documents. Errors do not cause a
polling or automatic retry loop; an explicit safe retry reuses existing evidence.
Server-provided outstanding requirements are now consumed by the frontend and
shown as actionable messages instead of internal codes or a generic unavailable
explanation. Concurrent edits still require loading the latest draft.

After issuance, the representative opens the exact stored PDF. The frontend checks
issue ID, SHA-256 and Terms version against the bound document. Explicit review is
recorded through the existing review endpoint; only then are PDF Terms/authority
acceptance and signature capture available. No review or signature is inferred
from automatic issuance. Manager provisioning, signed artifacts, provider
countersigning and Initial Assessment requirements remain in the existing flow.

An expired verified session still requires OTP re-verification through the same
invitation. A new invitation, republication or manual Admin issuance is not needed.

## Verification

- **181 backend tests passed**, including legal acceptance, PDF/signature guards,
  provisioning and existing contract regressions. New route tests verify scope/
  CSRF/gates, revision/body checks, structured blockers, rollback and idempotency.
- **129 frontend tests passed / 17 files**, including existing Builder and learner
  onboarding tests. New tests cover one automatic request under StrictMode,
  persisted/unsent blockers, explicit retry, exact PDF metadata checks and capture
  remaining locked before review and acceptance.
- Contract-specific TypeScript checks (including new tests) and production build
  passed. The previously documented unrelated full-project TypeScript issues
  remain outside this change.
- Disposable PostgreSQL used the exact unchanged published Revision 5 and its
  existing legal approval evidence, with fictional people and academic projection.
  Environment/identity projections were isolated; real issuance, PDF rendering,
  transactions, artifact checks and review handlers were exercised.
- Missing verified Terms evidence and a pending correction prevented issuance.
  Concurrent requests returned 201/200 with **one issue, one unsigned artifact and
  one issuance audit event**. Preparation and concurrent responses took about
  **2.0 seconds** locally. Independent PDF byte hashing matched the stored hash.
- Review before opening the PDF and review with a wrong hash were rejected. The
  valid exact review was recorded. Database immutability triggers rejected changes
  to issued content/artifacts. No signature, membership or Manager assignment was
  created. The original invitation identity/token generation/expiry was preserved.
- Chrome desktop/mobile used the actual HTTP adapter with intercepted responses
  and PDF recorded from that disposable database. Each view made one preparation
  request, one PDF read and one explicit review, with no repeated issuance, page
  overflow, browser error, real API write or signature submission. Signature
  capture opened successfully; the test did not draw or submit a signature.

Sanitised local evidence/screenshots are kept in ignored
`private/contract-signing-readiness/`. Legal-source rehearsal copies and synthetic
PDF/draft responses remain private, outside Git. The disposable database was
removed. Learner 1631 was inspected read-only; issuance is left to the verified
representative's normal return to Review & Sign.

No real email, LMS/Graph operation, migration, deployment, commit or push was
performed. Previous uncommitted changes were preserved.
