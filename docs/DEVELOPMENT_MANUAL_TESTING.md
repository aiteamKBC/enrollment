# Development application and manual testing

The Neon branch named `production` is currently the shared **development/testing**
database, not a final production deployment. The original 18 steps and approved
three-participant acceptance remain complete. No live acceptance was repeated.

Migration `personal_calendar.0008_manager_progress_review` is now applied on
`frosty-hall-78301843 / br-wild-rain-aqcd99bk / neondb`. The application remains
undeployed. Do not run older reservation-writing binaries against this schema.

## Configuration

All six `PERSONAL_CALENDAR_*_ENABLED` values are `true` in the ignored local
`backend/.env`: `RESERVATIONS`, `OUTLOOK_HOLDS`, `OUTLOOK_WRITES`,
`OUTLOOK_FINALISATION`, `OUTLOOK_INVITATIONS`, `MANAGER_REVIEW`.
The shared source and `.env.example` default every flag to `false`. Set explicit
booleans for the intended environment; incoherent dependencies fail at startup.
Pause external writes with `PERSONAL_CALENDAR_OUTLOOK_WRITES_ENABLED=false` and
restart the API/worker. To disable the workflow, set all six to `false` and restart.
These settings do not install or start a worker and do not create any meetings.

The current local API was restarted with compatible code and passed `/health/`.
Full-column, non-matching-row ORM reads were verified for learners, staff,
Training Plan documents, occurrence/reservation records and catalogue assignments.

## API and frontend

From the repository root in PowerShell:

```powershell
Set-Location 'F:\Projects\The new Enrolment\enrollment'
.\backend\.venv\Scripts\python.exe backend/manage.py runserver 127.0.0.1:8000 --noreload
```

Run the API command only if the prepared API is not already listening on port 8000.
Stop a foreground API with **Ctrl+C**. To stop the API started during preparation:

```powershell
Stop-Process -Id (Get-Content .\private\development-api-listener.pid)
```

In another terminal, if Vite is not already running:

```powershell
npm --prefix frontend run dev
```

Open `http://localhost:3001`; stop that frontend terminal with **Ctrl+C**.

## Staff and application prerequisites

Assign real staff yourself through Programme Structure: group Skills Coach for
Marketing MCM/PR; exact delivery Tutor for APM/PCP MCM and module-specific PR.
PCP/APM group Coach remains optional. Existing active-role/login and UUID checks
remain authoritative. No real assignments were made automatically. Missing or
ambiguous ownership stays unbookable; no fallback is selected. Actual staff
mailbox/Teams eligibility must be checked within the authorized testing scope.

The unchanged workflow requires full schedule selection, fresh availability,
Manager approval and both learner/Manager signatures on the applicable Training
Plan version before finalisation. The original strict 48-hour deadline never
pauses for administrative work. Existing confirmed/history records and academic,
RPL, document issuance/approval/signature requirements remain protected.

## Scoped local worker ? prepared, NOT started

There is no background timer installed. No existing learner is processed
unrestrictedly. Use the real reservation UUID returned by the application's
complete-schedule save. The new option scopes BOTH expiry and all hold/finalisation/
Teams/invitation lifecycle claims to that one UUID, while conflict validation
continues to check other relevant commitments normally.

Read-only status (does not expire records or call Graph):

```powershell
$reservationId = '<one authorized manual-test reservation UUID>'
.\backend\.venv\Scripts\python.exe backend/manage.py expire_meeting_reservations --reservation-id $reservationId --diagnostics
```

The commands below CAN create/update/delete Outlook events and send native
invitations. Do not start them until those live writes are separately authorized
for your manual-test accounts and reservation. No such worker was started here.

One bounded processing invocation:

```powershell
.\backend\.venv\Scripts\python.exe backend/manage.py expire_meeting_reservations --reservation-id $reservationId --batch-size 200 --max-batches 10 --hold-limit 20
```

Start an interactive local loop after that authorization:

```powershell
while ($true) {
    .\backend\.venv\Scripts\python.exe backend/manage.py expire_meeting_reservations --reservation-id $reservationId --batch-size 200 --max-batches 10 --hold-limit 20
    if ($LASTEXITCODE -ne 0) { throw 'Worker stopped. Inspect the operation diagnostics before resuming.' }
    Start-Sleep -Seconds 60
}
```

**Shutdown:** press **Ctrl+C in that worker terminal**. No task/service survives the
terminal. Durable operation identities, leases and uncertain-write reconciliation
remain in PostgreSQL; never reset them or blindly resend invitations after a stop.
The existing command supports original-deadline expiry, safe temporary-hold cleanup,
final booking, Teams creation and attendee synchronization using the existing saga.
Idle/no-due runs make no Graph requests. It is due-state processing, not calendar
polling. Never omit `--reservation-id` for narrowly authorized manual testing.

## Database recovery and verification

Fresh verified Neon snapshot: `snap-blue-mouse-aqqcl2ql`, source branch
`br-wild-rain-aqcd99bk`, created 12 December 2026 11:18:20 GMT.
A full 88,836,068-byte custom-format backup and SHA256/manifest are retained under
ignored `private/0008-development-activation/`. Do not commit those files.

The verified plan was 0008 only. Old workspace API writers were drained; checks
rejected active/unrecognized clients (transaction-free idle PgBouncer server
backends were distinguished from application writers). The migration used the
verified direct endpoint with 5-second lock and 120-second statement timeouts.

All 148 inspected regular-table identities/permissions were unchanged; all 147
non-migration-table record fingerprints were unchanged. Only the expected JSONB
NOT NULL column and its PostgreSQL NOT NULL constraint were added. No persistent
database default, table relocation, index rebuild, record backfill or search_path
change. Migration history added only 0008. Counts remain 13 MCM / 6 PR / 0
reservations. Existing 11 MCM entries needing rescheduling were not moved.

## Manual push/merge readiness

No commit, push, merge, deployment, feature activation on another environment,
real assignment or new Outlook operation was performed. The approved local
configuration is untracked/ignored; shared defaults remain disabled.

Review and include the new implementation modules, tests, source configuration,
example configuration and docs in your own commit. Private evidence/backups and
actual `.env` files are ignored. The committed version-mismatch fixture is
sanitized; historical literal values remain private. Configured-secret scanning
found no matches in pending code/docs.

The local `origin/main` ref matches the remote checked during this task. The
committed branch is 2 commits ahead / 4 behind; a hypothetical merge including the
working changes reported no textual conflicts and did not change the actual index,
create a commit or merge. You must perform the integration yourself; the final
merged artifact has not been tested here.

GitHub API reported no Actions workflows. Repository-local deployment manifests
were not found. Webhook inspection returned 404/unavailable; external GitHub App/
hosting-provider auto-deploy settings cannot be certified from this session.
Check those repository/provider settings before your push/merge. The existing
19,376 tracked dependency-backup files are already on main, not introduced here;
new dependency-backup directories are now ignored. No unrelated bulk removal.

Deployment, production-host scheduler, release SLA/performance and monitoring
remain a separate future decision, not unfinished implementation steps.
