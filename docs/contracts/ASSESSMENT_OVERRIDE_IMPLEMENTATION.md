# Contract assessment access exception — isolated implementation

> Historical implementation record. On 27 December 2026 the Admin control and
> write route were removed, and BKSB Initial Assessment access was decoupled
> from Contract completion. Existing override rows remain immutable audit
> history. See [direct-link access](DIRECT_LINK_ACCESS.md) for the current model.

Verified on 1 December 2026 against `127.0.0.1:55477/contract_phase7_isolated` only. Branch: `contract`. No shared database schema or data was changed.

## Behaviour

- The exception defaults to OFF. Historical learners whose contract requirement is not applicable remain exempt under the existing rollout decision; no override rows are created for them.
- An active exception opens Initial Assessment access only. Contract status, signatures, PDF artifacts, Line Manager account and membership, and invitations remain independent.
- A valid employer signature plus Line Manager provisioning satisfies the normal gate while KBC countersignature remains pending.
- Revocation closes future BKSB launches. An active subject attempt can continue, and completed results remain readable. A completed subject cannot start a new session solely because it was completed earlier.
- The learner wizard distinguishes access granted by exception from actual contract completion. The BKSB status response marks each subject's `contractLaunchAllowed` value so the UI disables new access after revocation while showing existing results.

## Storage and permission

- Only `enrolment."Contract_assessment_access_overrides"` was added to the marked isolated PostgreSQL database, using `schema_assessment_override.sql`. It stores one immutable event per enable/disable decision: learner ID, revision, prior/new state, reason, admin account/email and timestamp. A unique learner/revision constraint and an immutable trigger preserve the full audit trail.
- The existing `Contract_onboarding_requirements` policy and historical layout versions were not changed. No backfill was run.
- `GET` and `PUT /enrolment_api/contracts/admin/learners/{learnerId}/assessment-override/` use the existing contract admin permission: an active staff account with the admin role and Enrolment or Super Admin access. CSRF protection applies. PUT requires `enabled`, `reason`, and `expectedRevision`; stale concurrent decisions return 409.
- The control is shown only for a learner with an applicable persisted contract requirement, within Learner Profile → Contract of Services.

## Verification

- Fictional Learner Profile: `http://localhost:3001/users/360?tab=contract-of-services`. The test exception was enabled and revoked through the normal portal. It is now OFF; its four enable/disable audit events remain visible.
- Browser screenshots: `screenshots/assessment-override-profile-off.png`, `screenshots/assessment-override-confirmation.png`, `screenshots/assessment-override-profile-active.png`, `screenshots/assessment-override-profile-revoked.png`, and the expanded `screenshots/assessment-override-audit-history.png`.
- Isolated PostgreSQL HTTP integration: PASS for default OFF, required reason, admin permission, three BKSB entry points, direct API, concurrency, revocation, active/completed attempts, immutable audit, absence of contract side effects, and the normal employer signature gate with KBC pending.
- Existing Phase 9 PostgreSQL integration: PASS, including historical learner exemption and provider pending BKSB access.
- Backend contract tests: 77 passed. Targeted frontend tests: 35 passed. TypeScript and scoped ESLint passed.

The original legal terms remain incomplete and unapproved. No real invitation was sent, and no production or shared database was modified.
