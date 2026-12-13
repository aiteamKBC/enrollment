# Phase 3A — Learner ILR and Learning Aims implementation checkpoint

**Branch:** `feature/ilr-programme-aims`  
**Rehearsal date:** 11 December 2026  
**Status:** Phase 3A implemented for isolated review. Normal learner reporting persistence remains disabled.

## Implemented

- The existing Learner Profile now has an ILR overview and an Edit ILR panel with **ILR**, **Admin**, and **Extended ILR** tabs. ILR and Extended ILR mount the existing wizard forms inside their existing `WizardProvider` and save through the existing `saveIlr` endpoint. Their existing storage, validation and signed-record protection are retained.
- Admin lists programme episodes, pins each to the eligible sealed published programme template, and independently expands the Programme Aim and Component Aims. Draft aim editing includes learning start, funding/monitoring, learning end and read-only proposed FAM child-record summaries. LARS search and official year/context reference controls are reused. Full dated child-record editing is reserved for Phase 3B.
- The episode creation service requires a confirmed assessment and cohort placement, an eligible sealed template, a reviewed no-prior-return declaration, and an idempotency key. It creates one programme aim and the configured component aims atomically, with learner-wide aim sequence numbers, stable UUID/SWSupAimId values, exact template and template-aim pins, proposed SOF/ACT/LDM defaults, field provenance, revisions and append-only audit events. Repeated requests do not duplicate an episode.
- Draft edit/add/remove contracts require an authenticated staff actor and a reason. Edits use `If-Match` revisions. The backend reference/rules engine is authoritative for submitted changes. Existing reported aims and records cannot be changed through these contracts.

## Persistence design and migrations

| Table | Purpose | Existing relationship |
| --- | --- | --- |
| `ilr_learner_episode` | One pinned reporting episode per confirmed learner placement/start; stores revision, confirmation provenance and review note. | Protected FKs to `CatalogProgramme`, `CatalogCohort`, sealed template version. Learner ID and UUID reference the unmanaged enrolment identity without a cross-database FK. |
| `ilr_learning_delivery` | Shared programme/component aim with stable UUID, learner-wide sequence, reporting fields and provenance. | Protected FK to episode, same-episode programme parent, optional exact source template aim. |
| `ilr_aim_fam` | Proposed SOF, ACT, RES and LDM records linked to a learner aim. | Protected FK to aim and optional source template aim. Detailed dated child editing remains Phase 3B. |
| `ilr_learner_event` | Append-only creation, edit and removal history with server-derived actor, reason and before/after values. | Protected FK to episode; deleted draft aims remain identifiable in event history. |

Migration chain: `programme_suitability.0031` → `0032_programme_ilr_templates` → `0033_learner_ilr_phase3a` → `0034_learner_ilr_reported_guard`. The new migrations are additive and leave existing enrolment, programme catalogue, ILR and Extended ILR tables unchanged. `0033` creates the four tables, constraints, indexes and PostgreSQL integrity triggers. Its reverse refuses populated reporting history. `0034` adds direct database guards for aim and FAM writes against a reported episode, and FAM writes against a reported aim. Its reverse also refuses populated reporting history. Reported data therefore cannot be silently edited, inserted into, or deleted through SQL. A future correction workflow must create a separately authorised, audited revision or superseding record; it must not disable these guards for ordinary editing.

## Isolated database rehearsal

- Approved localhost target: PostgreSQL 18.6, `127.0.0.1:55550`, user `ilr_phase2b`, database `ilr_phase2b_disposable`; a process-only isolated settings module exposes one database alias and checks its identity marker on every new connection. The actual managed migration chain was applied through `0034`. A reviewed minimal unmanaged enrolment identity table and synthetic rows were used only in this disposable environment.
- The isolated browser created a draft episode, reloaded the pinned programme and component aims, edited a component's planned end date, and confirmed the saved value after a fresh server read. The episode count changed from zero to one in the profile overview. The latest rehearsal ran after `0034` was applied.
- Desktop and mobile images show the rendered Edit ILR Admin component inside a synthetic profile shell. The full production Learner Profile route was covered by component/navigation tests; the screenshots are from the isolated synthetic harness because the disposable URL configuration intentionally exposes no existing learner APIs.

## Verification

| Gate | Result |
| --- | --- |
| Phase 3A PostgreSQL persistence, concurrency, rollback, API, audit and direct SQL integrity | 10 passed |
| Existing Programme Template PostgreSQL persistence regression | 9 passed |
| Phase 2A catalogue, rules and API unit tests | 41 passed using in-memory test settings |
| Learner Profile, ILR, Extended ILR, wizard and new three-tab frontend tests | 144 passed |
| Isolated browser creation/edit/reload and screenshots | Passed at desktop and mobile widths |
| Django migration model check and system check | No changes; 0 issues |
| Targeted ESLint and Git whitespace check | Passed |
| TypeScript project check | Passed |

Screenshots: [desktop](ilr-phase3a-desktop.png) · [mobile](ilr-phase3a-mobile.png). All visible learner values are synthetic.

## Known limits and release gates

- Learner persistence is enabled only in `ilr_reporting.postgres_phase3a_settings`. Normal settings have no enable flag; the guarded API returns unavailable. No production or shared database migration was applied.
- Historical return reconciliation, previously reported identifier import/correction, full submission validation, dated financial/hours/ACT and other child records, XML export, batch operations and Submit Learner Data are outside Phase 3A. A no-prior-return check is required before creating a new episode; previously reported learners must wait for an explicit reconciliation path.
- The current correction API deliberately refuses reported episodes and aims. Phase 3B must preserve the database guards and add a reviewed append-only correction/revision design before any reported record may be amended.
- Isolated browser screenshots verify the Admin editor and profile panel, while the existing ILR/Extended ILR forms are verified through regression and three-tab mounting tests. Their save path remains the existing wizard API.
- Persistence deployment, migration application to any existing database, and historical full-provider-return reconciliation require separate approvals. Phase 3B should start only after this checkpoint is reviewed.

## Rehearsal cleanup

The exact Docker container ID, `purpose=ilr-phase3a-disposable` label and `127.0.0.1:55550` binding were verified before stop. The `--rm` container is absent from `docker ps -a`; ports 55550, 8018 and 3002 are closed. The temporary Django/Vite servers, browser harness, isolated env directory, generated SQL copy and private rehearsal credential file were removed. The two synthetic screenshots remain in `docs/`. No existing learner, production, Neon or shared development database was connected to or modified.
