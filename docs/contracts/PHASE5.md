# Contract of Services — Phase 5 invitation foundation

This phase adds backend **service interfaces only**. No URL is registered, no live employer page is enabled, no email was sent during development, and no shared database schema or data was changed. The locally supplied Employer Agreement PDF remains ignored by Git.

## Phase 4 follow-up: company registration and legal templates

The proposed `Organisations.Company_registration_number` column was removed because no reviewed canonical Organisation field or verification process exists today. A nullable column alone would turn an unverified contract answer into master data and require a shared database change during a restricted phase. The Company Registration Number remains `organisation.company_registration_number` in the contract answers; adding or changing it requires an admin-approved correction. It is retained in the issued snapshot when applicable.

For future canonical storage, business owners should first define which legal entity types must provide a number, how to verify it, and whether multiple Organisation records may share one registration. A later reviewed migration can add a nullable canonical value, verification timestamp/source/evidence and audit trail. Only verified values should flow back from contract corrections to Organisation data. Existing records should remain nullable until assessed. No migration or backfill was performed here.

The existing `TemplateDraft`, `TemplateVersion`, `IssuedTemplate` and `RenderHistory` models provide the versioned storage path for a future admin editor: edit a draft based on a published version, preview the full text, record legal approval, publish an immutable version, then freeze that version and its hash in each issued contract. The Phase 4 `approved_terms` gate still rejects incomplete or unapproved content. The supplied Terms are incomplete and were not published. Fictional test text is confined to tests. The current general document template registry does not yet expose `contract-of-services` for admin publication; that integration and final legal approval remain prerequisites for live issue.

## Invitation lifecycle

1. An active learner may act only on their own scoped contract. An admin must have a live enrolment or super-admin grant. The contract must still belong to the learner's linked organisation, and the intended representative email must match a traced organisation/accepted Eligibility source or an applied correction.
2. `create_or_retrieve` reuses an active invitation for the same recipient. A newly issued invitation returns a share link once. No duplicate Contract or Login Account is created.
3. `send` or `regenerate` issues a fresh 256-bit link secret, revokes all earlier active invitations and sessions, and records an audit event. A resend uses the same Contract and a new invitation. A failed delivery can be retried after the cooldown with a new link.
4. The link is `.../contract-invitation/<invitation-id>#t=<token>`. The fragment is not sent in HTTP request lines or referrers. The future page must clear the fragment immediately and set `Referrer-Policy: no-referrer`; no GET may consume the invitation or reveal draft data.
5. `request_otp` validates the link and sends a six-digit code only to the stored recipient. The code is stored as an HMAC digest, expires in ten minutes, and is never returned in a status payload.
6. `verify_otp` allows at most five incorrect attempts per code. On success it clears the OTP and rotates the link-token hash in the same transaction. The old link and code cannot be replayed. It returns a signed, contract-scoped credential valid for at most fifteen minutes.
   Phase 6 adds `request_resume_otp` and `verify_resume_otp`: after an initial successful verification, an active invitation can issue a new challenge only to the saved representative email. This restores a short-lived session without reactivating the consumed link token. The normal rate and scope checks still apply.
7. `verified_draft` and `save_verified_draft` require that credential and recheck invitation revocation, expiry, recipient, contract, active scope and learner organisation. Save holds row locks while checking and writing. The future API must place the credential in a Secure, HttpOnly, SameSite=Strict cookie and require CSRF protection on writes. Neither the credential nor draft data belongs in a generic status response.
8. `revoke` immediately invalidates the link, OTP and verified session. Natural expiry is based on `expires_at`; no background job or new column is needed.

Rate controls: at most five invitation generations per contract per day, at least one minute between generations; at most five OTP requests per invitation per hour, at least one minute between requests; at most five wrong OTP attempts per code. Every generation, revocation, OTP request/result, delivery result and verified draft save is written to `ContractEvent`. Audit details contain identifiers and outcomes, never tokens or codes.

## Service interface contracts

The functions below are in [`invitation_workflow.py`](../../backend/enrolment_api/contracts/invitation_workflow.py). They are **not mounted as HTTP endpoints**.

| Operation | Inputs | Return and guard |
| --- | --- | --- |
| `create_or_retrieve` | `contract_id`, `learner_id`, `actor_account_id` | Invitation ID/status; a new share link once. Requires learner ownership or authorised admin. Existing link secret cannot be retrieved from its hash. |
| `send` / resend | Same identifiers, `resend=True` for resend | Delivery outcome and invitation ID; fresh token, stored recipient only. No token in result. |
| `regenerate` | Same identifiers | New one-time share link and invitation ID; older invitations revoked. |
| `revoke` | Contract/invitation IDs plus actor and learner | Revoked invitation; scoped permission required. |
| `status` | Contract/learner/actor IDs | Contract and invitation state only; no secrets or draft data. |
| `request_otp` | Invitation ID and link token | Delivery outcome only; code sent to saved recipient. |
| `verify_otp` | Invitation ID, link token and code | Short-lived signed credential; consumes token and code. Future route sets cookie, never JSON body. |
| `request_resume_otp` / `verify_resume_otp` | Invitation ID, then code | Fresh challenge to the stored recipient only, after prior verification; new signed session, old link remains spent. Future route sets cookie, never JSON body. |
| `verified_draft` | Signed credential | Exact contract's revision, answers and provenance after verification. |
| `save_verified_draft` | Credential, contract ID, patch, expected revision | New revision after scope and concurrency checks. Sensitive identity edits still use Phase 4 corrections. |

The compatibility functions in `services.py` now delegate to these guarded interfaces; they no longer return plaintext OTPs or create arbitrary-recipient invitations. Final signature and Line Manager provisioning remain unused in this phase.

## Email copy and transport

Three reusable message builders exist: `invitation_message`, `otp_message`, and the resend variant of `invitation_message`. Subjects are “Your Contract of Services invitation”, “Contract of Services verification code”, and “Your renewed Contract of Services invitation”. The invitation email contains only the contract link and expiry; the OTP email contains only the code and its expiry. The existing Azure mail transport is reused only when configured. Its development fallback can print message bodies, so `_mail` checks configuration first and never calls that fallback with a token or code. Tests mock delivery; no real address was used.

## Verification and remaining blockers

Run `backend/.venv/Scripts/python.exe tools/run_backend_checks.py enrolment_api.contracts.tests enrolment_api.contracts.test_phase4 enrolment_api.contracts.test_phase5`. The 39 tests use in-memory/mocked records and cover learner/admin permissions, ownership, duplicate suppression, token invalidation, OTP success/failure/expiry/limits, scoped session access, draft save/resume and mail failure. No shared DB was contacted for these tests.

Before live use: complete and approve the full legal Terms; build and security-review the admin publication path and employer page; mount reviewed endpoints with CSRF, cookie and response headers; verify mail/URL configuration in a nonproduction mailbox; then run isolated integration tests against the proposed schema. Do not activate signing or submission from this phase's service interfaces.
