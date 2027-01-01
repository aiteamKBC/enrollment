# Enrolment Corner

Standalone React/Vite frontend and Django API extracted from `aiteamKBC/LMS_v2`.
Repository: https://github.com/aiteamKBC/enrollment (public).

The service owns application, eligibility, the complete enrolment wizard, staff review,
employer signatures, compliance documents, learning-plan agreement, onboarding meetings
and the first learning-session booking. Courses, lessons, submissions, marking,
attendance and ongoing study remain in LMS. Existing LMS source files were preserved.

## Local startup

Prerequisites: Python 3.14, Node 24/npm, and access to the reviewed PostgreSQL 18
Enrolment Corner database. Existing pinned dependency versions are retained.
The local `.env` files contain credentials and are ignored by Git. The
`.env.example` files contain shareable variable names and placeholders only.

From this repository:

```powershell
python -m venv backend/.venv
backend/.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
npm --prefix frontend ci
if (-not (Test-Path backend/.env)) { Copy-Item backend/.env.example backend/.env }
if (-not (Test-Path frontend/.env)) { Copy-Item frontend/.env.example frontend/.env }
```

Supply the approved Enrolment Corner `DATABASE_URL`, its matching
`ENROLLMENT_DATABASE_HOST`, a local `DJANGO_SECRET_KEY`, and the backend-only LMS
reader settings in `backend/.env`. Keep `frontend/.env` free of database credentials.
The database is Enrolment Corner; never point `DATABASE_URL` at LMS. Existing
team members may keep their ignored `.env` files instead of replacing them.

In separate terminals:

```powershell
backend/.venv/Scripts/python.exe backend/manage.py runserver 127.0.0.1:8000 --noreload
npm --prefix frontend run dev
```

Open http://localhost:3001. The dev server requires port 3001 and stops if it is
already in use. Vite proxies API requests to `VITE_API_TARGET`, normally
http://127.0.0.1:8000. `/health/` is a liveness endpoint; it does not claim database or
Microsoft availability. Existing account passwords are copied; browser sessions and
password-reset sessions are independent. Production must use HTTPS and secure cookies.

In the normal local development server, Contracts and signing are enabled by default.
Only an active staff admin with Enrolment or Super Admin access can use the Contracts
administration API. An explicit `0` in any Contracts flag disables that gate.
Production builds and non-DEBUG backends remain default-off. A published onboarding
layout and its rollout rules still determine which learners receive a contract.

For the manual Programme Structure catalogue, see the
[catalogue API and migration guide](backend/programme_suitability/PROGRAMME_CATALOG.md).

### GCSE evidence on CV/Job Description

Set `GCSE_AI_ENABLED=1` and configure the backend's `OPENAI_API_KEY` on
deployments authorised to send learner certificates to OpenAI for extraction.
The backend sends images of the approved certificate in one vision request
with response storage disabled. It compares the extracted candidate name
locally and applies the grade rules. The default model is `gpt-4.1-mini`;
`GCSE_AI_MODEL` can override it. Uploads are checked automatically, and existing
unread certificates are checked when the learner opens the step. The step shows
the subject and level, or explains what evidence to upload next. It also shows
grades read from GCSE results statements, separately from final certificate evidence.
English and Maths uploads run independently. Upload the file in both fields if
it shows both subjects. Removing evidence from one field keeps the other field’s evidence.
When the name does not match, enrolment administrators can compare the name on
the document with the learner record and confirm or correct the grades against
the original upload. The confirmation is recorded with the reviewer and time.

With AI disabled, the backend reads text PDFs directly. For photos and scanned
PDFs in this mode, install Tesseract 5 and its English language data. The backend
looks on `PATH` and in the standard Windows installation directory.
`GCSE_TESSERACT_PATH` can point to a custom executable.

For CV qualifications in Personal Learning Record, set `CV_PLR_AI_ENABLED=1`
where sending approved CV text to OpenAI is authorised. Text PDFs and DOCX
files use the approved CV extractor. The PLR shows `CV` and the original file
name as the source. `CV_PLR_AI_MODEL` can override the `gpt-4.1-mini` default.
The PLR shows CV-sourced entries for the most recent approved upload. Removing
that file returns to the previous approved CV if one is available. A repeat
scan returning no entries retains qualifications already saved for that same CV.

## Environment

| File / variables | Purpose |
| --- | --- |
| `backend/.env`: `DATABASE_URL`, `ENROLLMENT_DATABASE_HOST` | Enrolment Corner PostgreSQL; both Django DB aliases use this target |
| `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS` | Service identity and host configuration |
| `FRONTEND_URL`, `CSRF_TRUSTED_ORIGINS`, cookie settings | New frontend origin, invitation links and request protection |
| `AZURE_STORAGE_*`, storage-container names | Existing private documents and evidence references |
| `AZURE_MAIL_*` | Invitations/password resets; mail is disabled in the prepared local environment |
| `MICROSOFT_GRAPH_*` | First-session/onboarding booking and case-owner availability |
| `MICROSOFT_SSO_*` | Optional sign-in registration; register the new callback separately |
| `INCLUSION_SSO_*`, `SUPPORT_TICKETS_DATABASE_URL` | Optional support/inclusion integration |
| `LMS_URL`, `LMS_HANDOFF_URL`, `LMS_HANDOFF_SECRET` | Study destination and signed handoff |
| `LMS_READONLY_DATABASE_URL`, `LMS_READONLY_PROJECT_ID`, `LMS_READONLY_BRANCH_ID`, `LMS_READONLY_DATABASE_NAME` | Backend-only Programme Structure LMS reader; use the approved `enrolment_modules_reader` connection for LMS project `green-term-97168878`, branch `br-raspy-sky-abvs8lq9`, database `neondb` |
| `CONTRACT_STANDARD_RUNTIME_ENABLED`, `CONTRACT_STANDARD_SCHEMA_APPROVED`, `CONTRACT_STANDARD_SIGNING_ENABLED`, `CONTRACT_STANDARD_ONBOARDING_ENABLED` | Default to 1 in local DEBUG only; explicit values override; production defaults off |
| `frontend/.env`: `VITE_API_TARGET`, `VITE_LMS_URL` | Local API proxy and browser study destination; never put credentials in Vite variables |
| `VITE_CONTRACTS_ENABLED`, `VITE_CONTRACT_SIGNING_ENABLED` | Optional explicit frontend overrides; local Vite development defaults on, production build defaults off |
| `integrations/.env` | Receiver credentials for the existing LMS database; load only into the receiver process |

The LMS reader checks the configured source identity and requires a read-only
transaction under `enrolment_modules_reader`. Without the approved reader URL,
manual LMS previews and automatic checks report unavailable; Programme Structure's
Enrolment-owned catalogue remains available. No LMS credentials belong in Git or
the frontend.

### Contracts schema

The reviewed shared Enrolment Corner database already contains the Contracts
tables. A newly created database needs the existing Enrolment and login schema
first, followed by the reviewed Contracts SQL in
`backend/enrolment_api/contracts/schema.sql`,
`schema_external_documents.sql` and `schema_assessment_override.sql`.
These are SQL schema requirements, not Django migrations. Have the database
owner review the target and schema before applying them; local startup does
not install or alter these tables. The Contracts runtime gate also checks
that its required tables are present.

### Automatic LMS checks

Manual Sync Now works through the web application. For programme-level automatic
checks, run this separate server-side process with the same backend environment:

```powershell
backend/.venv/Scripts/python.exe backend/manage.py run_lms_catalog_sync --poll-seconds 60
```

Keep it running under a process supervisor when automatic checks are required,
including when no administrator has a browser open. Automatic sync is disabled
for each programme until an authorised administrator configures it; the worker
does not enable it. Redis can accelerate cache and Channels traffic but is not
required for ordinary local pages. Document delivery, invitations and Teams
booking require the corresponding Azure, mail and Microsoft Graph settings.

The prepared handoff URL is deliberately empty until the receiver is deployed.
`backend/.env` and `integrations/.env` contain the matching generated signing secret.
An unconfigured/failed handoff displays an error and does not claim a successful transfer.

## Database ownership and import

`database/schema.sql` is a reproducible schema bootstrap with no learner rows.
`database/relations.json` lists its relations. The legacy SQL models are unmanaged:
ordinary Django `migrate` is not a replacement for this bootstrap.

For a new empty service database only:

```powershell
backend/.venv/Scripts/python.exe tools/bootstrap_database.py
backend/.venv/Scripts/python.exe tools/bootstrap_database.py --apply
```

Do not bootstrap again on the prepared Enrolment Corner database. The bootstrap refuses
existing service tables. Use reviewed incremental migrations for subsequent changes.

The initial copy includes the source enrolment schema and the login, learner identity,
catalogue, learning-plan and booking dependencies it needs. Source table names and
stable identities are retained; existing lowercase Enrolment Corner tables remain separate.
Only onboarding/first-session calendar rows are copied. Active login sessions, password
reset tokens, personal-calendar credentials and unrelated study history are not copied.
Referenced Azure blobs stay at their existing locations; their bytes were not duplicated.

The source trigger that propagates learner lifecycle changes into **study reviews** is
excluded from this service's schema; the original LMS trigger and data remain intact.
Module shifts that move study progress also stay in LMS; those endpoints return an explicit
`LMS_STUDY_REQUIRED` response here. Preparing the initial learning plan remains available.

The completed snapshot contains **486,091 rows across 73 relations**. All **12 pre-existing
target tables** were verified unchanged by row count and fingerprint. The filtered
onboarding-event sequence was aligned after import so new bookings cannot reuse copied IDs.
`database-copy-result.json` records the independent read-only verification. The native
transaction committed successfully; the old planning connection expired afterward, so
verification was repeated independently instead of rerunning the import.

`database/reference-schema.sql` adds a small Aptem status cache used to preserve withdrawn
learner status. It contains **423 linked IDs/statuses**, without the source study history.
The initial bootstrap includes its schema. From this original extraction workspace,
`python tools/refresh_aptem_reference.py --apply` refreshes the scoped reference rows;
the tool reads LMS without writing to it and verifies the selected target. Future Aptem
status changes need this refresh or an agreed integration; the snapshot is not live sync.

`tools/copy_database.py` is an initial extraction utility, requiring the original checkout
and private source/target configuration. It refuses relation-name conflicts, reads a
consistent source snapshot, takes a private target backup, and restores with native
PostgreSQL tools in one transaction. Row counts, foreign-key/unique constraints and
fingerprints of pre-existing target tables are checked before commit. It is not a
continuous synchronizer. Private dumps, SQL data and credentials must remain outside Git.
The non-sensitive copy plan/result files record scope and verification.

## Handoff to the existing LMS

The learner's **Continue to LMS** action uses the existing first-session readiness rule.
The backend derives the learner from the signed-in session; it does not accept a caller's
chosen learner ID. A timestamped HMAC request sends that learner's enrolment, documents,
initial learning plan, identity and onboarding bookings to a separate receiver.

Deploy the receiver beside LMS, using the same reviewed source artifact, without replacing
the current LMS application. Its process loads only `integrations/.env`. Apply the additive
`integrations/lms-receiver.sql` receipt ledger to the verified LMS database after the normal
backup/review gate, then run:

```bash
cd backend
daphne -b 127.0.0.1 -p 8002 enrollment_service.receiver_asgi:application
```

Put the receiver behind a private HTTPS route ending `/handoff`; set that URL in the
enrolment backend. Service runtime can use
`daphne -b 127.0.0.1 -p 8000 enrollment_service.asgi:application` behind the frontend proxy.
Supply environment files through the process manager; neither ASGI module loads the
receiver's environment automatically.

The receiver checks signatures, timestamps, table/role/learner ownership and database host.
Transfers are transactional and retryable. A receipt prevents a retry from overwriting
later study changes. Existing active learners are preserved. Conflicting stable IDs,
login identities or missing catalogue dependencies return a conflict for staff review;
they are never silently reassigned. LMS sign-in remains separate; this is not cookie SSO.

The receiver migration and live handoff have **not** been applied to the original LMS.
Production cutover also needs a final enrolment-data reconciliation and one agreed writer
for new enrolments. Source code preservation does not make two databases continuously sync.
Use the standard reviewed deployment from merged main. Publishing this extracted source
does not deploy the service or change the existing LMS installation. Credentials and
private database copies are excluded from the public repository.

## Checks

```powershell
npm --prefix frontend run type-check
npm --prefix frontend run lint
npm --prefix frontend run build
npm --prefix frontend run test:teams
npm --prefix frontend test -- src/pages/users src/pages/apprenticeship-application src/pages/learner/onboarding src/pages/learner/welcome src/pages/learner/compliance src/pages/learner/first-session src/pages/continue-lms src/lib/enrollmentAccess.test.ts --maxWorkers=2
backend/.venv/Scripts/python.exe tools/run_backend_checks.py enrollment_service.tests enrolment_api
```

The backend unit runner loads no `.env`, uses memory-only databases and blocks sockets.
Local PostgreSQL integration runners require the private cluster's `data_directory` to
match exactly and use synthetic fixtures. They never target the configured live database.
See `VALIDATION.md` for commands, results and limits. Native PostgreSQL tools, dumps,
logs, browser screenshots and private test configuration are excluded from the repository.

Shared backend modules are retained where the original enrolment workflows import them;
the public URL allowlist, frontend routes and onboarding-only booking guard define the
service boundary. `source-manifest.json` records source provenance. Extraction helpers
are development tools; the application does not import files from the original checkout.

## Meeting workflow development testing

See [the development manual-testing guide](docs/DEVELOPMENT_MANUAL_TESTING.md)
for Migration 0008, explicit environment gates and scoped local worker commands.
The shared Neon branch named `production` is currently development/testing; a
GitHub merge is not authorization to deploy or start Outlook processing.
