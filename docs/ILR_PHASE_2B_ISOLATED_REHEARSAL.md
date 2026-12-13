# Phase 2B isolated PostgreSQL rehearsal

**Branch:** `feature/ilr-programme-aims`. **Scope:** Programme ILR Configuration persistence only. The normal application persistence gate remains off. No existing database, learner record, connection string or production setting was changed. No commit, push or merge was made.

## Isolation evidence

- A new container named `ilr-phase2b-disposable` used the local `postgres:18` image pinned to digest `sha256:74935e72241653ca55e0414067e6d8763aceb8a810eb51b452253ec3dcfc4336`. PostgreSQL reported **18.6**. Its sole published mapping was `127.0.0.1:55550` to container port 5432. Data lived on a 1 GB container tmpfs at `/var/lib/postgresql`; no host volume was mounted.
- The approved bootstrap database was `ilr_phase2b_anchor`, and the only application test database was `ilr_phase2b_disposable`, owned by `ilr_phase2b`. A new, private random identity marker was inserted into the test database. The dedicated Django settings module requires the approval flag and marker, permits only the `default` alias, fixes the host, port, database, user and `public` search path, and checks database identity and PostgreSQL major version on every new connection before application queries. Credentials and marker values are not in the repository or this report.
- Container name and database port were free before creation. Local browser ports `8765` and `3002` were also free; `3001` was occupied and left untouched. The browser harness used only localhost routes, a synthetic staff identity and an empty Vite environment directory. It was removed after verification. The normal application route retains `ILR_TEMPLATE_PERSISTENCE_ENABLED=False` unless deliberately enabled in a separately approved deployment.
- The focused isolated settings install only Django auth, contenttypes and `programme_suitability`. Existing unmanaged learner, enrolment and curriculum tables, out-of-band SQL and real application login middleware are absent. This rehearsal establishes the managed migration and programme persistence behaviour, not a full application database upgrade.
- After verification, the exact container ID, purpose label, localhost port mapping and tmpfs were checked again. The container was stopped and removed by Docker's `--rm` policy; port `55550` is no longer listening. The ignored temporary password/marker and generated SQL files were deleted from the workspace.

## Baseline and migration

The actual managed migration chain ran from zero through `contenttypes` 0002, `auth` 0012 and `programme_suitability` 0031. The `django_migrations` recorder showed 31 programme migrations before 0032. The existing `public.programme_suitability_catalogprogramme` table was present and owned by `ilr_phase2b`; no fake migration was used. Generated 0032 SQL was inspected before application (44 lines, SHA-256 `f938360f98fd3f2f7bd819c26347a30d0935094e58b6c3b82f92fd33d985ea16`), together with the migration's `RunPython` PostgreSQL trigger SQL, which `sqlmigrate` does not expand.

Migration `0032_programme_ilr_templates` applied successfully. The recorder then showed `programme_suitability:32`, `auth:12`, `contenttypes:2`. All checked tables, including the existing catalogue, were owned by `ilr_phase2b` in `public`:

| New table | Purpose |
|---|---|
| `ilr_programme_template_draft` | One revisioned working copy per catalogue programme and collection year. |
| `ilr_programme_template_version` | Sealed, hashed publication snapshot and pinned reference releases. |
| `ilr_template_aim` | Relational programme and component aim membership within one version. |
| `ilr_template_event` | Append-only draft and publication audit. |

PostgreSQL catalog inspection found the four expected active guards: `ilr_template_version_guard`, `ilr_template_version_committed`, `ilr_template_aim_guard`, and `ilr_template_event_guard`. The generated SQL contained the reviewed keys, foreign keys, unique/check constraints and indexes. The pre-existing catalogue table was not altered by 0032.

## Verification results

- **PostgreSQL persistence and migration:** 10 tests passed. They cover incomplete and invalid draft handling, save/reload, optimistic revision rejection, atomic publication with forced failure after version and aim insertion, persisted idempotency, two-connection concurrent saves and publication retries, immutable sealed versions and aim membership, direct database rejection of extra aims and cross-version parents, programme/component cardinality, append-only audit updates/deletes, SOF/ACT/LDM snapshot round-trip and deterministic hashes, effective-date selection, catalogue archive protection and hard-delete refusal.
- **Rollback:** With empty 0032 tables, the actual migration executor reversed to 0031, confirmed the catalogue remained and the new table disappeared, then reapplied 0032. The reverse guard refused a populated migration so published or audit history cannot be silently destroyed. The failed-publication test confirmed no partial version, aim or publication event survived its transaction.
- **Browser to real isolated API:** The approved `IlrConfiguration` React component loaded a synthetic programme draft through GET, changed its effective end date, saved through a CSRF-protected PUT, reloaded the persisted value, passed server preflight, published through POST (201), reloaded version history and opened the immutable version snapshot. A final direct database read found draft revision 2, the changed date, one sealed version, two aim rows, one publication event and a matching recalculated snapshot SHA-256. The actor was derived from the isolated synthetic identity.
- **Other checks:** 37 database-free backend template, contract and reference tests passed, including permission gates, pinned source checksums, financial and hours dependencies, ACT timing and apprenticeship lifecycle cases; 4 focused frontend tests passed; TypeScript and focused ESLint passed; and `git diff --check` passed. The database-free test process emitted a non-failing curriculum cache warm warning because its in-memory SQLite test settings lack the unrelated unmanaged `programmes` table.

## Changes and boundaries

The guarded backend persistence repository, four-table migration, PostgreSQL triggers and typed frontend API contracts were prepared earlier. This rehearsal added the fail-closed local settings identity check, disposable-only URLs and synthetic identity middleware, a failed-publication rollback test and UI wiring for draft save/reload, reviewed publication and version history. A browser-only temporary harness was removed after the test; no disconnected application page was added. The normal feature gate stays disabled.

The isolated database has no legacy unmanaged tables or out-of-band SQL. Before any existing environment is upgraded, its PostgreSQL version, schema ownership, migration recorder, unmanaged dependencies and SQL object collisions still require a separate read-only audit and deployment approval. Historical learner reporting reconciliation and full provider return validation remain separate release gates. This Phase 2B result is ready for architecture review; learner-level Edit ILR implementation has not started.
