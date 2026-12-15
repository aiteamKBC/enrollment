# Phase 8B — database and deployment readiness assessment

**12 December 2026 · `feature/ilr-programme-aims` · architecture assessment updated with approved isolated rehearsal.** Phase 8A's four application-generated synthetic diagnostics passed the supplied FIS 2627.3 package. Phase 8B then used only a verified disposable PostgreSQL 18 database to rehearse migrations, reference activation and provider scope. The actual deployed DSN, schema, roles, migration recorder and learner population remain unverified. No existing application database, normal router/connection/production setting or real learner was accessed or changed. [Full rehearsal evidence and remaining gates](ILR_PHASE_8B_IMPLEMENTATION_CHECKPOINT.md).

## 1. Current database boundaries

```mermaid
flowchart LR
  A[Normal Enrolment Django service] -->|default alias: managed ORM and ILR transactions| P[(Enrolment Corner PostgreSQL)]
  A -->|enrolment alias: routed learner/login/wizard ORM| P
  P --> M[public: programme_suitability catalogue and 26 managed ILR tables]
  P --> U[enrolment: unmanaged Created_users, wizard and Extended_ILR sources]
  P --> L[auth and other externally owned schemas]
  A -. optional separate, outside ILR .-> O[(audit / attendance / LMS readers / ticket sink)]
```

`enrollment_service.settings` requires `DATABASE_URL`, rejects a different `ENROLMENT_DATABASE_URL`/legacy alias and pins `ENROLLMENT_DATABASE_HOST` when supplied. `config.legacy_settings` then builds `default` and `enrolment`; under this standalone service they are configured from the **same DSN**. `EnrolmentRouter` routes `learner_api`, `enrolment_api` and `login` to `enrolment` and forbids migrations there; managed `programme_suitability` and Django auth migrate on `default`. The router's docstring still describes an older SQLite/Neon split. The generic `config.legacy_settings` fallback can also use SQLite or differing URLs outside the standalone settings. Neither the docstring nor the fallback proves the actual deployed topology. `backend/.env.example` and the root README describe one Enrolment Corner PostgreSQL target, but are examples, not deployment evidence.

Two aliases to one database are **two Django connections and two transactions**. The current ILR code handles this by using a single alias *within each write operation*: new learner creation writes `enrolment."Created_users"` and `public.ilr_learner_reference` through `enrolment`; reporting writes managed tables and reads `enrolment` source tables through `default`. The alias guards compare engine, database name, host, port and user, but do not prove the database's server identity, role permissions, TLS/options or a shared transaction across aliases. The disposable tests deliberately mirrored both aliases to one PostgreSQL 18 instance. An actual-environment preflight must verify physical identity and privileges before any ILR migration/activation. No Django foreign key spans the aliases: ILR managed rows retain scalar learner ID/UUID and database triggers validate the unmanaged row in the *same physical database*. Managed ILR foreign keys join only managed tables.

### Table inventory

| Owner and migration | Managed tables / source |
| --- | --- |
| Programme templates, 0032 | `ilr_programme_template_draft`, `ilr_programme_template_version`, `ilr_template_aim`, `ilr_template_event` |
| Learner aim base, 0033–0036 | `ilr_learner_episode`, `ilr_learning_delivery`, `ilr_aim_fam`, `ilr_aim_financial_record`, `ilr_aim_hours_record`, `ilr_aim_provider_monitoring`, `ilr_learner_event` |
| Identity, 0037 | `ilr_provider_identity`, permanent `ilr_learner_reference` |
| Whole-learner reporting, 0038–0041 | `ilr_provider_reporting_config`, `ilr_learner_reporting_profile`, `ilr_learner_fam`, `ilr_provider_spec_learner_monitoring`, `ilr_logical_episode`, `ilr_logical_aim`, `ilr_reporting_revision`, `ilr_correction_draft`, `ilr_batch_decision`, `ilr_reporting_audit_event` |
| Batch and artifact, 0042–0043 | `ilr_batch`, `ilr_batch_membership`, `ilr_xml_artifact` |
| Provider access, 0044–0047 | `ilr_provider_staff_grant`, `ilr_learner_provider_assignment`, `ilr_programme_provider_assignment`; 0045 closes the 0037 NULL insert loophole, 0046 freezes assignments, and 0047 records and guards staff-grant revocation. |
| Externally managed sources | `enrolment."Created_users"` (`EnrolmentUser`, including its permanent `Reference_number`, UUID and learner type), `enrolment."Wizard_Personal_Details"`, `"Wizard_Ilr_Learner_Details"`, `"Wizard_Plr"`, `"Extended_ILR"`; login, organisation, contracts, documents, assessment and RPL source tables are also unmanaged or independently provisioned. Django migrations do not create these source tables. |

The managed catalogue programme/cohort and assessment tables predate 0032 and are dependencies of ILR templates, placement and episode creation. No historical Aptem row is imported or changed by this design.

## 2. Transaction and reference-number decision

**Recommend option A, conditional on proving the existing one-database topology.** This means retaining the current physical Enrolment Corner database and its `public` and `enrolment` schemas, not moving or merging data. If separately authorised read-only preflight finds a different physical topology, stop: the present 0037–0047 code is not safe to activate there. Option B then needs a separately approved redesign, not a flag change.

| Option | Integrity and failure recovery | Compatibility, cost and maintenance |
| --- | --- | --- |
| A. Existing co-located schemas, one connection per operation | New learner and reservation commit/roll back together under `transaction.atomic(using='enrolment')`; deferred reservation check, permanent registry, normalized unique indexes and collision retry enforce identity. Reporting operations use `default` for managed and unmanaged rows in one transaction. PostgreSQL backup/restore must cover both schemas together. | Closest to standalone settings and current code; no data relocation if already co-located. Requires verified ownership/privileges, a coordinated 0037–0045 cutover and approved real provider assignments. Operational blast radius includes the common database. |
| B. Separate learner and reporting databases with outbox | No atomic two-database commit. Learner creation would need a durable allocation intent, idempotency key, pending/non-reportable state, retrying worker, comparison/reconciliation, collision and permanent tombstone handling, alarms and operator recovery. A reservation cannot be treated as final until both sides reconcile. | Supports a truly separate topology but requires new schema, services, UX states, monitoring and recovery procedures. Existing 0037 triggers, `_aliases()` and same-connection SQL must be redesigned; this is not presently implemented or authorised. |
| C. Distributed commit/two-phase coordination | Could coordinate two databases only with explicit prepared-transaction operations and recovery of in-doubt work. | Not supported by the current Django paths and adds substantial operational risk. No repository evidence justifies choosing it. |

`generate_reference()` uses `secrets.choice` over the approved alphabet for **KBC + nine characters**. `save_new_learner()` holds a fixed UUID, takes a normalized-email advisory lock, inserts the unmanaged learner and registry reservation through the **same alias**, and retries only recognized unique-reference collisions within savepoints. Manual staff creation, eligible-application acceptance and conversion of an existing account to a learner call `EnrolmentUser.save()` through `all_learners.create`; the relevant outer transactions use `enrolment`. The UUID, ULN and learner reference remain separate. Existing rows are not backfilled. ORM `bulk_create` and raw SQL bypass `save()`; the 0037 insert/deferred triggers are therefore essential and must reject any unsupported writer. A future historical import needs a controlled `source`/evidence path that retains original identities; it must not use the generated-reference path.

**Critical sequencing constraint, verified:** 0037's `Created_users` *before-insert* regex uses a PL/pgSQL `IF` that evaluates NULL as false. An allocator-off insertion with NULL reference therefore **succeeded** in the first isolated probe. Additive 0045 replaces that function with a NULL-safe insert check; no reviewed migration or existing row was rewritten. After 0045, allocator-off insertion fails closed. Every learner writer must be paused from immediately before 0037 until 0045 and compatible allocator activation are verified; reporting flags may stay off while the allocator is on. The guard covers commercial and apprenticeship rows. 0037 installs the unmanaged trigger/index **only if** `enrolment."Created_users"` exists at migration time; a missing table can leave a recorded migration without that protection. Explicit post-migration object verification is mandatory. Its unique index can fail on existing case/space-normalized duplicate references. Do not alter those existing references as a shortcut; investigate and decide the collision plan before DDL.

### Operations that rely on one PostgreSQL transaction or source consistency

| Operation | Current transactional boundary / assumption |
| --- | --- |
| Learner creation and conversion | `login.invitations.accept_invitation`, `learner_api.views._create_enrolment_user`, `login.learner_enrolment.add_learner_record` use `enrolment` transactions; the allocator nests savepoints and writes both schemas through `enrolment`. Invites/account/eligibility-link work must be reviewed together before cutover. |
| Template publication and initial episodes | `template_repository` publication and `learner_repository.instantiate_episode`, draft aim and child mutations use `default` transactions and managed catalogue/ILR tables; source placement is checked, but a separate physical learner DB would break the assumed source relationship. |
| Provider/config/profile/Admin | `phase4b_service` provider/config approval, `create_profile`, `save_admin_record` use `default`; profile creation locks `enrolment."Created_users"` and matches the permanent registry. |
| Whole-learner correction | Open/patch/reconcile/seal use `default` locks, source digest rereads, immutable logical registries and audit rows. `patch_correction_change` delegates to transactional patching. A source write on another connection can still race a read unless the row locks and source-digest checks cover it; stale evidence is rejected, not silently adopted. |
| Validation and QA | `run_validation` and `decide_qa` use `default` locks and audit events bound to one candidate/source digest. Human QA cannot make an invalid candidate eligible. |
| Individual XML | `generate_diagnostic_xml` uses `default` for current revision/QA check, source reread, audit and immutable artifact insert; request key replay returns exact stored bytes. |
| Batch XML | `generate_batch` locks provider and each learner, rechecks candidates/source/period, creates batch, exact membership and artifact under `default`; deferred completion trigger rejects a partial batch. Preview/listing are read-only cross-alias views and are not a consistent transaction snapshot. |

These are application assumptions, not proof of the deployed transaction topology. No current path implements a distributed transaction or automatic cross-database reconciliation.

## 3. Migration inventory and rollout dependencies

```mermaid
flowchart LR
  B[Existing programme_suitability 0031 and catalogue] --> M32[0032 templates]
  M32 --> M33[0033 learner episode/aim/FAM]
  M33 --> M34[0034 reported guards]
  M34 --> M35[0035 aim child records]
  M35 --> M36[0036 child integrity]
  M36 --> M37[0037 provider/reference registry + Created_users guards]
  M37 --> M38[0038 reporting aggregate]
  M38 --> M39[0039 aggregate/source/immutability guards]
  M39 --> M40[0040 QA lifecycle]
  M40 --> M41[0041 individual XML audit]
  M41 --> M42[0042 batch/membership/artifact]
  M42 --> M43[0043 unique artifact filename]
  M43 --> M44[0044 provider assignments and staff grants]
  M44 --> M45[0045 NULL-safe learner insert guard]
  M45 --> M46[0046 immutable provider assignments]
  M46 --> M47[0047 attributed grant revocation]
```

| Migration | Main DDL/guard | Deployment character |
| --- | --- | --- |
| 0032 | Template draft/version/aim/event, unique keys, publication and append-only triggers | Additive if existing catalogue ownership and names are verified; flag remains off. |
| 0033 | Episode/aim/FAM/event and base identity/aim guards | Additive only after 0032 and catalogue/assessment preflight. |
| 0034–0036 | Reported-aim and confirmed-child guards; financial/hours/provider-monitoring tables and uniqueness/check constraints | Guard-changing, but no normal ILR writer while flags remain off. Review existing object names and SQL privileges. |
| 0037 | Provider identity, permanent reference registry, normalized unique indexes, `Created_users` insert/update/deferred reservation triggers | **Coordinated learner-create cutover**, not an independent dormant migration. Check existing references, duplicates, exact source table/role, and all creation writers. |
| 0038–0039 | Ten reporting aggregate tables; revision/episode/aim/audit and source-matching/immutability guards | Apply after 0037; leave profile/correction activation off until post-DDL checks. 0039 validates unmanaged learner identity in the same physical DB. |
| 0040–0041 | QA and diagnostic XML lifecycle guards and permissions | Require 0039; keep QA/export gates off until reviewer/permission and artifact access review. |
| 0042–0043 | Immutable batch, exact membership and stored XML, deferred completion, unique filename | Require 0041; 0043 can fail on pre-existing duplicate filenames. Batch gate and full-provider return stay off. |
| 0044 | Staff grant plus learner/programme provider ownership tables | No backfill. Unassigned objects fail closed; create assignments only after authority review. |
| 0045 | NULL-safe new-learner reference trigger | Apply while every learner writer is paused; preserves existing NULL or legacy rows. Irreversible guard. |
| 0046–0047 | Immutable provider assignment guards and attributed staff-grant revocation guard | Preserve assignment and grant history. Reverse is refused; revocation is one-way. |

The graph is one linear `programme_suitability` chain from 0031 to sole leaf **0047**, with managed catalogue dependencies. It was exercised end-to-end on a clean disposable PostgreSQL 18 database with all reporting flags off. That does **not** establish that an existing environment has the same migration recorder or object inventory. `0032–0036` are candidates for an earlier schema-only wave after preflight. Pause learner writes across **0037–0045**; apply 0038–0047 in the same reviewed window while reporting flags remain off. The allocator must be enabled before reopening learner creation. None should be assumed safe merely because they applied on a fresh database.

**Guard inventory for post-migration comparison:** 0032 installs `ilr_template_aim_guard`, `ilr_template_version_guard`, deferred `ilr_template_version_committed`, and `ilr_template_event_guard`. 0033 installs episode, delivery, FAM and learner-event guards; 0034 adds reported-aim/FAM write guards; 0035 adds financial, amount, hours and provider-monitoring guards and replaces the reported-FAM guard; 0036 adds four confirmed-child immutability guards. 0037 installs `ilr_reference_reservation_guard`, `ilr_created_user_reference_guard` and deferred `ilr_created_user_reference_reservation_check`, plus normalized unique indexes on registry and nonblank legacy learner references. 0039 adds immutable logical episode/aim, revision, decision and audit triggers, provider/config/profile/learner-record/revision/draft/decision/audit guards, and `zz_ilr_4b_base_guard` on six base/child tables. 0040/0041 replace the revision/audit lifecycle guard functions for QA and XML evidence. 0042 adds three immutable batch/artifact triggers, membership and artifact insert guards, and deferred `ilr_7_batch_complete`. 0043 makes artifact filenames unique. 0045 replaces the new-learner guard function with a NULL-safe version. 0046 adds `ilr_learner_provider_assignment_guard` and `ilr_programme_provider_assignment_guard`; 0047 adds `ilr_provider_staff_grant_guard`. The migrations also define managed FKs with `PROTECT`, provider/year/profile and aim-sequence uniqueness, valid-state and amount checks, one open correction per profile, one batch membership per profile/reference, and exactly one artifact parent; the exact catalog state must be checked on the target rather than inferred from the Python definitions.

### Required read-only preflight before a deployment decision

1. After separate read-only approval, identify the exact environment, physical database/server and database role behind both aliases without displaying credentials; verify same database OID/server identity, PostgreSQL version, TLS/options, schema search path and role privileges. Check the migration recorder through 0031 and any pre-existing 0032–0047 objects/triggers/index names. Do not infer this from matching host strings alone.
2. Inventory `enrolment."Created_users"` column types/nullability/defaults, UUID and reference indexes; inspect all non-null references for normalized duplicates, invalid values and references that collide with any registry value. **Do not rewrite or backfill** existing references. Confirm all live learner insertion paths, including external SQL jobs, use compatible application code or will be paused.
3. Verify catalogue, cohort, assessment and unmanaged source tables, their owners and privileges, the `public`/`enrolment` schemas, required functions (`gen_random_uuid`, `sha256(bytea)`), FK/index names and migration dependencies. Estimate table sizes, index build locks, available storage/WAL and migration duration from the actual target.
4. Compare a schema-only snapshot of the actual target with expected DDL; review 0037's conditional trigger creation, 0039 source guard, 0042 deferred completion and 0043 uniqueness for existing rows. Establish monitoring and rollback operators before any change.
5. Confirm the release package actually includes all presently untracked ILR code/migrations, pinned XSD/rules/LARS data and frontend routes. Validate settings with all ILR gates explicitly off, `ENROLMENT_API_REQUIRE_AUTH=1`, production CSRF/cookie/host settings, and a non-debug deployment. The current working tree is not a deployable signed artifact.

### Backup, failure and reversal

Take a consistent **whole-database** backup/restore point covering `public`, `enrolment`, auth schemas and migration history before the coordinated cutover; verify an isolated restore and its identity/point-in-time procedure. Record schema/constraint inventory, migration recorder, application build and flag values. Pause writes for 0037, apply migrations in order, and verify every expected trigger/index and no reference divergence before reopening creation. If DDL fails, leave creation paused and restore the pre-cutover application/DB state or apply a reviewed forward fix. A code-only rollback after 0037 cannot safely resume old learner insertion because the new trigger rejects it.

Most ILR migrations explicitly refuse reverse when their tables/audit history are populated (0032/0033, 0037, 0039–0042). 0040/0041 protect QA/XML audit states. 0043 reverses a uniqueness field without an equivalent populated-data guard; do not treat that as a safe operational rollback. **0045–0047 are deliberately irreversible**, and an isolated reverse attempt from 0047 was refused without changing the recorder. Never delete or recycle permanent references, immutable revisions, QA events, memberships or artifact bytes to make a downgrade run. Once live data exists, prefer disabling reporting gates and a reviewed forward repair; keep the allocator active if learner writes continue. A database restore needs a reconciled account of every learner created after the restore point, so it cannot silently erase issued references or accepted reporting history.

## 4. Server-side security and operational controls

| Capability | Checked-in gate and current finding |
| --- | --- |
| Authentication and CSRF | ILR endpoints use `enrolment_login_required`; mutating endpoints use `csrf_protect`, and responses use `never_cache`. The global `ENROLMENT_API_REQUIRE_AUTH` environment switch bypasses the shared authentication and enrolment-access scoping decorator; ILR's separate capability checks still apply but are insufficient as a substitute. Enforce this switch on. Production cookies, origin, TLS and proxy controls require deployment verification. |
| Viewing/editing learner reporting | Existing role gates remain. Every learner ILR object route additionally requires a matching immutable learner-provider assignment and active provider staff grant. Absence or contradictory profile ownership denies access. |
| Template configuration | Staff edit/publish roles remain. Every template object route requires immutable programme-provider assignment and active staff grant. Draft revision/If-Match and publication guards remain. |
| Provider/config and corrections | Provider listing is grant-filtered; provider configuration and correction routes require matching scope. Admin-only access API creates explicit assignments/grants and attributed one-way revocations. Correction PATCH now binds draft to URL profile. |
| Validation and QA | Staff may run validation; platform admin or Django `verify_learner_ilr` can verify/reject. Candidate hash/source digest and audit bindings are checked. The service method itself is not an HTTP permission boundary. |
| Individual XML | Platform admin or Django `export_learner_ilr` can generate **and download**. The POST returns full sensitive XML inline as JSON as well as storing it; browser/proxy logging and client caching must be reviewed. Download binds the event to the URL learner/profile and sets `no-store, private`, `nosniff`. |
| Batch generation/download/history | Platform admin or Django `generate_ilr_batch`/`download_ilr_batch` permissions remain separate. Management, preview, generate, detail and download check the provider grant. Selection also checks each learner assignment. The ledger excludes unassigned legacy rows, and batch ID routes resolve and check the batch provider before revealing membership or bytes. Exact membership/hash/immutability safeguards remain. |
| Exclusions | POST requires admin or Django `manage_ilr_exclusion` in addition to the general learner edit gate; decisions are audited and immutable. The batch-view gate advertises the same permission, but the learner route is the effective writer. |
| Audit/retention | Revision, logical identity, decision, batch, membership, XML artifact and audit history have database immutability guards and `PROTECT` relationships. There is no deployed retention/deletion schedule or evidence of backup access controls in this repository. |

**Remaining security release gate:** two-provider negative tests pass for all object routes, ledger counts, batch membership and downloads, plus a synthetic platform staff path. The real provider/principal assignments, platform session cookie flow and operational role mapping have not been approved or exercised on a full source fixture. Confirm separation of duties and the admin-only generation/download workflow before activation. A revoked staff grant is permanent in this schema; regrant needs a separately reviewed process.

No ILR service module reviewed intentionally logs XML bodies. This is not proof that reverse proxies, APM, exception middleware, browser diagnostics or local FIS folders do not. Disable request/response body capture for ILR endpoints, redact ULN/NI/name/XML and connection strings in errors, avoid DEBUG and public media paths, restrict artifact and backup roles, and audit privileged downloads. The Phase 8A local FIS rehearsal used synthetic data only. Real XML must not be written to its temporary folders or uploaded by this deployment phase.

**Proposed artifact policy (requires provider/DPO approval):** keep immutable original bytes, hash, exact revision membership, validation/QA decisions and submission/receipt association together for the approved reporting and dispute period; encrypt backups and restrict operational export. Set a documented retention clock and legal-hold process by artifact class and collection year. After expiry and hold review, produce an audited purge authorisation and a separately reviewed additive archival/purge mechanism that preserves required non-sensitive proof and prevents reference reuse. Existing immutable triggers intentionally prevent ad-hoc deletes; do not bypass them with operator SQL. Monitor database growth and restoration time before batch activation.

## 5. Staged activation and recovery plan

1. **Package/review:** freeze the exact code through 0047 and reference-data artifact, resolve real provider/principal assignments and permission decisions, and complete a separately approved read-only target preflight plus tested whole-database backup. All normal ILR flags and full-provider return remain off.
2. **Schema-only wave where safe:** after preflight, apply 0032–0036 on the confirmed `default` PostgreSQL target, verify objects/permissions, leave template/learner ILR flags off. This wave must not affect normal learner creation.
3. **Coordinated identity cutover:** pause all writers to `Created_users`, deploy code containing the allocator, apply **0037–0047** on the confirmed same physical database with reporting off, and inspect the unmanaged trigger/index, NULL-safe 0045 function and registry. 0037 alone allowed NULL insertion in the rehearsal, so do not reopen between 0037 and 0045. Enable the allocator before reopening creation. A real-target smoke test needs separate deployment approval. This phase preserves existing references.
4. **Reporting schema and scope:** verify managed FKs, checks, triggers, deferred constraints, permissions, filename uniqueness and 0044–0047 access tables/guards. Approve provider UKPRN/configuration and staff/learner/programme assignments only after human evidence review; do not fabricate a real provider identity.
5. **Gradual gates:** enable template persistence/publishing, then learner ILR creation/editing for a restricted new-learner staff group, then Phase 4B reporting profiles and corrections, Phase 5 local validation/QA, Phase 6 individual diagnostic XML, and finally Phase 7 diagnostic batches/downloads. At every stage test existing eligibility, wizard, programme placement, contracts, RPL and organisation workflows, permissions, source staleness, audit writes, alerts and exact artifact downloads. Keep `full_provider` generation blocked.
6. **Monitor/stop:** alert on reference collision retries, failed/partial creation, source digest changes, invalid revision/QA state, denied downloads, batch concurrency, artifact hash disagreement, DB growth and migration drift. Disable reporting gates first on an incident; keep the allocator on while writes continue, or pause learner writes and forward-repair. Maintain a staffed incident runbook and forward-fix/restore decision record.

The normal settings presently use `getattr(..., False)` gates; only the isolated settings modules turn them on. Merely setting similarly named environment variables will **not** activate normal persistence: a separately approved settings/release change is required. No normal flag or connection was changed here. The old reference-less application build must not be redeployed after 0037 without a coordinated rollback plan.

## 6. Phase 8C prerequisites and unresolved approvals

- Confirm the actual provider UKPRN, legal reporting entity, staff authority and effective 2026/27 provider configuration. Approve roles, provider scoping and separation of duties for correction, QA, export and submission.
- Pin and update official XSD, validation and LARS/standard/EPA/employer/postcode reference data under change control; the FIS 2627.3 package tested in Phase 8A has a 24 September 2026 reference archive. Reconcile the 25 current pinned rule IDs absent from that archive and the **740** still-dependent rule rows; a quiet FIS run is not local rule coverage.
- Obtain learner-specific agreed price/payment, RPL and actual delivered OTJ evidence, ULN/NI identity reconciliation and any missing employer/Agreement ID facts. Do not infer real-world facts from synthetic passing fixtures.
- Define a controlled Aptem identity/history import with original reference preservation, accepted year-to-date records, previous returns, cross-year episode/aim continuity, duplicate resolution and source ownership. No actual Aptem data was imported in this phase.
- Establish the complete provider population and return-level obligations before any full-provider generation. Decide staff preparation, optional/mandatory QA, exception resolution, manual submission, receipt/acceptance tracking, correction and resubmission procedures; a diagnostic subset is not an accepted return.
- Establish future-year specification/rules/reference-data pinning, schema migrations, retention, testing and handover process before adding another collection year.

**Decisions required before any real deployment change:** (1) separately authorised read-only evidence that both aliases are one physical PostgreSQL database with the required schemas/roles; (2) real provider/principal assignment and platform permission model; (3) 0037–0045 cutover/legacy duplicate handling and rollback window; (4) backup/restore and artifact retention owners; (5) provider identity/config approval; (6) closure of full frontend and operational workflow regressions. If physical co-location fails, approve an option B architecture redesign instead of applying the present chain.

## 7. Approved isolated deployment rehearsal — **completed**

The user approved the exact disposable topology. Container `ilr-phase8b-disposable` used the reviewed `postgres:18` digest, a 1 GiB tmpfs, no host volume, only `127.0.0.1:55550`, random task-local credentials and a private marker. The clean replay applied 0032–0047 with reporting disabled; both aliases reached the same database OID but separate backend PIDs. The allocator was activated independently, while reporting stayed disabled. A second fresh container of the same verified topology replayed the entire chain through 0047 for the final provider-programme boundary regression; **48/48 combined PostgreSQL tests passed**. Reference, provider-scope, authenticated route, correction, batch and rollback evidence is recorded in [the implementation checkpoint](ILR_PHASE_8B_IMPLEMENTATION_CHECKPOINT.md). The isolated source fixture does not prove full platform login, wizard, Contracts, Organisation, RPL or existing-target compatibility. After exact container/marker verification, each disposable container and its task-local secrets were removed; port 55550 was free. No Phase 8C, deployment, data move or government submission was performed.
