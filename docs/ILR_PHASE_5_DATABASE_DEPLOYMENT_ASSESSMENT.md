# Phase 5 database deployment boundary assessment

This is a read-only assessment of checked-in code. No runtime credentials, connection strings, routers, existing data, or production databases were changed or queried.

## Current checked-in boundary

`backend/config/legacy_settings.py` builds `default` from `DATABASE_URL` when present and otherwise from local SQLite. It builds `enrolment` from `ENROLMENT_DATABASE_URL`, `Database_url`, `DATABASEURL`, or `DATABASE_URL`; the final fallback can make both aliases point to one physical PostgreSQL database, but the variables can also point to different databases. The Phase 4B checkpoint records separate normal aliases for its reviewed environment. Checked-in settings alone cannot prove the current deployment's physical targets, and this assessment did not connect to them.

`learner_api.routers.EnrolmentRouter` sends `learner_api`, `enrolment_api`, and `login` reads/writes to `enrolment`. Those models are unmanaged; their enrolment/auth schemas are installed by reviewed application commands, and the router prevents their ordinary migrations. Managed `programme_suitability` models, including the Phase 3/4 ILR episode/aim tables and Phase 4B reference, profile, correction, revision and audit tables, stay on `default`. The router prevents managed migrations on `enrolment`. Separate audit, attendance and support-ticket aliases are independent and are not ILR transaction participants.

Migration `0037` installs triggers on `enrolment."Created_users"` and the public reference registry from one PostgreSQL connection. Migrations `0038`–`0040` create/guard managed public reporting tables. The learner allocator writes the unmanaged learner row and public reservation in a single `enrolment` transaction. The Phase 4B service writes public reporting rows on `default` while reading unmanaged learner/source rows through `enrolment`; it explicitly checks both aliases resolve to the same engine, host, port, database and user. The isolated rehearsal maps both aliases to one identity-checked disposable PostgreSQL database.

## Why one transaction boundary is required

Account creation cannot commit a KBC learner reference without its permanent reservation, or reserve a reference without the learner row. Collision checks must include unregistered legacy values. The reporting seal must bind a stable learner ID/UUID/reference, current source manifest, base aim/child state and new immutable revision while database triggers prevent divergent direct writes. Two independent PostgreSQL databases cannot provide these guarantees with the current Django transaction and trigger design; cross-alias `atomic()` is not distributed commit. Merely making both aliases reachable or copying tables would not make the operation atomic.

## Deployment choices to review

| Choice | Fit and impact |
| --- | --- |
| Colocate managed and unmanaged participants on one reviewed PostgreSQL database | Preserves the tested allocator, FK/trigger guards and transaction design. Requires a full managed migration inventory, matching public/enrolment schema ownership, secrets, permissions, connection pooling and cutover plan. Moving the whole managed `default` workload may affect many unrelated application features and tests. |
| Route only ILR managed tables to the learner database | Appears narrower but the ILR tables have managed catalogue/assessment/template FKs and migration dependencies. Splitting that graph would require a separately reviewed schema redesign and data migration. |
| Keep two physical databases with an outbox/saga | Requires a new reservation and reporting consistency protocol, explicit pending states, retries/compensation, reconciliation and replacement for cross-database triggers. It cannot be treated as a connection-string change. No such design is approved or implemented. |

Colocation is the closest match to the tested Phase 4B/5 design, but a deployment decision cannot be made from checked-in settings alone. The release review should verify actual alias targets without exposing credentials, map all managed FKs and unmanaged DDL, and rehearse the complete application on an approved clone before choosing a cutover.

## Creation, recovery and rollback implications

- Every manual and eligible-application learner creation path reaches `EnrolmentUser.save()` and the single allocator when enabled. On a separate database or SQLite target, the allocator fails closed. Activating the gate without colocation would block new learner creation, so it must remain disabled during this investigation.
- Back up and verify both schemas, migration history, immutable reference reservations, login/session paths, curriculum/assessment relations, and existing unmanaged trigger bodies before any cutover. A failed migration or partial routing change could block account creation or reporting even if UI activation remains off.
- Keep `ILR_REFERENCE_ALLOCATION_ENABLED`, `ILR_PHASE4B_PERSISTENCE_ENABLED` and `ILR_PHASE5_QA_ENABLED` off in normal settings until a separate deployment approval. Code rollback can leave additive schema dormant. Populated reference, reporting and QA migration reversals intentionally refuse to discard permanent history. Recovery should be a reviewed forward fix or restore, never reference recycling or rewriting signed evidence.
- Historical Aptem reference reconciliation and accepted-return import remain a separate controlled process. The current ordinary profile/seal path rejects historical reporting state rather than inventing a baseline.

No database merge, router change, data move, production query or deployment was performed for this assessment.
