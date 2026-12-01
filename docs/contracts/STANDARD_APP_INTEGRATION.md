# Contract of Services in the standard Enrolment application

## Current local run

The normal Django routes and Vite application are running against the marked local PostgreSQL test database. The application uses its usual login, Admin Dashboard, learner wizard, Learner Profile, and `/contract-invitation/:id` route. The preview routes and fixture adapter are not enabled in this run.

The local test database already has the contract schema, an explicitly published apprenticeship wizard layout with the contract step between Policies and Initial Assessments, and a **fictional approved test template**. Its static test OTP and suppressed email delivery are limited to this marked test database. These are not business signing credentials or an approved version of the incomplete original terms.

From the repository root, start the local backend in one PowerShell terminal:

```powershell
$env:FRONTEND_URL='http://localhost:3000'
.\backend\.venv\Scripts\python.exe backend\manage.py runserver 127.0.0.1:8000 --settings=enrollment_service.settings_contract_phase10 --noreload
```

Start the regular frontend in another terminal:

```powershell
$env:VITE_API_TARGET='http://127.0.0.1:8000'
$env:VITE_CONTRACTS_ENABLED='1'
$env:VITE_CONTRACT_SIGNING_ENABLED='1'
Remove-Item Env:VITE_CONTRACT_PREVIEW -ErrorAction SilentlyContinue
npm --prefix frontend run dev
```

Open `http://localhost:3000/login`. The Vite default is port 3000 and strict. If port 3000 is occupied, set `FRONTEND_URL=http://localhost:3001` in the backend terminal and run `.\node_modules\.bin\vite.cmd --host localhost --port 3001 --strictPort` from `frontend` with the same frontend environment variables. The current local session uses port 3001 because port 3000 is occupied. The API is `http://127.0.0.1:8000/` and the local PostgreSQL test server is `127.0.0.1:55477`.

Use the normal application to sign in as test staff, select or create an apprenticeship test learner, and open that learner's profile or the Enrolment Form. The published local wizard layout shows Contract of Services after Policies and before Initial Assessments. The Admin Dashboard has Contracts. Employer invitations open the real contract form and persist to the local test database. The usual step completion rules still apply; filling only the contract does not skip other required onboarding steps.

## Shared database review — no changes applied

The normal backend `.env` points to the shared `neondb` database. A read-only schema inspection found the existing learner, employer, organisation, login, document-template and wizard-layout tables. It found **none** of the nine required contract tables. It also found no published Contract of Services template version and no published wizard layout that exposes the contract step. No DDL, backfill, template publication, layout publication or connection-string change was applied to that database.

The exact additive schema proposal is [`backend/enrolment_api/contracts/schema.sql`](../../backend/enrolment_api/contracts/schema.sql). It creates:

1. `enrolment."Contract_of_services"`
2. `enrolment."Contract_scopes"`
3. `enrolment."Employer_organisation_memberships"`
4. `enrolment."Learner_line_manager_assignments"`
5. `enrolment."Contract_invitations"`
6. `enrolment."Contract_corrections"`
7. `enrolment."Contract_signatures"`
8. `enrolment."Contract_onboarding_requirements"`
9. `enrolment."Contract_events"`

That file also defines the exact foreign keys, uniqueness rules, indexes, checks and immutability triggers. No changes to existing master-data tables or account tables are proposed. Review the complete SQL before approving any shared-database application.

After an approved schema installation, the standard backend remains off until **all** of `CONTRACT_STANDARD_RUNTIME_ENABLED=1`, `CONTRACT_STANDARD_SCHEMA_APPROVED=1`, `CONTRACT_STANDARD_SIGNING_ENABLED=1`, and `CONTRACT_STANDARD_ONBOARDING_ENABLED=1` are explicitly configured. The schema gate checks that all nine tables exist. The prerequisite is limited to learner IDs explicitly listed in `CONTRACT_STANDARD_TEST_LEARNER_IDS`; when unset, no learner is enrolled by this rollout. A contract-enabled wizard layout can be assigned to selected test learners through the existing layout-version assignment mechanism rather than publishing it for all learners. No such flags or assignments have been enabled on the shared database.

The original contractual text remains incomplete at clause 17 and lacks clauses 18–20. It must remain unapproved, and the signing gate will reject it. Completing and approving the legal template, authorising the database schema, selecting test learners, and setting up real email delivery are separate prerequisites for a non-fictional full journey.

## Contracts Admin workspace

In the normal Admin Portal, open `http://localhost:3001/users/contracts` and use **All Contracts** or **Contract Builder**. The list, counts, search, status filters, correction review, invitation history, PDF artifacts and template versions use the isolated PostgreSQL backend in this local run. A completed agreement can start a separate amendment draft; the original issued and signed PDFs remain immutable. A pending amendment does not revoke already satisfied BKSB evidence.

Invitation email delivery is disabled in the isolated local environment. **Send Invitation** records an attempt and returns a one-time local review link to the authorised admin; the page shows **Invitation Not Sent**. In a reviewed standard installation, email submission additionally requires `CONTRACT_EMAIL_DELIVERY_ENABLED=1` and a configured Azure email transport. A provider-confirmed submission is recorded separately from creating an invitation link. Manual resending rotates the invitation token without changing the contract revision. Neither this flag nor the shared schema gate has been enabled for the shared database.
