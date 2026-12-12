# Completed development implementation and database preparation

12 December 2026 ? Enrolment Corner development/testing database.

- Applied only `personal_calendar.0008_manager_progress_review` to
  `frosty-hall-78301843 / production / br-wild-rain-aqcd99bk / neondb`.
- Verified fresh Neon snapshot `snap-blue-mouse-aqqcl2ql`, full 88,836,068-byte
  custom-format backup and manifest/SHA256 before migration. Recovery artifacts
  are ignored under `private/0008-development-activation/`.
- Drained four old local API processes. Writer check stopped before any migration
  until the remaining session was identified as an idle, transaction-free
  PgBouncer server backend. Active/unrecognized clients remained a hard stop.
- Applied the unchanged reviewed migration with bounded locks/timeouts. Verified
  all 148 regular-table identities/ACLs, 147 non-migration data fingerprints and
  only one migration-history addition. `manager_review` is JSONB NOT NULL with no
  persistent DB default. Counts remain **13 MCM, 6 PR, 0 reservations**.
- Six gates enabled locally through ignored `.env`; strict explicit environment
  parsing and coherent dependencies added, all shared defaults remain OFF.
- Read-only ORM compatibility checks passed for learners, staff, documents, both
  meeting types, reservations and catalogue groups/deliveries. API health HTTP 200.
- Existing worker extended with `--reservation-id` scope for both expiry and saga
  claims. No worker/timer was started. No unrestricted existing-learner processing.

Validation: **220 isolated backend tests passed in 349.039s**, **63 frontend tests
passed**, **TypeScript passed**, **production build passed in 10.43s** and migration
consistency check reported no model changes in all three relevant apps.
The first broad run exposed legacy JSON-only tests using fake learner IDs under
normalized storage. Those fixture classes now select legacy mode explicitly;
real normalized FK/learner checks, approval/signature gates and production logic
were not weakened. The complete backend rerun passed.

Configured-secret scanning found no matches in pending code/docs. Local `.env`,
private reports and backups are ignored; the committed mismatch fixture is
sanitized. The 19,376 tracked dependency-backup files are already on main and were
not introduced/removed here; additional backup directories are now ignored.
Latest remote main was checked; committed branch is 2 ahead / 4 behind. A temporary
index was used only for hypothetical merge analysis, leaving the real index and
branch untouched. Review the final private merge-readiness result for the complete
working tree. GitHub API reports no Actions workflows; webhook visibility was
unavailable (404), so verify external GitHub App/provider deployment settings before
manual push/merge. No claim that an unperformed merged artifact has been tested.

Manual prerequisites: assign real staff through Programme Structure, then authorize
any new Outlook operations before running the worker scoped to your test reservation.
No automatic assignments, new Outlook events/invitations, permission changes, LMS
writes, deployment, commit, push or merge occurred. The original acceptance ledger
remains at 11 attempts with the original two uncertain attempts preserved.

[Exact startup/shutdown and manual-testing commands](DEVELOPMENT_MANUAL_TESTING.md).
Future deployment, its host scheduler, performance SLA and monitoring remain a
separate operation; they are not new implementation phases.
