# Authorised acceptance of unchanged legal review findings

Implemented locally on 14 December 2026. No actual legal approval or publication was performed. The shared Contract of Services draft remains Revision 5, SHA-256 `aeacbb6f73f1c2d186351c422594370f1e802063d04618a96457b1a490901d6d`. Revisions 1–4 are unchanged and published contract versions remain zero.

## Behaviour

The existing **Publish Version** modal contains only **Cancel** and **Confirm & Publish**, with a concise disclosure that confirmation approves publication and accepts eligible documented findings unchanged. There are no confirmation checkboxes, technical hashes or manual approval-note fields in this modal. Findings remain expandable in the Builder itself. Opening or cancelling does not approve anything. Unsaved changes and genuine completeness blockers show a clear reason; backend failures remain visible in the confirmation.

The single explicit action sends `publicationConfirmed: true` and the saved revision identity. Under the existing transaction and draft locks, the server independently resolves eligibility from that exact source and generates the approval note. It records the authenticated administrator's account ID, email, timestamp, exact source revision/hash and findings acceptance in the existing immutable version/evidence. Client-supplied notes, reviewer identities and acceptance flags cannot override this single-action decision. The server still checks current access grants, CSRF, the Builder write gate, source revision/hash, template completeness, required declarations and signatures.

Publication records the actual account ID/email, server timestamp, exact source revision/hash/snapshot, generated approval note and all finding descriptions/follow-up text in `legalReviewDecision` inside the existing immutable published version JSON. The single-action path also records `confirmationAction: confirm_and_publish`. Each finding is **Accepted unchanged**. This is distinct from **Pending review** and **Corrected**; this transition never marks anything corrected. A correction requires a separate actual wording revision and review. Ordinary complete templates without findings use the same confirmation, with actual account ID in the generated approval note and identity/time/hash/source evidence in the existing version record; they are not labelled as having accepted findings.

The source draft and its immutable historical snapshot are not edited to complete the review. The published copy records the explicit completed five-part review, approval metadata and acceptance decision. Every contractual field and all five part bodies remain unchanged. The original review note remains present, and the seven detailed findings and their proposed follow-up text are retained verbatim from the review report.

## Eligibility and fail-closed rules

`legal_review_findings.json` is a server-owned catalogue of verified complete source content and its documented review findings. Eligibility is bound to a canonical fingerprint of the contractual content, including form wording, declarations, consents, source provenance and signature requirements. It is not a client-controlled category or a general string-based override. Catalogue entries must remain immutable once referenced by a published decision; separately verified sources need separately reviewed entries.

Only the registered review-only notice for the verified complete source can use this transition. Unknown notices, actual missing clauses, missing part bodies, incomplete declarations and changed/unrecognised wording cannot be accepted through it. Removing the historical note does not evade the findings requirement for the registered source. The publication confirmation does not waive mandatory legal requirements or certify a legal finding as corrected.

The backend constructs the decision from the authenticated request. Client-supplied reviewer identities, timestamps and decision objects cannot establish approval. Draft saves reject client-injected decision evidence. Approval and PDF issuance revalidate the decision against the immutable source hash, published identity, timestamp, approval note and source snapshot. A new draft does not inherit the previous acceptance. Duplicate/stale publication attempts fail.

## Files and compatibility

- Backend: `contracts/legal_review.py`, `legal_review_findings.json`, `template_management.py`, `http_api.py`, `template.py`, `pdf.py` and `test_legal_review.py`.
- Frontend: `ContractBuilderWorkspace`, `ContractBuilderEditor`, `LegalReviewSummary`, `LegalTemplatePreview` and the existing template overview type, plus focused modal tests.
- Existing template/version tables and JSON columns are reused. No new tables, migrations, endpoints, dependencies, account permissions or invitation system were introduced.
- No extra frontend request is needed for findings: the existing draft response includes a server-derived review assessment.
- Older ordinary templates without acceptance metadata retain their existing publication and issuance path. Unsupported/incomplete legacy source notices remain blocked.
- Existing authorised API consumers using the earlier explicit legal-review/note payload retain compatibility. The simplified Builder uses the new single-confirmation payload on the same endpoint; it cannot use legacy fields to weaken source validation.

## Verification

- 138 backend contract tests passed after the UX simplification, including twelve acceptance tests. They cover the real publication endpoint, single-action and legacy consumers, automatic actor/note attribution, permissions, current staff grants, CSRF, write pause, exact explicit consent, stale hashes/revisions, completeness, forged evidence, unchanged wording, retained history, subsequent drafts and duplicate prevention.
  Reproduce with `python manage.py test enrolment_api.contracts --settings=enrollment_service.settings_test --testrunner=enrolment_api.contracts.test_runner.ContractRunner`. The contract-only runner supplies the three unmanaged template fixture tables missing from the existing general SQLite runner; production mappings and academic fixtures are unchanged.
- The earlier 89-test frontend evidence remains retained. After the UX simplification, 12 targeted Builder/Editor/Admin tests passed, covering the two-button modal, no automatic approval, cancellation, duplicate-click prevention, retained findings, genuine blockers, backend failures, stale drafts and ordinary complete templates.
- The disposable local PostgreSQL rehearsal was repeated through the single-confirmation payload using the existing schema files, FK relationships, history/source guards and immutability triggers. A fictional source reached Draft Revision 5 and published once, with server-generated approval evidence. Five historical snapshots remained unchanged, the exact source snapshot was linked, and PostgreSQL rejected attempted modifications to historical/published rows. The disposable database was then removed. No shared database or LMS was used by the rehearsal.
- The browser used the real UI and HTTP client with fully intercepted fictional transport. Desktop and mobile confirmation contained exactly two actions and no checkboxes/note/hash. Cancellation sent no publication request; confirmation sent one mocked publication request. Seven findings remained available in the Builder and the immutable published view retained reviewer/time/source evidence. Zero shared API requests, real approvals or emails occurred.
- Production build passed. Full-project TypeScript checking remains blocked by pre-existing Personal Calendar errors in `calendar.test.tsx`, `marketingMonthly.test.tsx`, `reviewPreferences.test.tsx`, `selectionPerformance.test.tsx` and `LearningCalendarGrid.tsx`. No Contract Builder/acceptance TypeScript errors remain.
- The preceding read-only Enrolment Neon verification confirmed the actual Revision 5 content hash, five Terms parts, original review note, all five historical hashes and zero publications. The UX follow-up did not connect to or write to the shared database.

Evidence: `private/contract-readiness-review/legal-review-implementation/`; current desktop/mobile screenshots: `private/contract-readiness-review/legal-review-simplified/` (ignored local artifacts). Earlier evidence is retained.

## Manual approval

1. Sign into the intended Admin Portal account and open **Contracts → Contract Builder**.
2. Review **Draft Revision 5**, its complete Terms and expandable **Documented review findings** in the Builder.
3. Open **Publish Version** and read the concise approval/acceptance disclosure.
4. Choose **Confirm & Publish**, or **Cancel** to leave it unpublished. The server records your actual identity/time, generated approval note and exact source snapshot automatically; the source draft history remains intact.
5. Review the resulting published version's acceptance evidence. Then check learner 1631's Contract of Services actions without sending an invitation automatically.

The existing `CONTRACT_BUILDER_HISTORY_WRITES_ENABLED` guard remains available and defaults off in unconfigured environments. On 14 December 2026, the authorised development follow-up restored normal Builder writes by adding `CONTRACT_BUILDER_HISTORY_WRITES_ENABLED=1` to the ignored local `backend/.env`. It had previously been absent, which caused the exact message **Contract Builder editing is temporarily paused.** No application guard or deployment default was removed.

Before enabling it, read-only checks verified the intended Enrolment project/branch/database, all five guard-function bodies against the reviewed schema, enabled triggers, valid foreign keys and uniqueness constraints, the complete five-revision history, the active Revision 5 content/hash/head, and zero publications. The local API on port 8000 reloaded; a bounded inspection of only the allowlisted guard value confirmed `1` in the actual running process. Standard application configuration/schema checks also passed, and 22 isolated publication/history regressions passed. All prior `.env` content was preserved; no contract content, shared database records, application logic or other feature flags changed. Actual approval/publication remain for the user's authenticated account.
