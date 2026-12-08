# Contract of Services status and readiness matrix

The wizard presents independent, read-only projections of existing contract, invitation, signature and BKSB records. No new persisted contract status or database column is required. The active contract remains governed by `domain.TRANSITIONS`; the status response retains its older `state` field for existing API consumers.

| Persisted contract / evidence | Lifecycle shown | Invitation and delivery | Employer / KBC signature | Initial Assessment |
| --- | --- | --- | --- | --- |
| Requirement absent or `required=false` | Not Required | Not Issued | Not started | Available — Contract Not Required when the central gate allows |
| No contract; required master data missing | Setup Incomplete | Not Issued | Not started | Locked unless per-learner exception |
| No contract; master data ready; no approved terms | Awaiting Legal Approval | Not Issued | Not started | Locked unless exception |
| `draft`; prerequisites ready | Ready to Send | Not Issued or latest invitation state | Not started | Locked unless exception |
| `invited`; no open/verification evidence | Awaiting Employer | Created, Queued, Sent or Failed; delivery tracked separately | Not started | Locked unless exception |
| `invited` with open/verification evidence or `ready_to_issue` | Employer Completing | Opened or Verified when evidenced | Not started | Locked unless exception |
| Pending correction or `correction_pending` | Correction Requested | Latest invitation state | Not started | Locked unless exception |
| `awaiting_employer_signature` | Awaiting Employer Signature | Latest invitation state | Awaiting / not started | Locked unless exception |
| `awaiting_provider_signature` | Employer Signed — Awaiting KBC Signature | Latest invitation state | Signed / awaiting | Available after employer requirements and Line Manager provisioning pass the central gate |
| `completed` | Fully Signed | Latest invitation state | Signature rows show employer and KBC separately; KBC may be Not required | Available when central gate passes |
| Latest invitation expired while `draft` or `invited` | Expired | Expired | Not started | Locked unless exception |
| `cancelled` contract record | Cancelled | Revoked when invitation revoked | Existing evidence retained | Determined independently by central gate |

The current learner step may start a new draft after a cancelled contract; cancellation remains on the historical contract record. `superseded` is historical evidence and is never promoted to a current active lifecycle label. Invitation expiry is absent until an invitation exists. `invitation_delivery_attempted` without a final event is Queued; an unsuccessful final delivery is Failed with Retry Available. The isolated review flow creates a link without sending email and says so explicitly. Opened and Verified require invitation-specific events or verification evidence. A used invitation is shown as Verified; signing progress comes from current-issue signature rows.

Initial Assessment shows Completed only when both English and maths BKSB rows have completed evidence. A per-learner Admin Assessment Override can make assessment available while the contract remains outstanding; it defaults off. Existing started assessment evidence can remain viewable without allowing a new launch. The shared guard remains on BKSB status, launch and account entry points. KBC countersignature is separate from the employer and Line Manager prerequisite.

Readiness always reports Organisation details, designated Employer Representative, learner record, Programme Structure and assigned cohort, approved KBC legal template, outstanding corrections and employer declarations. Each item names its source and authorized admin destination. Declarations are employer-owned and do not block creation of an invitation; they block issuance/signing until the employer completes the workflow. An Eligibility Application may be present as provenance, but no missing Organisation, representative, learner or programme value is filled from it. Refreshing the status reloads current master data into unissued drafts; issued and signed documents retain their pinned evidence.

## Verification, 6 December 2026

- Learner 1629, Mo7 Mo7: read-only local view shows Setup Incomplete, missing Organisation address/city/postcode/size and designated representative, complete learner and programme/cohort, unavailable approved legal template, Not Issued invitation, no signatures and locked Initial Assessment. No business data was edited.
- Database-free contract and BKSB suite: 155 checks passed, including manual and Eligibility-origin prefill, readiness/status projections, all three BKSB guard operations and signing regressions.
- Frontend contract and learner gating: 26 checks passed; TypeScript, changed-file ESLint and Vite production build passed.

No database schema change is needed for this presentation. The approved legal template and missing Organisation information remain operational blockers for learner 1629. The local read-only status GET took about 16 seconds during the screenshot check; this latency was not investigated as part of this change.
