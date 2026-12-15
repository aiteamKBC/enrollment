# Invitation readiness correction and local Revision 5 candidate

**Implementation follow-up, 14 December 2026:** the missing authorised acceptance transition is now implemented and verified locally. See [Legal review acceptance](LEGAL_REVIEW_ACCEPTANCE.md) for current behaviour, isolated test evidence and manual approval steps. Actual approval and publication remain pending in the user's Admin Portal; the earlier findings and historical preparation evidence below remain preserved.

**Follow-up, 14 December 2026 at 20:45 UK:** the user subsequently authorised saving the exact candidate. Revision 5 is now the active shared draft, with Revisions 1–4 unchanged. All five parts are present. Publication remains blocked by the recorded Part 5 legal review; learner 1631 still reports `legal_unavailable`, so Send/Copy remain unavailable. No invitation was sent. See `private/contract-readiness-review/revision5-activation/RESULT.md`. The evidence below describes the earlier preparation stage.

Verified 14 December 2026. Shared database access was read-only; no real invitation, approval, publication, schema change or deployment occurred.

Invitation readiness now requires organisation name/address/city/postcode, designated representative identity and valid email, learner identity/contact details, resolved programme/cohort/modules, approved published legal terms and the existing lifecycle/permission/correction safeguards. Organisation employee count and recorded levy status are signing-stage requirements, not independent invitation blockers.

`phase9_api._missing_information` governs both the learner status response and the Send/Copy action. `status_presentation.readiness` now describes the same organisation invitation requirements. The frontend continues using the backend's `canInvite` / `canCopyInvitation` flags; it has no duplicate size/levy gate. Staff signing diagnostics still use `issuance_missing`.

The existing employer draft workflow accepts missing organisation values without changing organisation master records. Existing sourced values remain read-only and require the approved correction workflow. Positive integer validation, separate levy-status/funding-route answers, recipient identity, OTP, published-template checks, PDF freezing, signatures, Line Manager handling and Initial Assessment prerequisites are unchanged.

## Evidence

- 116 of the 126 contract backend tests passed with the standard isolated runner. Its ten revision-history tests initially lacked unmanaged document-template tables in its SQLite fixture. Those ten passed using a private in-memory wrapper that supplies the required fixture tables. No application/test-runner implementation was changed for this setup issue.
- Total backend coverage: 126 tests passed across the two isolated invocations, including invitation security, corrections, legal/PDF/signature protections, assessment prerequisites and immutable revision history.
- 56 frontend tests passed across the employer form and staff/learner Contract of Services components.
- Actual browser rendering verified that missing employee count and levy status are editable after fictional OTP; both are retained in the fictional draft. Existing sourced fields remain protected. The candidate's embedded Part 5 is displayed through 20.11; shared save and publication are disabled. Zero shared API requests were made.
- Read-only learner 1631 verification now reports only `legal_unavailable`. Both organisation fields are still absent in the actual master record. No learner or organisation correction was made.
- Shared draft remains Revision 4. Revisions 1–4 and their content hashes are unchanged; published contract versions remain zero.

## Review artifacts

The ignored local directory `private/contract-readiness-review/` contains:

- `revision5-candidate.json`: validated, versioned Builder content, local only.
- `revision5-complete-terms.txt`: all five embedded contractual parts.
- `revision5-review.pdf`: 19-page fictional draft rendered by the real application PDF renderer; not signable.
- `LEGAL_REVIEW_REQUIRED.md`: source comparisons, proposed decisions/amendments and approval requirements.
- `candidate-verification.json`: checksums, numbered-clause inventory and comparison results.
- `browser-results.json`, browser screenshots and PDF page images.
- `shared-verification-after.json`: unchanged shared draft/history verification.

The supplied original PDF was verified against Drive metadata and retained locally as evidence. No Google Drive link appears in the candidate/PDF or is needed at runtime. Part 5 matches the source after layout normalization; two glued page-number artifacts were removed. Parts 1–4 retain Revision 4 wording, including a historical Part 1 difference that is explicitly pending review. No legal approval or publication is implied by source verification.

The original incomplete generated frontend reference and historical revisions are deliberately preserved. The next candidate has not been inserted into the shared Contract Builder database. Authorised legal/funding decisions and separately authorised shared draft save/publication are still required before invitations become available for the actual learner.
