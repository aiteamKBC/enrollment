# Phase 0 and Phase 1A implementation review

Date: 2026-12-04. Branch: `performance-reliability`.
Starting commit: `6419b43b44afd1876f9b1857887f05f6d67f71e6`; working tree was clean.
No commit, push, merge, deployment, production/shared database access or application
external-service invocation was performed. Changes are left in the working tree for review.

**Disposition:** the isolated testing foundation and F02 cache fixes are implemented.
F01 has the explicitly authorized safe partial implementation: party authorization,
atomic signature/summary updates and collision-safe replacement blobs. **Immutable
signed content and signature-to-version/fingerprint binding remain unresolved.**
Do not treat F01 as closed or the system as fully concurrency-safe.
[F03/F05 designs are ready for review](performance-reliability-phase-1b-design.md);
neither workflow has been implemented or migrated.

## 1. Testing environment and isolation

- Reused the backend virtual environment, Django `enrollment_service.settings_test`,
  existing no-network unit runner, installed Vitest, and the locally cached
  PostgreSQL 18 Docker image (verified server: **18.6**). No packages/images were downloaded or added.
- New owned container: `enrollment-performance-isolated`, published only on
  `127.0.0.1:55439`, with a 1 GiB tmpfs data directory, 1 GiB memory limit and
  two-CPU limit. No host database directory or existing Docker volume is mounted.
  The sandbox is disposable and remains available locally for review/reproduction.
- `tools/performance_postgres.py` records its immutable container ID/image ID,
  random ownership label, PostgreSQL system identifier, database/user identity,
  data directory and a random marker table. The runner verifies the database
  identity and marker before DDL or fixture writes. Reprovisioning checks container
  ownership; a conflicting/stopped container is not silently reused or removed.
- Both Django aliases target this verified sandbox, with the actual enrolment
  router enabled. Pooling is disabled for these measurements. Connection and
  statement/lock timeouts are bounded. Two aliases still mean two independent
  connections; this setup does **not** certify cross-alias transaction safety.
- No application dotenv is loaded. Inherited libpq defaults/service settings and
  external-service credentials are removed. Every synchronous psycopg connection
  is pinned to the exact sandbox host/port/database/user/password; alternative
  hosts/databases/services are rejected. Async psycopg connections and Python
  external sockets are blocked. Authentication gates are explicitly enabled.
- Executed negative isolation checks: another host, another database, an external
  socket and async database access were all rejected before use. This is a guarded
  test harness, not an OS sandbox for arbitrary native programs or shell commands.
- Fixtures are synthetic: current-model `Created_users`/`Login_accounts` tables,
  existing document-table bootstrap, the repository's reference-status schema,
  1,000 learners, 999 Aptem status rows and 1,000 documents. No real records, cookies,
  PDFs, email addresses, credentials or service responses were copied. There are
  no provisioned sign-in accounts; account-state annotations are therefore false.
  Actor objects are synthetic pre-authenticated identities; session middleware is
  outside these view measurements.
- Each successful run removes its own synthetic rows. Benchmark workers explicitly
  close their connections; PostgreSQL confirmed the signing worker PIDs were gone.
  Configuration, credentials, JSON measurements and logs remain under the existing
  ignored `private/performance-reliability/` directory and are not staged.
  Final verification found zero rows in the learner, document and reference-status
  fixture tables; the sandbox identity marker and schemas remain for reuse.

The existing `run_backend_checks.py` still uses SQLite configuration solely for
database-forbidden `SimpleTestCase` suites. It is **not** used to claim PostgreSQL
locking semantics. The new runner executes real PostgreSQL view SQL on independent
connections without Django `TestCase` transaction wrapping.

## 2. Preserved baseline and measurements

Before application edits, the original 208 backend tests reproduced all eight
reported failures. `baseline.json` preserves the original document measurements:
list p50 cold/warm 106.837/78.496 ms; sign p50 25.039/2.652 ms. The original signing
interleaving produced `(Signed=false, learner signature=true, employer signature=true)`.

The repeatable comparison harness subsequently added a realistic populated Aptem
reference table, `ANALYZE`, directory measurements and SQL-time profiling. Its
`--baseline` mode loads **the original documents module from the pinned Git commit**
in memory, without changing the checkout. It refuses that mode if other tracked
backend runtime files differ from the baseline. The directory implementation is
unchanged. Initial measurements are retained separately rather than overwritten.

All numbers below are local **view execution measurements**, not browser/network
or production SLOs. Each row uses 40 sequential samples with Python allocation
tracing enabled. Cold means Django cache cleared, DB connections closed and the
document schema-ready flag reset before each request. It does **not** mean cold
PostgreSQL shared buffers, a cold OS page cache, an empty browser cache or a cold
application import. Warm means repeated calls with connections and the schema-ready
flag retained. No new response cache was introduced by this work.

| View / state | Original p50 / p95 ms | SQL statements | JSON bytes |
| --- | ---: | ---: | ---: |
| 1,000 documents / cold | 103.235 / 130.972 | 12 | 386,013 |
| 1,000 documents / warm | 76.620 / 89.659 | 1 | 386,013 |
| Sign / cold | 25.796 / 55.854 | 13 | 511 |
| Sign / warm | 2.304 / 3.641 | 2 | 511 |
| 1,000 learners + 999 reference statuses / cold | 1,206.213 / 1,377.142 | 2 | 504,885 |
| Same directory / warm | 1,202.408 / 1,317.231 | 2 | 504,885 |

Source: ignored `comparable-baseline.json`. SQL counts include view bootstrap DDL;
driver-level BEGIN/COMMIT and connection establishment are not counted as wrapped
SQL statements. They do contribute to elapsed time.

The same populated-fixture run against the final implementation is preserved in
`comparable-after.json`:

| View / state | After p50 / p95 ms | SQL statements | JSON bytes |
| --- | ---: | ---: | ---: |
| 1,000 documents / cold | 108.510 / 138.657 | 12 | 386,013 |
| 1,000 documents / warm | 79.713 / 86.824 | 1 | 386,013 |
| Sign / cold | 33.001 / 40.886 | 13 | 511 |
| Sign / warm | 5.347 / 6.751 | 2 | 511 |
| 1,000 learners + 999 reference statuses / cold | 1,286.460 / 1,402.034 | 2 | 504,885 |
| Same directory / warm | 1,246.968 / 1,391.172 | 2 | 504,885 |

**No performance improvement is claimed.** The signing change adds an explicit
transaction/commit boundary to guarantee consistency; the measured warm p50 rose
from 2.304 to 5.347 ms. The unchanged list/directory code also varied with host
conditions, so these samples are not a controlled attribution of every difference.
After-run CPU seconds and Python peak bytes (cold/warm) were: documents
3.7500/3.0312 and 2,756,834/2,360,672; signing 0.5469/0.0625 and
424,146/184,281; directory 6.8594/6.3125 and 3,903,437/3,487,826.
Concurrent document readers took 586–626 ms per ten-request worker after the change.

Baseline resource samples: document list cold/warm Python peak allocations
2,756,672/2,360,064 bytes and aggregate process CPU 3.5312/3.0938 seconds per
40 requests; signing 404,294/164,099 bytes and 0.5000/0.0312 CPU seconds; directory
3,900,195/3,483,510 bytes and 6.4062/5.9219 CPU seconds. These are process CPU time
and traced Python allocations, **not** server CPU utilization, process RSS, a leak
test or database memory. The host was not otherwise idle.

The baseline's four concurrent document readers each made ten calls, taking
457–538 ms per worker. This is a small concurrency smoke test, not a capacity,
stress, spike or soak result. Concurrent report generation, AI, allocation,
autosave and external failure recovery still need full fixtures and planned tests.

### Additional evidence discovered during baseline work

The actual directory query plan on the populated synthetic fixture took
**1,062.020 ms**. Its Aptem-status subplan ran **1,000 times**, each using a sequential
scan and discarding about 500 rows on average. `aptem_status.py` casts the indexed
bigint `ID` to numeric in the correlated comparison. The run with an empty reference
table had a warm directory p50 of 142.955 ms; it was not representative of the
populated lookup. This explains why a two-query count alone misses this bottleneck.
New finding F17 below retains the evidence and a correctness-first investigation
plan. No index or query change was made in this phase.

### Measurement limitations and F12 instrumentation

The runner reuses Django `execute_wrapper` instrumentation to count/time SQL, plus
`perf_counter`, process CPU, `tracemalloc`, response byte counts, `EXPLAIN (ANALYZE,
BUFFERS, FORMAT JSON)` and `pg_stat_activity` lock observations. Output contains
synthetic measurements, not SQL parameter logs or credentials. The full query plan
stays in the ignored JSON artifact. This is the minimum added measurement tooling;
no diagnostic endpoint or production telemetry was enabled.

F12 remains open: the frontend recorder points at
`/curriculum_api/performance/record/`, but no matching route was found in the audited
resolver. The existing `config/performance.py` middleware already measures request
and SQL time and restricts diagnostic headers. Next instrumentation work should
verify that recorder contract, retain request-ID correlation, log route templates
instead of learner-identifying paths, and measure cache hit/miss/coalesced/invalidated
counts, lock/pool wait, transaction duration, payloads and external-call latency.
No production cache-hit ratio, tracing coverage or availability SLO is verified.

## 3. Root causes of the eight reported backend failures

| Failure group | Cause | Fixture correction |
| --- | --- | --- |
| Seven ILR finalisation cases | The endpoint now independently reads PLR before the behavior under test. The database-forbidden fixture omitted that collaborator. Once exposed, one synthetic learner also lacked `programme_status`. | Supply synthetic `read_plr` state in `FinalisationEndpointTests.setUp`; give the affected learner an Onboarding status. |
| BKSB auto-login success case | Patching `bksb.transaction.atomic` modified Django's shared transaction module. A lazy prerequisite import encountered decorators using the mocked `nullcontext`, which is not a decorator. After scoping that patch, the newly consulted prerequisite still needed its own isolated fixture. | Patch the `bksb.transaction` namespace rather than global Django atomic; explicitly allow the independent prerequisite in the credential-bridge success test. |

The original assertions were retained. No production ILR/BKSB implementation was
changed. The original 208 tests now pass; adding document authorization/compatibility
and existing schema tests gives **224 passing tests**.

The broader frontend selection also had pre-existing failures: baseline **33 failed,
496 passed, six unhandled errors** across 52 files. The matching after-run had
**33 failed, 516 passed, the same six errors** across 53 files (the first 20 new cache
tests included). The failing headings/counts matched. These failures include radar
UI/fixture expectations, missing prerequisite mock behavior and a malformed 18-byte
PDF fixture rejected by the existing validator. They were preserved, not skipped or
weakened. This comparison is not a claim that the frontend suite is green.

## 4. Implemented changes and affected files

| Files | Exact change |
| --- | --- |
| `backend/enrolment_api/documents.py` | Learners may sign/clear only their learner party; staff retain existing on-behalf rights after the live outer grant check; Django-only identities must be staff/superusers. Both signature and completion updates share `atomic(using='enrolment')`. Best-effort audit records the committed final state outside that transaction. Replacement blob names add a UUID and uploads use `overwrite=False`. |
| `backend/enrolment_api/tests_document_signing.py` | Ten authorization/ownership/default-party/withdrawal/staff/historical replacement tests, with multiple party/actor subcases. |
| `backend/enrolment_api/tests_bksb.py`, `tests_ilr_finalisation.py` | Correct the independent fixtures described above. |
| `frontend/src/api/cachedRequest.ts` | Account epochs plus bounded per-resource/key generation identities; mandatory pre-operation token for priming; invalidation supersedes pending hydration; bounded primed entries; cross-account responses and retired warm-hit microtasks are rejected. Existing TTL and in-flight deduplication are retained. |
| `frontend/src/api/extendedIlr.ts`, `curriculum.ts` | Capture source/destination tokens before bootstrap; safely prime ILR/KSB; preserve simultaneous deduplicated bootstrap consumers. Invalidate before save; guard delayed responses and conservatively invalidate ambiguous same-account completions. |
| `frontend/src/api/dashboardTraining.ts`, `weeklyLearning.ts` | Guard module/week hydration; register a week target before asynchronous priming so scoped invalidation finds it. |
| `frontend/src/api/wizardLayout.ts` | Guard both published layout aliases and account changes across CSRF acquisition and publish completion. |
| `frontend/src/features/programme-suitability/api.ts`, `useSuitability.ts` | Associate accepted response objects with their originating account/resource/learner; reject stale or mismatched acceptance; guard CSRF-await/retry boundaries and delayed assessment/review writes. |
| `frontend/src/lib/sharedGetJson.ts` | Scope raw in-flight GET deduplication by account generation; reject previous-account results and retire the old sharing map when the account changes. |
| `frontend/src/api/__tests__/cacheGenerations.test.ts`, `cacheHydration.test.ts` | 31 new regression cases covering delayed reads/writes, logout, account switching (including adjacent async continuations), invalidation, simultaneous bootstrap consumers, TTL/deduplication, size bounds and every identified priming family. |
| `tools/performance_postgres.py`, `tools/run_performance_checks.py` | Owned sandbox lifecycle, fail-closed connection/network guards, synthetic fixtures, reproducible original-module comparison, metrics, query plans and real PostgreSQL race/rollback verification. |
| This report and `docs/performance-reliability-phase-1b-design.md` | Evidence, limitations, reviewable designs, complete backlog and rollback instructions. |

No application schema migration, dependency, deployment setting, infrastructure
service, F03/F05 implementation or unrelated refactoring is included.

## 5. Security, cache and PostgreSQL verification

- Backend targeted suite: **224 passed**. The deliberately induced provider and
  database error logs are expected assertions, not suppressed failures.
- Latest focused frontend run: **44 passed** across four files, including all 31 new
  cache tests plus existing assessment API and calendar freshness contracts.
- TypeScript `npm run type-check`: passed after the final application edits.
  `git diff --check`: passed.
- Real PostgreSQL: the original learner could select the employer party (200);
  the new implementation returns 403 after reading the synthetic learner through
  the actual authorization gate. Unit tests additionally cover another learner,
  anonymous/nonstaff identities, removal/default-party bypasses and live staff grants.
- Two different PostgreSQL backend PIDs reproduce the original inconsistent
  completion flag. With the change, PostgreSQL reports the second writer waiting
  on a lock until the first transaction completes; both signatures and `Signed`
  then agree. This tests this document workflow only.
- Injecting failure in the summary UPDATE returns 502 and rolls back the earlier
  signature UPDATE. A subsequent valid withdrawal clears the summary. Worker
  connections close afterward. The best-effort audit sink is mocked; durable audit
  delivery is not proven, and no real Azure upload/rendering occurs.
- Stale cache priming is refused after account/resource/key invalidation, including
  tokens captured before any cache entry exists. Current bootstrap data still
  primes without an extra GET; simultaneous bootstrap consumers share one fetch.
  The generic same-account GET response contract is retained: an invalidated
  request can still return to its original caller, but cannot populate its cache.
  Cross-resource priming has separate guards. This is not F03 multi-tab conflict
  resolution or a guarantee against every component-level stale state update.
- A superseded mutation may already have committed. It is never automatically
  replayed; the response is rejected as `AbortError` and affected same-account
  caches are invalidated. The UI may require a reload. Account-A completions never
  invalidate or prime account-B data. Existing 30-second TTLs and server permissions
  remain in place; cross-device changes and revoked permissions still require the
  existing server checks and a later multi-instance freshness design.

## 6. F01 compatibility boundary and remaining integrity design

The existing frontend signs a row, rebuilds a PDF containing the signatures, then
calls `replace_document_file`. Rejecting all signed replacements immediately would
break that legitimate workflow. A raw hash of the rendered PDF also changes when
a signature is added, so a hash column alone would not establish the intended
binding. Historical records contain signatures without a proven content version.

The safe partial changes preserve rows, recorded signatures, withdrawal behavior,
file retrieval, historical names and staff on-behalf signing. Generic employer
access was not expanded; the employer portal's statutory-document routes remain
separate. Development authentication bypass remains an explicit existing setting;
the sandbox forces authentication on.

**Remaining risk:** an authorized caller can still replace arbitrary PDF content
on a signed legacy row; signatures are not cryptographically bound to an immutable
document version. UUID blob names prevent accidental same-second overwrite only.
They do not establish content integrity, stop a row's path changing, or repair
previously overwritten blobs. Client-provided collection `signed` state and the
canonical ILR filing workflow also need the complete integrity review.

Proposed next design: additive immutable document-version records with server-derived
SHA-256 of canonical unsigned content/source revision; signing requests carry the
expected version/hash; signatures record verified actor/party and that version;
signed renderings are immutable derivative artifacts with their own byte hashes
and a manifest referencing the source and signatures. Server-render/validate new
derivatives rather than trusting arbitrary replacement bytes. Explicit revision
creates a new unsigned version and never silently transfers old signatures.
Represent historical bindings as unverified; do not invent a historical hash or
backfill it from today's mutable PDF. Inventory historical complete/partial
documents and review their completion/withdrawal workflow before enforcement.

Acceptance must include tampered bytes/source versions, sign-vs-replace races,
same-party retries, both-party signing, clearing/re-signing, historical partially
signed records, finalized ILRs, render/storage failures and unchanged access rules.
This remaining work is a review item, not implemented in Phase 1A.

## 7. Active implementation backlog — every finding retained

| Finding | Current classification | Next controlled work / acceptance evidence |
| --- | --- | --- |
| F01 Signing security/integrity | Improvement required — partial fix implemented | Complete reviewed historical/version/hash strategy above; prove sign/replace integrity and preserve valid historical workflows. |
| F02 Delayed cache hydration/account isolation | Already optimized for the identified paths after these changes | Keep regression suite; validate browser/account-switch behavior in staging. No assertion of global multi-device cache consistency. |
| F03 Answer revisions/lost updates | Improvement required | Review Phase 1B design, full wizard fixtures and revision/conflict matrix before implementation. |
| F04 External work under database locks | Improvement required | Measure AI, mail, PDF subprocess and extraction lock duration. Move remote/heavy work outside locks with revision verification; adopt durable processing only if measured demand justifies it. |
| F05 Allocation/withdrawal/approval order and aliases | Improvement required | Review lock ledger, one-alias transaction contract and mixed-workflow PostgreSQL tests. |
| F06 Optional backend cache configuration | Improvement required | The configured `config.cache_backends.ResilientRedisCache` import was not found; verify deployment path/prefix/isolation, repair or explicitly disable the unused option. Do not introduce Redis. |
| F07 Full learner/catalogue listings | Improvement required | Preserve the existing small projection and batched account lookup; add compatible pagination/search and payload budgets with the UI. Use populated reference fixtures, not query count alone. |
| F08 GET-side healing/runtime DDL | Improvement required | Move schema readiness to reviewed startup/deployment checks; inventory intentional lifecycle healing and preserve its business trigger before removing GET writes. |
| F09 Handoff snapshot consistency | Improvement required | Review read-committed multi-query snapshot assembly; retain receiver idempotency and test concurrent source writes and retries. |
| F10 Timeouts/retries/navigation | Improvement required | Bound contract polling attempts, centralize request deadlines/cancellation, honor retry semantics and protect general unsaved navigation. Never blindly retry mutations. |
| F11 Index/write amplification | Improvement required | Validate candidate duplicate indexes with real schema/query plans before removal; profile per-KSB updates and preserve signals/audit semantics when batching. |
| F12 Observability | Improvement required — local instrumentation added | Repair recorder routing deliberately, measure cache/SQL/pool/lock/external timing without PII, establish thresholds from measured workloads. |
| F13 File/CPU/memory/resource bounds | Improvement required | Measure extraction limits before full materialization, base64 PDF duplication, subprocess failure and orphan blob cleanup; prove leaks before alleging them. |
| F14 Frontend/build efficiency | Improvement required | Retain existing lazy routes; profile eager wizard step loading/context rendering. Review the tracked backup dependency tree separately; no unrelated deletion now. |
| F15 Load/isolation/deployment limits | Improvement required — sandbox foundation verified | Complete full fixtures, stress/spike/soak/recovery tests and actual instance/pool budget. Existing per-alias pool maxima are not a verified deployment capacity. |
| F16 Aptem source freshness | Improvement required | Define source refresh ownership/age/failure indicators; the reference table is a snapshot, not proof of live synchronization. Preserve withdrawal precedence. |
| F17 Newly evidenced reference-lookup plan | Improvement required | Investigate a safe bigint comparison/join preserving empty, malformed, leading-zero, oversized and historical identifiers. Compare populated plans and output equivalence before changing SQL/indexes. Numeric conversion currently causes repeated scans in the measured plan. |

### System-wide coverage beyond the numbered findings

| Area | Classification and verification boundary |
| --- | --- |
| Browser/HTTP caching, compression, CDN isolation | Unable to verify deployed headers/CDN/compression. Test authenticated/no-store behavior, logout/history, ETag variation and permission changes in a deployment-like browser run. |
| Frontend data caching/deduplication | Already optimized for the covered TTL/dedup paths; F02 generation protection now tested. Real cache hit ratios and cross-tab invalidation remain improvement work. |
| Backend cache TTL/invalidation/stampedes | Improvement required (F06/F12). Process-local caches cannot be assumed coherent across instances; do not cache critical authorization/signature state by TTL alone. |
| Distributed caching, Redis/Celery/WebSockets/additional workers | Not applicable to this phase; potential future improvement only after measured need and a simpler-alternative comparison. |
| Batching/pagination/cancellation/prefetch/payloads | Improvement required (F07/F10/F11/F13); keep existing successful deduplication, prefetch limits and directory projection. |
| Connections/query plans/indexes/transactions/locks | Improvement required (F03/F05/F11/F15/F17); F01 transaction verified, production pool saturation and plans unverified. |
| Races/idempotency/concurrent autosave | Improvement required; narrow document/cache races tested, broader lost updates remain open. |
| Background jobs/scheduling/asynchronous processing | Potential future improvement; first shorten transactions and measure long tasks/outbox reliability. No added worker justified yet. |
| Memory/CPU/connections/long processes | Improvement required (F13/F15); local CPU/allocation and worker-close checks exist, no soak/leak or production exhaustion claim. |
| Timeouts/backoff/circuit breakers/rate limits/backpressure/degradation | Improvement required for existing timeout/retry paths; circuit breakers and global backpressure are potential future improvements requiring measured failure/queue patterns. |
| Rendering/bundles/lazy loading/navigation/responsiveness | Improvement required (F14/F10); existing lazy routes retained, no new browser Web Vitals or current build-size claim. |
| Deployment/horizontal scale/multi-instance compatibility | Unable to verify live topology/configuration; review process-local caches, runtime schema flags and aggregate pool sizes before scaling. |
| Load/stress/spike/soak/concurrency/failure recovery | Improvement required; only bounded local view load, document concurrency and rollback verified. Full scenario matrix remains active. |
| Logging/profiling/metrics/tracing/bottleneck detection | Improvement required (F12); local SQL plan exposed F17, deployed end-to-end tracing remains unverified. |

Prioritize the remaining F01 integrity decision and F03/F05 correctness gates,
then F04/F10/F12 and measured F07/F17 work. Retain all other findings for subsequent
independent reviews. Business scenarios still needing full integration fixtures:
simultaneous staff/learner autosave, onboarding submission, programme allocation,
withdrawal/approval, AI generation, report generation, canonical document signing
and recovery from storage/mail/AI outages.

## 8. Reproduction and cleanup

From the repository root in PowerShell (uses only the dedicated local sandbox):

```powershell
backend/.venv/Scripts/python.exe -B tools/performance_postgres.py --provision
backend/.venv/Scripts/python.exe -B tools/run_performance_checks.py --baseline --output comparable-baseline.json
backend/.venv/Scripts/python.exe -B tools/run_performance_checks.py --output comparable-after.json
backend/.venv/Scripts/python.exe -B tools/run_backend_checks.py enrolment_api.tests_document_signing enrolment_api.tests_document_schema enrolment_api.tests_bksb enrolment_api.tests_eligibility_form enrolment_api.tests_eligibility_invitation enrolment_api.tests_eligibility_exception enrolment_api.tests_ilr_finalisation enrolment_api.tests_wizard_layout enrolment_api.tests_cv_job_documents
```

Run the PostgreSQL measurements sequentially, with no other benchmark against this
fixture. The scripts deliberately do not load `.env`, invoke `manage.py migrate`,
or accept a production/shared connection URL. If a sandbox was interrupted during
fixture creation, inspect/destroy only that owned sandbox and provision it afresh;
do not delete records from an unknown database to make a rerun pass.

From `frontend`:

```powershell
npm.cmd test -- src/api/__tests__/cacheGenerations.test.ts src/api/__tests__/cacheHydration.test.ts src/features/programme-suitability/__tests__/api.test.ts src/api/__tests__/learnerCalendarFreshness.test.ts --maxWorkers=2
npm.cmd run type-check
```

The broader comparison command is `npm.cmd test -- src/api/__tests__
src/features/programme-suitability --maxWorkers=2`; it is expected to retain the
known baseline failures until that separate backlog is resolved. Windows Vite
needed approval to start its local child process; the restricted run failed before
test execution. Docker also required access to its local engine pipe. Neither
required a connection to production or an external application.

To remove only the recorded owned synthetic container, retaining measurement logs:

```powershell
backend/.venv/Scripts/python.exe -B tools/performance_postgres.py --destroy
```

Its tmpfs data is disposable. Credentials/configuration are removed by this command;
the next `--provision` creates a new isolated identity. No other containers/volumes
are targeted.

## 9. Compatibility, risks and rollback

F01 remains partially open as explicitly described. F02 rejects superseded async
responses but does not solve optimistic concurrency on the server. A successful
write whose response is retired may require reload; do not automatically replay it.
Historical signatures and business workflow fields were not migrated or rewritten.
Best-effort document audit remains best-effort, with a crash window after commit;
durable auditing is a separate design decision.

For rollback after an eventual reviewed release, revert the focused application
changes as one cache-client unit (callers now require generation tokens), rebuild
the frontend, and require a browser reload to discard old in-memory caches. Revert
the document change separately only with awareness that it reopens the verified
authorization and completion race. There is no application database migration to
reverse. UUID-suffixed blobs remain readable by the old code because paths are
stored data; do not delete signed blobs or historical rows. Remove the owned local
test container using the guarded cleanup command when no longer needed.

The changes remain uncommitted for review. Do not use a blanket reset/clean to
discard them if other work has been added; reverse only the reviewed file changes.
