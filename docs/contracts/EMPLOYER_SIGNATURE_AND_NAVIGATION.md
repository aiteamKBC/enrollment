# Employer signature and section navigation verification

Verified locally on 15 December 2026. Published contractual content, existing
invitations and shared database records were not changed. No real signature,
email, Graph operation, migration or deployment was performed.

The external form now supports mouse, touch and stylus drawing, PNG/JPEG upload,
Clear and Redraw in the existing signature component. Image conversion is shared
with the wizard's existing upload helper without its authenticated saved-signature
workflow. Both browser and server require a nonblank PNG; the server still
enforces its image dimensions and byte limits. Uploaded and drawn marks retain
their actual capture method in signature evidence. Acceptance of the exact
issued agreement, declarations, verified identity and signing authority remain
mandatory. Employer PDF opening is now optional as documented below.

Signing creates the existing separate immutable employer-signed artifact. Its
recognised Review & Sign signature box contains the captured mark and actual UK
signing date; the original frozen name/job title remains visible. KBC's box stays
separate. Final countersigning derives another artifact from the original issue,
showing both signatures. The original unsigned artifact and the earlier
employer-signed artifact are preserved, including their hashes. Older layouts
without recognised boxes retain the existing certificate; positions are not
guessed and existing stored artifacts are never regenerated.

The employer page immediately loads the persisted signed artifact. Preview,
Open signed PDF and Download signed PDF share one verified Blob URL. Refresh
document retrieves the final countersigned artifact when available and retries
failed reads without another signature submission. A consumed invitation can
read its signed document only with the original, valid, scoped, email-verified
session and signature binding. Normal write endpoints still reject it. Resume
requires the existing OTP checks and never revives a spent link, extends its
expiry or permits another signing action.

The final signing and onboarding checks previously used the legacy field layout
even for a redesigned published version. They now use that exact bound version,
as issuance already did. This removes the erroneous legacy expiry-date demand
without relaxing mandatory employer information or Initial Assessment checks.

Navigation waited for an answer save followed by a progress save when the user
edited immediately before Continue. Each response repeated the legal template
and layout. Session/contract/scope data was also retrieved repeatedly around the
same transactional save. Continue now saves answers and progress atomically,
validates the outgoing section before committing, and advances only after a
successful response. Authentication and revocation are still checked under the
contract/invitation locks. Stale revisions and failed validation roll back.
Immediate Saving feedback and synchronous click guards prevent duplicate
navigation and signing. Autosave does not queue another save during navigation.

The client reuses only the already loaded immutable template, with an exact
server-verified hash binding. Answers, progress, corrections, readiness and
status remain fresh. Missing/different bindings fail closed or return the full
template; no persistent/shared cache was added. Template queries are reused
only within one request. Static legal rendering is memoised. Section changes
scroll directly to the next section rather than waiting on smooth scrolling.

## Measurements

Headless Chrome used the real React form and HttpContractApi. Requests crossed
a local HTTP bridge into actual Django contract URL handlers and disposable
PostgreSQL. The unchanged published R5 template was copied into the isolated
database with fictional answers. Navigation measurements used a synthetic
learner-scope projection; the separate signing test used the full ORM and the
existing EnrolmentRouter. No artificial network latency was introduced.

These are observed development timings, not a guarantee for remote Neon or
production. Cold loading, CPU contention and browser automation vary; some
individual transitions were slower despite less work. Seven sections have six
Next and six Back transitions. Back was tested on an unissued draft; issued
documents remain locked as required. No PDF endpoint was called on navigation.

| Transition | Before, ms | After, ms |
| --- | ---: | ---: |
| Next 1 → 2 | 298 | 400 |
| Next 2 → 3 | 685 | 387 |
| Next 3 → 4 | 442 | 392 |
| Next 4 → 5, edited answer | 352 | 188 |
| Next 5 → 6 | 250 | 211 |
| Next 6 → 7 | 284 | 250 |
| Back 7 → 6 | 1,287 | 214 |
| Back 6 → 5 | 1,096 | 191 |
| Back 5 → 4 | 211 | 169 |
| Back 4 → 3 | 208 | 218 |
| Back 3 → 2 | 339 | 198 |
| Back 2 → 1 | 223 | 203 |

| Metric over the same twelve transitions | Before | After |
| --- | ---: | ---: |
| Mean Next browser time | 385.2 ms | 304.7 ms |
| Mean Back browser time | 560.7 ms | 198.8 ms |
| Save HTTP requests | 13 | 12 |
| SQL statements, including transaction control | 259 | 148 |
| Save-response bytes, total | 866,845 | 31,865 |
| Backend processing, total | 1,768.0 ms | 1,448.1 ms |
| Database execution, total | 476.9 ms | 387.1 ms |
| React commits during six Next actions | 18 | 12 |

A normal navigation request decreased from 20 to 12 SQL statements. The edited
answer scenario decreased from two requests to one. A normal save response
decreased from about 66.7 KB to 2.7 KB. Initial full-template GET remained one
request: 311.5 ms before and 281.6 ms after in these cold measurements.

A second verification used the full learner/organisation/account ORM and the
existing database router without the navigation identity projection. Its six
Next timings were 260, 374, 515, 200, 214 and 249 ms; Back timings were 229, 208,
190, 198, 191 and 223 ms. Normal saves used 14 SQL statements (including the two
actual learner reads), while the dirty-answer save used 18. Initial GET used
nine statements and 316.1 ms. This confirms the optimised path also works with
actual database-backed identities. `full-orm-after-navigation.json` preserves
these separate results; they are not substituted into the comparison above.

## Verification and evidence

- 185 contract backend tests passed.
- 95 frontend tests passed across 16 files; the subsequent signed-document
  read-retry regression also passed (96 distinct frontend tests in total).
- Contract-scoped TypeScript passed. Full-app TypeScript still reports the 13
  previously documented errors in unrelated Personal Calendar code/tests.
- Vite production build passed; existing bundle/plugin timing advisories remain.
- Real local PostgreSQL and Chrome verified explicit PDF review, mouse/touch
  drawing, upload, clear/redraw, blank-signature prevention, one signing request,
  persisted uploaded method, employer signing, actual Manager provisioning,
  KBC review/countersigning, and final completed state using EnrolmentRouter.
- Independent artifact readback found 18 original pages, then 20 pages including
  the signed cover/certificate. The Review & Sign page had one additional mark
  after employer signing and two after countersigning. Original and employer
  hashes were unchanged after finalisation.
- Invalid outgoing-section data rolled back answers, revision and progress in
  PostgreSQL. Frontend tests covered failed-save recovery and duplicate clicks.
- Preview/open/download URLs matched. Signed-document refresh recovered from a
  failed read without signing again. Revoked, rotated, cross-organisation and
  missing-signature access remained blocked.
- The disposable databases were removed. The local API was restarted and its
  health endpoint returned HTTP 200. No email worker processing was started.

Ignored local evidence is in `private/contract-signature-performance/`:
`performance-summary.json`, before/after navigation JSON and React profiles,
`navigation-rollback.json`, `signing-browser-result.json`, synthetic database
snapshots, unsigned/employer/final PDFs, rendered signature pages, browser
screenshots and test/build logs. None is intended for commit.

Primary implementation files:

- `frontend/src/features/contracts/ExternalSignaturePad.tsx`
- `frontend/src/lib/signatureImage.ts` and the existing wizard SignaturePad import
- `frontend/src/features/contracts/ContractPreviewPage.tsx`
- `frontend/src/features/contracts/httpClient.ts`, `types.ts`, `contract.css`
- `frontend/src/features/contracts/VerbatimLegalText.tsx`
- `backend/enrolment_api/contracts/pdf.py`, `phase8_api.py`, `urls.py`
- `backend/enrolment_api/contracts/invitation_workflow.py`, `http_api.py`
- `backend/enrolment_api/contracts/services.py`, `prerequisite.py`, `request_reads.py`
- Focused signature/navigation, signed-read and HTTP-binding regression tests.

Implementation followed the project find-skills workflow, official Anthropic
PDF/frontend-design instructions, Vercel React performance guidance and the
existing signature_pad API. No new dependency, schema or published version was
needed. All previous uncommitted work was preserved.

## Existing invitation runtime correction, 15 December 2026

The initial implementation still hid capture behind `reviewedPdf`, two signing
declarations and a separate `showPad` / Continue to signature interaction. The
running Vite application already served the new component; the initial screen
looked unchanged because that component was not mounted yet.

The issued, unsigned branch always displays Your signature, the white canvas,
upload, Clear, Redraw and Sign & Submit Agreement. The first correction retained
a review gate on capture itself. The subsequent approved UX correction below
removes that capture gate while retaining all final submission requirements.
The extra Continue to signature step and the old plain signature line were
removed. No backend signing or readiness rule changed.

Read-only inspection of actual learner 1631 confirmed contract
`1d243f26-7dd1-4291-ab5b-fa2bf4d0fa46`, revision 55,
`awaiting_employer_signature`, no readiness blockers, one invitation
`4c14fc22-1bb1-4c64-9a9d-a09f8d590f52`, and one original issue
`c10a356d-c2e5-4dcb-8f73-fd96e0474f7c`. The original PDF checksum is
`23323fe0c45052b161b244b7d9e26e2a1ac6ee9376f363ebcc88a6983abd5fa2`.
Its bytes match the frozen checksum; answers and the published template still
match the original issue binding. Contract revision, last-saved timestamp,
invitation identity/expiry/OTP verification, issue identity and counts remained
unchanged. There are zero signatures.

The existing invitation was inspected in the user's actual Chrome tab at
`http://localhost:3001/contract-invitation/4c14fc22-1bb1-4c64-9a9d-a09f8d590f52`
using native accessibility inspection. The new canvas, upload and submission
action were present on that real page, locked pending the representative's own
review. No mocked API, synthetic contract, injected authentication, reset or new
invitation was used for this runtime check. No declaration/review checkbox was
checked and no signature was entered or submitted on the user's behalf.

Actual-page screenshot and sanitised accessibility/read-only evidence are in
`private/contract-signature-runtime/`. The screenshot is
`learner-1631-live-signature.png`. Existing-issued-contract and review/consent
gating regressions passed: 13 focused tests; all 96 contract frontend tests
passed across 15 files. Contract TypeScript and the production build passed.

## Capture before review, preserving the mark

The final approved behaviour enables drawing, upload, Clear and Redraw as soon
as the verified representative has an unsigned issued agreement. The two
declarations can also be checked independently. Only Sign & Submit Agreement is
gated by exact PDF review, both declarations, valid ink and the normal in-flight
and concurrency protections. Remaining submission requirements are listed next
to the signing action, including the missing signature when applicable.

The capture component is keyed only by the immutable issue ID. Including the
review boolean in its key would remount it and erase an early mark when review
was confirmed. Opening the same hash-verified PDF now preserves the capture and
existing declarations. No signature is autosaved or submitted by review, and
no backend signing, OTP, identity or immutable-document validation changed.

The actual localhost invitation showed an enabled canvas/uploader and an
existing captured signature with the representative's checked declarations.
No native test input was performed over that mark. The user explicitly chose
to preserve it and complete remaining input verification in isolation.

Controlled Chrome tests used the actual React component and HttpContractApi
with recorded synthetic API responses. Desktop mouse, mobile touch and pen
pointer events produced ink. Drawing and image upload worked before review;
canvas bytes and the uploaded image were preserved through PDF opening and
review confirmation. Clear/Redraw removed the mark and disabled submission.
Submission eligibility required review, both declarations and ink. No signing
or issuance request was made. These are isolated input tests, not live signing
acceptance. Evidence is in `private/contract-signature-runtime/`:
`input-browser-result.json`, `desktop-input-preserved.png`,
`mobile-input-preserved.png`, and the input regression/type/build logs.

All 96 contract frontend tests passed across 15 files. Contract-scoped
TypeScript and production build passed. The live signature was not overwritten,
cleared, uploaded over or submitted. The existing agreement was not reset.

## Optional employer PDF opening

The representative may now sign the exact issued agreement without first
opening its PDF or checking the optional PDF-review confirmation. The Review
issued PDF button remains available, including its original issue/hash/version
validation. The existing two signing declarations and a valid captured mark
are required. The interface states explicitly that signing accepts the terms
of the issued agreement. It no longer lists PDF review as a missing submission
requirement. Optional PDF opening still preserves the captured mark.

The employer service no longer requires a `document_reviewed` event. All
remaining validation is unchanged: verified scoped session, invitation status,
representative identity/name/authority, required answers, unresolved corrections,
published version binding, exact issue ID, stored checksum and actual artifact
checksum. Signing does not create `document_opened` or `document_reviewed`
events. Those events continue to represent actual explicit actions through the
existing optional endpoints. Historical audit records are retained. KBC
countersignature review requirements were not changed.

Verification: 190 backend tests and 97 contract frontend tests passed, together
with contract TypeScript and production build. A disposable PostgreSQL test
using the full ORM, existing database router and actual issuance/signing HTTP
handlers returned 201 for employer signing without any PDF opening/review;
both audit-event counts remained zero. The immutable original PDF/hash and
saved answers were preserved, and a valid separate employer-signed artifact was
created. Wrong hash, wrong issue, missing declarations and invalid verified
session were rejected; duplicate evidence was prevented. The provider review
requirement remained enforced. No real emails were sent.

Controlled desktop/mobile browser tests submitted only synthetic API requests
without opening or reviewing a PDF. A separate optional-preview test verified
the button, unchanged uploaded mark and explicit-only review reporting. These
tests did not access learner 1631 or submit a real signature.

The actual existing localhost invitation was inspected without input actions.
It served the optional-PDF instructions and retained its original issue and
revision 55, with zero signatures at read-only inspection. The exact original
PDF hash above was unchanged. No live signature was cleared or submitted, no
agreement/invitation was reset or recreated, and no review was auto-recorded.
The local API was restarted to load the corrected employer service. Evidence:
`private/contract-signature-runtime/optional-pdf-*.json` and associated test logs.
