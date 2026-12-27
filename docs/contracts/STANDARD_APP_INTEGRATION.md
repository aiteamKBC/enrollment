# Contract of Services in the standard Enrolment application

> Historical rollout runbook. New employer invitations now use an HTTPS
> possession link and do not require an OTP. Initial Assessments no longer
> depend on Contract completion or an Admin override. The local HTTP commands
> below describe the original rollout and must not be used to test new direct
> invitation links. See [direct-link access](DIRECT_LINK_ACCESS.md).

## Development database and rollout

The normal Django application uses the existing `backend/.env` connection to the Enrolment Corner Neon project (`frosty-hall-78301843`), branch `br-wild-rain-aqcd99bk`, database `neondb`. The Neon branch is named `production`, but it is the team's current development database. Do not change the connection string or rerun the contract schema installation for this rollout.

The current default apprenticeship Enrolment Form Builder layout is **v27**. It contains the native **Contract of Services** step immediately after **Policies** and before **Initial Assessments**. Admins can edit its placement through the normal Builder at `/users/wizard-builder`; while the rollout is active, publishing a default layout that hides the required step is refused. Version 26 and older layouts remain stored. Explicit layout assignments and submitted or checkpoint-pinned versions continue to take precedence.

When the contract step was first published, the server recorded `contractRollout.minLearnerId = 1612` and `contractRollout.legacyVersion = 26` in the layout. New apprenticeship learner IDs at or above that boundary receive a persistent contract requirement. Existing unassigned learners below the boundary continue to resolve v26; pinned learners retain their own version. Commercial learners do not receive the step. Later Builder publications preserve the boundary. `CONTRACT_STANDARD_TEST_LEARNER_IDS` is no longer used for the normal rollout.

## Start the normal application locally

Use the existing development `backend/.env`; it must already target the Neon database above. From the repository root, start Django in one PowerShell terminal. The flags enable the **local process only** and remain off by default in production:

```powershell
$env:FRONTEND_URL='http://localhost:3000'
$env:CONTRACT_STANDARD_RUNTIME_ENABLED='1'
$env:CONTRACT_STANDARD_SCHEMA_APPROVED='1'
$env:CONTRACT_STANDARD_SIGNING_ENABLED='1'
$env:CONTRACT_STANDARD_ONBOARDING_ENABLED='1'
$env:CONTRACT_EMAIL_DELIVERY_ENABLED='0'
$env:BKSB_ENABLED='false'
.\backend\.venv\Scripts\python.exe backend\manage.py runserver 127.0.0.1:8000 --noreload
```

Start the normal Vite application in a second PowerShell terminal:

```powershell
$env:VITE_API_TARGET='http://127.0.0.1:8000'
$env:VITE_CONTRACTS_ENABLED='1'
$env:VITE_CONTRACT_SIGNING_ENABLED='1'
Remove-Item Env:VITE_CONTRACT_PREVIEW -ErrorAction SilentlyContinue
npm --prefix frontend run dev -- --host localhost --port 3000 --strictPort
```

Open `http://localhost:3000/login` and sign in using an existing authorised development account. If those ports are occupied, select free ports and keep `FRONTEND_URL`, `VITE_API_TARGET`, the Django port and the Vite port consistent. The verified local run uses frontend `http://localhost:3002` and backend `http://127.0.0.1:8002`.

The normal Admin Portal provides **Contracts** at `/users/contracts` and **Enrolment Form Builder** at `/users/wizard-builder`. An authorised admin can open a new apprenticeship learner's wizard at `/users/<learner-id>/wizard/contract-of-services`. Learners see the same step in their normal onboarding sequence once preceding required steps are complete. They review this step before Initial Assessments; outstanding Contract signing remains visible and does not count as a completed contract.

## Completion blockers recorded at the original rollout

Publishing the wizard does **not** approve or publish the contract legal template. At the original rollout, the terms lacked the remainder of clause 17 and clauses 18–20, so the step could not offer an invitation. Check the current approved template before live issue. BKSB access is now independent of Contract signing; the historical per-learner assessment exception has no active write route and never marks a contract complete.

Complete Programme Catalogue and cohort data are also needed before a real contract can be generated for each supported programme. Programme name, cost, duration and planned dates must resolve from the applicable Programme Structure and cohort; missing values must be reviewed by staff rather than invented. The prior verification found matching local Catalogue configuration for `ME_L4` only; `PCP_L6`, `MM_L6` and `APM_L4` still need appropriate programme and cohort configuration. Verify the current Catalogue before each full journey.

Real employer invitation delivery requires separate email configuration and `CONTRACT_EMAIL_DELIVERY_ENABLED=1`. Do not enable it for local verification. Likewise, `BKSB_ENABLED=false` prevents launching live BKSB assessments during review. The incomplete legal terms must remain unapproved until the missing wording is supplied and authorised.

Production defaults remain disabled: without the explicit backend and frontend flags above, the contract runtime, onboarding prerequisite, signing routes and normal Contracts UI are not enabled. Learner layout resolution also falls back to pre-rollout v26 when the contract backend runtime is off. The published v27 database layout alone does not activate those features in a production deployment.
