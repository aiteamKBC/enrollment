# Phase 2B — Programme ILR persistence preparation

**Subsequent rehearsal completed:** The approved disposable PostgreSQL 18 run on `127.0.0.1:55550` passed. See [the isolated rehearsal report](ILR_PHASE_2B_ISOLATED_REHEARSAL.md) for actual schema, tests, rollback and browser verification. The text below records the earlier preparation and blocked `55432` attempt.

**Branch:** `feature/ilr-programme-aims`. **Status at preparation:** implementation prepared for architecture and isolated database review. No existing database has been migrated or changed. Programme ILR persistence was disabled by default.

## Prepared implementation

- `programme_suitability/ilr_template_models.py` and migration `0032_programme_ilr_templates.py`: four additive managed tables linked to the existing `CatalogProgramme`. The migration contains PostgreSQL triggers for sealed version/aim/event immutability, cross-version parent refusal, programme/component cardinality at seal, and refusal to commit an unsealed version. Reverse is refused if any of the four tables has data. No existing model or data is altered.
- `ilr_reporting/template_rules.py`: canonical snapshot includes SOF, ACT and LDM defaults, normalises unordered records and strips editor-only IDs. Component order is retained; the reviewed UTF-8 JSON SHA-256 is deterministic.
- `ilr_reporting/template_repository.py`: transactional draft save, server-checked revision, atomic publication, persisted idempotency key, immutable version reads, pinned source checksums and deterministic effective-date selection. It has no learner writes.
- `ilr_reporting/template_views.py` and URL routes: programme-scoped read, draft PUT, publish POST and immutable version GET. Viewing, editing and publishing are checked independently; publication is limited to platform admin or Django superuser/explicit permission. Actors are server-derived. The routes return 503 unless `ILR_TEMPLATE_PERSISTENCE_ENABLED` is deliberately enabled.
- `frontend/src/features/ilr-reference/template.ts`: typed persistence API contracts prepared. The approved `IlrConfiguration` screen is unchanged; its save/publish controls remain unavailable until connected tests and activation review.
- `ilr_reporting/postgres_isolated_settings.py`: approval-gated local-only PostgreSQL settings. It uses no existing `DATABASE_URL`, `.env` or shared database alias.

## Tests and review status

Database-free: 16 template rules tests and 3 API permission/gate tests passed. Frontend ILR Configuration tests: 3 passed. TypeScript check and focused ESLint passed. `MigrationLoader(None)` found the proposed `0032` leaf after `0031`, with no model state drift. All six pinned public 2026/27 artifacts matched their manifest SHA-256 values. Git diff whitespace check passed.

**Prepared, not run:** PostgreSQL tests cover draft save/reload, incomplete/invalid records, publication, snapshot round-trip, SOF/ACT/LDM preservation, version/aim/event immutability, concurrent saves and publication retries, cross-version parents, missing components, effective-date selection, catalogue archive/hard-delete behaviour, and populated rollback refusal. A separate migration test checks `0031` baseline, empty reversal and forward reapplication. These tests require the approved `ilr_phase2b_disposable` target.

## Isolation proposal and remaining gates

The exact proposed test target is a new local PostgreSQL container bound only to `127.0.0.1:55432`, user `ilr_phase2b`, bootstrap DB `ilr_phase2b_anchor`, test DB `ilr_phase2b_disposable`, `public` search path. Only Django auth/contenttypes and `programme_suitability` are installed in the isolated settings. The test runner creates the managed catalogue through the full `0001`–`0031` migration chain before `0032`; it does not rely on manually named empty tables. Existing unmanaged learner/enrolment/curriculum tables and out-of-band SQL are outside this focused baseline and require a separate synthetic full-app regression environment. The container must be newly created and its target verified before starting the test runner.

An approved development database has still not been named. Its actual PostgreSQL version, `public` schema ownership, search path, `django_migrations` state, table/function name collisions and unmanaged-table dependencies must be inspected read-only before any existing-environment migration. The isolated PostgreSQL tests and migration rehearsal have **not** been run. The UI and persistence gate must stay disabled until they pass. Learner Profile — Edit ILR remains out of scope. No commit, push or merge was made.

## Approved rehearsal attempt — blocked by reserved port

The user approved this exact local target. Read-only Docker inventory found no container with the proposed name and no listener on `55432`. Docker had a local `postgres:18` image. Creation then failed before PostgreSQL started because Windows has an IPv4 exclusion range **55387–55486**, which contains the approved port `55432`. Docker removed the failed container; its temporary ignored secret file was removed. No PostgreSQL database was created, connected to or migrated. No alternate port or existing service was used. The rehearsal requires a separately approved port outside the exclusion range, followed by a fresh name/port check.

`127.0.0.1:55550` is a proposed replacement only: the current read-only port check found no listener and it is outside the listed exclusion ranges. It has **not** been approved or used.

**Subsequent approval:** the user approved `127.0.0.1:55550` with the remaining isolation details unchanged. The earlier `55432` proposal and blocked attempt above are historical. Reconfirm the new port and container identity before migration.
