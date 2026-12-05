# Enrolment performance and reliability roadmap

Updated 2026-12-05 on `performance-reliability`. The starting revision remains
`6419b43b44afd1876f9b1857887f05f6d67f71e6`. The [Phase 0/1A report](performance-reliability-phase-0-1a.md)
retains the original baseline. The [Phase 1B design](performance-reliability-phase-1b-design.md)
describes the larger concurrency contracts.

## Transfer checkpoint and latest integration preflight

This checkpoint preserves the candidate before integrating `main`. To resume
on another computer, fetch and check out `origin/performance-reliability`.
Start with this section and keep the feature branch separate until the owner
authorises integration. The release assessment below predates the fetch.

The last preflight fetched `origin/main` at
`629dea6774942d2c0c0cb97338a1f7f4ac1f29b6`, 19 commits after the checkpoint's
base. Ten incoming paths overlap candidate edits. A read-only three-way file
comparison found six conflicting hunks across five files.

| Path | What to reconcile after approval |
| --- | --- |
| `frontend/src/pages/users/BoardPage.tsx` | Preserve upstream's shared Functional Skills UI alongside candidate invalidation, refresh and loading behavior. |
| `frontend/src/pages/users/__tests__/boardPage.test.tsx` | Move relevant status-save and evidence assertions to the current workflow while preserving the upstream snapshot checks. |
| `frontend/src/pages/learner/onboarding/reviews/form.tsx` | Combine upstream's review changes with the form loading skeleton. |
| `frontend/src/pages/users/wizard/WizardContext.tsx` | Reconcile the Functional Skills status callback with the revision-aware provider, its value and dependencies. |
| `frontend/src/pages/users/wizard/WizardPage.tsx` | Reconcile upstream wizard context imports with the staff loading placeholder. |

The current candidate passed 23 identity-checked local PostgreSQL workflow
checks and 12 database-free legacy signing and handoff tests. The off-state
cases covered legacy answer saves, rejection of new immutable issuance, and
access to existing issued history. A socket-blocked standalone settings probe
confirmed both safe defaults, process-local caching with a leftover Redis URL,
and rejection of mismatched database aliases. The 21 Chrome loading scenarios
and earlier benchmarks are evidence for this candidate. The combined tree
still needs focused checks after the conflicts are reconciled.

The saved comparison matched 39 frontend failure headings, 18 backend
assertions and nine backend errors, and ten document-fixture failures.
Historical PLR fixtures report nine errors on both checkouts. The seven extra
failures seen during the broad loading test run passed on serial reruns against
both checkouts. The owner still needs to disposition the baseline failures
before an integration merge. The deployment and activation gates below remain
in effect. Keep `ENROLMENT_IMMUTABLE_DOCUMENT_ISSUANCE=0` and
`ENROLMENT_ANSWER_REVISION_MODE=off` for ordinary release verification.

The ignored `private/performance-reliability/` directory holds raw evidence.
If exact historical comparisons are needed, retain the sanitized
`release-final-frontend.log`, `release-final-backend.log`,
`release-final-pdf-fixtures.log`, `release-pdf-baseline.log`,
`release-mixed-soak.json`, `loading-browser-final.json`,
`loading-focused-extra.log`, the two `loading-recheck-*.log` files,
`integration-flags-off-postgres.log`, and `integration-legacy-signing.log`
in approved company storage. The summaries and reproduction commands in this
roadmap travel with Git. Recreate the Chrome bundle and generated PDF renderer
with the frontend build, and provision a fresh isolated PostgreSQL sandbox on
the new computer. Its `postgres.json`, `postgres.env`, and container identity
are machine-local. Use the company process for local environment credentials.

## Release candidate

The worktree was compared with the starting revision, local `main` and the
available local `origin/main` reference. They all point to
`6419b43b44afd1876f9b1857887f05f6d67f71e6`. The comparison includes new source,
SQL, tests and tools alongside the tracked diff. The local connection manifest,
test logs, browser bundles and generated PDF runtime are ignored. The hosted
deployment topology and remote branch freshness remain unverified.

The local stabilization and verification pass supported preparing a gated
candidate at the starting revision. The later fetch identified the integration
conflicts above. Merge approval still requires the owner to disposition the
exact existing regression failures recorded here. Immutable issuance and
required wizard revisions have separate activation gates.

| Gate | Criteria |
| --- | --- |
| Integration | Review the unchanged failures and remaining risks below. Treat unverified audit persistence, branch regressions and unsafe rollback as blockers. Keep the guarded test evidence with the review. |
| Activation | Keep immutable issuance disabled and wizard enforcement off in shared deployments. Immutable issuance needs the operator and linked-employer workflows, a documented decision on employer access when a learner changes employer, and an LMS contract for versioned artifacts. Required wizard revisions need a complete writer inventory and rollout verification with existing clients. |
| Deployment | Review the target schemas, aliases, ingress cache rules, pool limits, service deadlines and retention ownership. Use the reviewed additive SQL with feature gates disabled. The browser uses the new directory response contract on ordinary visits, so release the backend before the frontend. |
| Existing issues requiring owner review | Accept or resolve only the explicitly classified test backlog below. The document fixtures still exercise historical date, signature, and fresh-copy behavior. Preserve those assertions pending a resolution. |
| Optional future improvements | Additional indexing, a transactional export snapshot, deployed cache instrumentation and wider pool sizing depend on representative evidence or an agreed business requirement. |

### Integration preflight · Loading and pending states

The shared skeletons reserve their layout immediately and become visible after
140 ms. Short reads can settle within that window. Skeleton shapes are hidden
from assistive technology and slow sections have a named status. The shared
shimmer stops after three cycles and is static when reduced motion is enabled.

| Journey | Existing | Improved |
| --- | --- | --- |
| Users and organisations | Users already had skeleton rows, progressive secondary reads and retained search results. Organisations had a generic list placeholder. | Users reserves one eight-row page and marks initial and paging reads busy. Organisations retains its previous page during filtering or paging and temporarily disables its controls. |
| Learner profile and staff wizard | The profile already preserved its active tab on refresh. Loading the profile, wizard and some profile tabs showed text or a spinner. | The profile reserves its hero, summary, tab strip and panel layout. Documents and reviews load independently. The wizard reserves its banner, progress rail and step panel. |
| Programme Structure, eligibility and wizard builders | Administrative chrome and toolbar actions already render independently. | Reused delayed list and form placeholders inside the current chrome. Programme Structure keeps the current results visible during a same-resource refresh. Wizard version changes retain the current editor visually while the requested version loads. |
| Eligibility applications and public application | The list already distinguished errors and empty filters. The public application kept its outer frame. | The previous page and its statistics remain visible during filtering and pagination. The public form reserves its field area during the initial request. |
| Documents Builder, employer and learner documents | Category controls, document states and signing actions already existed. | Delayed rows occupy the document table and employer queue. Learner compliance retains document cards during signature-status refresh. Selected record actions are unavailable during the applicable refresh. |
| Learner onboarding, reviews, first session and account settings | Initial learner onboarding, review lists and first session already used skeletons. | The existing loading regions have named statuses and delayed visibility. Review forms and About You reserve their actual field and profile layout. |
| Coach directory, first-session administration, contracts and Suitability &amp; RPL | Administrative filters, the booking list placeholder and action feedback were already present. | The coach directory uses a card grid. Contract list and builder waits use separate layouts, and the list remains visible during pagination. The RPL tab reserves its evidence panel and sidebar while the Board remains visible. |

**Intentionally unchanged.** Sign-in and session checks, booking handoffs, the
LMS transfer screen and outcomes, and local feedback during saving, uploading,
previewing and signing keep their purpose-specific UI. Loads for a new account,
learner or employer display that resource's pending state. Existing permissions,
request caching, signing rules and database behavior continue through their
previous entry points.

Chrome passed 21 synthetic scenarios, including mobile reduced motion,
initial loads, warm navigation, independent profile panes, retained results
during filtering and pagination, and error and retry states. The simulated PDF
upload kept its pending feedback on the upload button. The subsequent profile
refresh kept the Documents tab open. The reduced-motion profile check measured
the placeholder and loaded hero widths within 2 px of one another at 390 px.
The checks exercised local UI and simulated responses. The earlier integration
and activation gates still apply to live signing and deployment.

The production bundle, TypeScript, lint for touched application files, and
diff checks passed. The first focused Vitest run passed all 236 tests. The
broader focused run recorded 276 passes and 12 failures. Five matched the
saved baseline, including three earlier-version cases in Eligibility Builder
and two residency-confirmation cases in the public application. The remaining
seven passed when rerun serially on both the candidate and the unchanged
checkout. Six had timed out in the broader run and one had observed an
unexpected postcode lookup. The broader run and both reruns are retained with
the isolated preflight logs.

Reproduce the browser checks from the repository root in PowerShell. The contract
flags here are scoped to the local fixture build. The browser server binds to
loopback and blocks outbound requests. All accounts, document responses and
upload results in this run are synthetic.

```powershell
Push-Location frontend
$env:VITE_CONTRACTS_ENABLED = '1'
$env:VITE_CONTRACT_SIGNING_ENABLED = '1'
npm.cmd run build -- --outDir ../private/performance-reliability/bundle-loading-preflight --emptyOutDir
Pop-Location
node tools/benchmark_users_browser.mjs private/performance-reliability/bundle-loading-preflight 'C:/Program Files/Google/Chrome/Application/chrome.exe' --loading-states
```

### Stabilization changes and current measurements

The Users search still runs on the server. The typing delay is 100 ms. Enter
submits immediately and clearing the field starts a read immediately. During
search the table retains its previous rows and marks them unavailable for
interaction while the result updates. Export and page controls wait for the
active result. The request layer keeps its in-flight deduplication, and a late
response cannot replace the newer search.

The earlier 21 ms number represents filtering a fully downloaded list in
memory. The following six-context comparison uses two paged versions, the
same synthetic 1,000 learners and a fixed 200 ms response delay. Times are
medians. Independent medians may not add to the median total.

| Stage | Prior paged UI | Stabilized paged UI |
| --- | ---: | ---: |
| Input to request, including debounce | 168 ms | 128 ms |
| Request to headers, including the injected 200 ms | 220 ms | 212 ms |
| Headers to decoded JSON | 0.65 ms | 0.55 ms |
| Decoded JSON to visible results | 5.75 ms | 5.75 ms |
| Input to visible results | 397 ms | 346 ms |

The search endpoint is unchanged. The earlier authenticated PostgreSQL profile
measured its API at 37 ms p50 and 56 ms p95. That profile includes server and
loopback processing, and is independent of the synthetic browser delay.
The current browser comparison measured about 1.07 to 1.08 seconds for the
first directory row. Field Web Vitals remain unverified.

Two real Chrome tabs observed the same synthetic data. After import validation,
the second tab stayed at 1,001 users. After one confirmed import its total
updated to 1,002 automatically. The browser storage message is an opaque UUID.
The directory publishes confirmed learner, staff, employer and import changes.
Bulk attendance publishes one notice per completed batch with a successful
change. Receivers refresh through their own authenticated session.

The cross-tab scope is the Users directory on one browser origin. Wizard and
other resource freshness still use local generations, revalidation, and the
server's authoritative revision where available. Live directory reads retain
only the in-flight request. Other opted-in display snapshots still use the
existing 30-second TTL and a maximum of 200 entries per resource. The five-minute
window applies only to views that show previous display data during revalidation.
Cross-device and multi-instance invalidation depend on the next server read or
an explicit rollout protocol. Field hit ratios and the deployed asset policy
remain deployment checks.

Export reads a filtered set in bounded pages. It stops before download when
it observes a changed total, a duplicate identity or another-tab notice during
the operation. Equal-count changes outside the observed browser can still produce
rows from different times. The existing operational export has no documented
point-in-time requirement. An evidence export would need an explicit snapshot
contract agreed with its owner.

For existing document revisions that keep historical signatures, the server
prepares a fingerprint-bound PDF candidate before taking write locks. It
rechecks the preview token against the locked draft and verifies the finalized
snapshot against the candidate before filing bytes. A completed preview can be
reused. Three guarded workflow tests passed, including unchanged historical
provenance, renderer failure, a draft changed during rendering, and duplicate
finalisation. Legacy fresh-signature rendering still depends on its authoritative
signing envelope and remains a distinct activation and profiling scope.

### Stabilization verification and failure classification

Eleven Chrome fixture routes reached their expected headings with zero page
errors and no unavailable fixture reads. They cover sign-in, the administration
landing redirect to Users, Learner Profile, Suitability and RPL, documents and
evidence, onboarding, Skills Radar with a saved rating and six synthetic
competencies, Programme Structure, eligibility, the wizard builder, and
compliance templates. The RPL fixture is a valid pre-report state. Separate
contract signing and LMS participant dashboard interactions require fuller
fixtures. The synthetic read pass is a single observation per route. Prior
before-and-after profiles below are retained for materially changed journeys.

The full frontend run passed **2,138 of 2,177**. All 39 failure headings
matched the preserved release predecessor exactly. The final focused frontend
run passed all 18 cases, including permission-change revalidation and export
rejection on duplicate rows, changed counts and a second-tab mutation. The
backend unit run repeated the exact 18 failures and nine errors. Schema and
diagnostic tests passed 26 cases and repeated the two missing-command errors
already counted in the backend unit run. TypeScript, changed-file lint and
the production build are separate gates from repository-wide lint, which
still reports one control-character-regex error and nine editor warnings.

The three suites using the existing document runner passed 18 of 28 cases.
Their ten failing cases also reproduce on the unchanged starting checkout.
They cover fresh-signing and role flows on the retained document types,
blank-copy issuance and pinned learner date fields. The three frozen-candidate
checks pass separately. These ten database-fixture failures are distinct
from the database-free backend results and require owner review before
changing the workflows.

In the 39 frontend failures below, the newer unified radar tests explicitly
require module cards without the old assessed-count label, while the category
controls deliberately keep `Confirm & next` within the active category.
The older module labels and cross-category progression fixtures therefore
need reconciliation with the current presentation contract. The rating,
historical-value and progression assertions remain enabled. Eligibility
version, onboarding, learner-date and document-creation failures retain
their exact existing reproducers. The local data and judgment needed to
distinguish all of those fixtures from existing product defects remain open.

### Final isolated PostgreSQL and sustained workload

All **23 PostgreSQL workflow checks** passed. New coverage established that
approval and reconciliation wait on the same assessment and observe the
committed plan marker, Programme Structure rejects a stale shared draft
after waiting for its lock, and historical immutable artifacts remain
readable with issuance disabled. The contention tests verify the exercised
lock boundary, stale publication and exact reconciliation replay. Successful
mixed plan application and publication on a deployment-like schema still need
their own verification.

The KSB test recorded real committed audit rows in the existing curriculum
history tables. It verified attributed create, note-only update and deletion
events, original scores and no additional history for an unchanged answer.
The rolled-back replacement left the assessment and its history unchanged.
The paired 71-answer benchmark retains the 434 to 222 SQL reduction with the
sink mocked. Skipping unchanged ORM saves would change their `updated_at`
behavior and skip existing receivers. Keep the verified path.

The isolated sustained workload ran **20 minutes** and served **11,757**
authenticated requests at **9.79 requests per second** with zero unexpected
responses. The final stored wizard answer matched the last successful save.
The periodic stale revision and unowned employer reads returned their expected
409 and 404 statuses, and normal traffic continued afterward.

| Role | Requests | Expected rejections | p50 / p95 / p99 |
| --- | ---: | ---: | ---: |
| Staff | 4,044 | 0 | 37 / 59 / 98 ms |
| Learner | 3,667 | 122 | 63 / 118 / 185 ms |
| Employer | 4,046 | 80 | 37 / 58 / 95 ms |

The process used 234 seconds of CPU. Its Windows working set rose from
112 MiB to 152 MiB. The average rose from roughly 138 MiB in minutes 2–5
to 149 MiB in the final three minutes. The runner retains timing samples
and the machine served other local checks during part of the run. The cause
of the working-set growth and behavior at a longer plateau remain unverified.
There were two to five database connections and no lock waits in 240
five-second samples. Independent workflow tests deliberately observed lock
waits, and the shorter two-connection pool exercise below measured queue
recovery. These are local synthetic workload characteristics.

Reproduce the sustained run with
`backend/.venv/Scripts/python.exe -B tools/run_workflow_postgres_checks.py --mixed-soak-seconds 1200 --soak-output release-mixed-soak.json`.
Run the ordinary PostgreSQL suite after it exits because the tools share
synthetic fixtures. The detailed measurements remain in the ignored
benchmark directory.

## Finding status

| Finding | Status | Evidence and work still required |
| --- | --- | --- |
| F01 Document signing | Partial, new issuance verified locally and gated | Added append-only issue records with SHA-256 version binding, separate unsigned and signed artifacts, scope checks, withdrawal history and a staff audit download. PostgreSQL and Django session/CSRF checks covered a simultaneous signing conflict, retry, exact bytes, corrupted storage and legacy replacement denial. Explicit external originals retain their filed status and their provenance. Existing unversioned signing still needs a caller inventory. LMS v1 does not transfer the new records and the existing signing UI does not yet use them. |
| F02 Cache isolation | Verified for scoped account and directory paths | Account changes clear memory snapshots and hide former protected content. A late session check cannot restore an account after logout. Users tabs receive opaque mutation signals after confirmed directory writes and re-read through their own session. Deployed hit ratios and cross-device revalidation remain open. |
| F03 Lost updates | Partial, gated implementation verified | PostgreSQL covered staff/learner concurrency, `off` through `required`, timeout-style replay, expired and pruned receipts, and rollback of real projections. After a conflict the wizard can load the current version and retain a comparison for manual re-entry. Finalisation, layout, ULN, PLR and all other writers still need a complete verification matrix before enforcement. |
| F04 Locks around external work | Partial | Kept-signature document finalisation verifies a PDF candidate rendered before the write transaction. New immutable issues, AI/report, CV and review email retain their shorter lock boundaries. Legacy fresh-signature rendering still reads the signing envelope inside its transaction. |
| F05 Allocation and approval lock ordering | Boundary verified, broader integration open | Same-learner operations acquire Assessment before the learner. The cohort lock precedes pool and group locks. PostgreSQL verified opposite transfers, last-seat and withdrawal rollback, the shared approval/reconciliation boundary, and stale draft rejection after a publication wait. Full concurrent write paths across deployed schemas remain a release verification step. |
| F06 Optional Redis | Complete for misconfiguration | Process-local Django cache remains the supported configuration. A Redis URL now produces a warning without echoing credentials or attempting a connection. Multi-instance cache semantics do not change. |
| F07 Listings and payloads | Users migration stabilized | The mixed directory reads an eight-row learner page and independently loads global facets. Search and CSV remain server-filtered. Verified search input timing, superseded responses, a two-tab import and concurrent export guards. Further changes to offsets, secondary sources and other listings depend on workload evidence. |
| F08 Runtime DDL and GET writes | Partial | Complete document and evidence schemas now take a catalog read on first use. PostgreSQL verified the evidence probe and that rollback cannot memoize readiness. Existing missing-schema bootstrap remains supported. Wizard layout publication still applies its declared schema plan inside the validated publish transaction. Other runtime DDL and GET lifecycle changes need independent coverage. |
| F09 LMS handoff | Partial, receiver v1 replay verified locally | PostgreSQL kept the learner and login paired under a concurrent snapshot edit. The signed receiver rolled back a late login-identity conflict and accepted a retry on the synthetic destination. A repeat after acceptance returned `already-accepted` with one receipt, one learner and one login. Live receiver schemas and immutable issue transport remain release gates. |
| F10 Deadlines and retries | Partial | Existing contract, autosave and AI deadlines retained. Shared learner GET reads now respect `Retry-After` seconds or HTTP dates within their existing total deadline. Longer guidance stops automatic retries. General provider and navigation deadlines still need per-call review. |
| F11 Query/write amplification | Complete for the KSB optimization | A PostgreSQL KSB resave preserves the original Django receivers and timestamps. The paired 71-answer test retained 222 SQL statements versus 434 with the sink mocked. Committed audit rows independently verified attribution, historical scores and rollback. Further selective persistence would change timestamp or receiver behavior. Deployed query and index profiles remain open. |
| F12 Observability | Partial | Bounded diagnostic ingestion and allowlisted headers retained. Slow logs include aggregate pool counters for queried aliases. Local HTTP records SQL counts, compression, CPU and errors. An eight-client burst verified checkout saturation and recovery with a two-connection pool. Deployment aggregation, cache hit ratios and provider latency collection remain open. |
| F13 Resource efficiency and storage | Partial | CV text accumulation stops at its existing limit. PNG dimensions are validated before pixel conversion. Document storage cleanup removes candidate blobs only when a revision conflict proves they cannot be referenced. A bounded read-only inventory checks references to originals and every archived derivative. Retention and deletion of ambiguous candidates remain pending. |
| F14 Frontend bundle/rendering | Stabilized for exercised routes | The wizard and Board defer browser PDF generation. The Board cancels obsolete reads and keeps its open tab while refreshing. The revised directory preserves previous rows during a pending search. The successful synthetic browser journeys below verify read-side rendering, with field INP and full signing/report interactions open. |
| F15 Isolation, concurrency and scaling | Local release profile complete | Guarded PostgreSQL 18.6 and 23 workflow checks, loopback HTTP, Chrome comparisons, bounded pool saturation and a 20-minute mixed-role soak. Deployment-like topology, remaining database fixtures and field resource limits stay separate. |
| F16 Aptem reference freshness | Partial | Blank and missing source statuses retain the last known reference value and timestamp. Conflicting source results abort before any refresh writes. A valid explicit status can supersede a withdrawal. The read-only linked/missing/stale count is unchanged. Source ownership, refresh cadence and age policy still require agreement before scheduling. |
| F17 Aptem lookup | Complete | Replaced the cast on indexed `ID` with a range-checked bigint cast on the learner identifier. Preserved trimming, ASCII digit and length rules, leading zeros, zero, maximum bigint, and invalid/overflow behavior. Full SQL row equivalence proved at 1,000 and the 20 compatibility cases at every scale. |

## Measurements

### Current verification for the Users migration and KSB saves

The Users page uses `directory=users` for filtered learner totals, bounded rows
and attendance mode. `directory=facets` supplies the global learner and active
counts and the programme/cohort/group, type and case-owner facets. Learners keep
their ID order before staff and employers. The paged contract also validates
explicit sort modes and supplies an ID tie-breaker. Search coalesces typing
bursts for 150 ms. Failed secondary sources produce a retry message and block
export so a partial directory cannot be mistaken for a complete report.
The API responses remain account-authorized, private and no-store.
The prior Export control on this route had no download handler. The new
CSV reflects the applied filters and mixed ordering. It reads 200 learner
rows per request and escapes spreadsheet formula cells.

On authenticated loopback HTTP with 1,000 synthetic learners, the uncompressed
full result was **504,885 bytes**. An eight-row result and facets used **4,364
bytes** in total. Facets vary with the number of distinct placements and
owners. The process used fresh unpooled connections and a seeded PostgreSQL
database. The first request included process and connection setup. There was
no database cache flush and no shared deployment traffic.

| Case | Requests / clients | p50 / p95 ms | SQL statements | Wire bytes |
| --- | ---: | ---: | ---: | ---: |
| Full learner result | 60 / 2 | 107.01 / 153.97 | 4 | 28,795–28,892 |
| Eight-row page | 100 / 2 | 32.35 / 41.61 | 6 | 601–699 |
| Global facets | 60 / 2 | 38.41 / 49.93 | 6 | 80 |
| Eight-row search | 100 / 2 | 37.43 / 55.84 | 6 | 601–695 |
| Page spike | 120 / 8 | 77.88 / 90.86 | 6 | 601–699 |
| Page recovery | 60 / 1 | 25.81 / 31.82 | 6 | 600–698 |

All 500 load-stage requests succeeded. Two-client server-process CPU time
was 3.484 seconds for 60 full reads and 1.922 seconds for 100 page reads.
The older 50-row response and its four-statement budget are unchanged. For
this fixed eight-row fixture, watch for more than six statements per request
or 5 KB uncompressed for the first learner page plus facets. Evaluate other
facet distributions and the full mixed page independently.

On a 71-answer resave, the per-answer SQL fell from 434 to 222. The first
paired measurement was 558 to 324 ms. Both measurements retain the installed
audit receivers and mock the sink, with the exact same 71 audit calls.
New, updated, unchanged and removed rows were checked in PostgreSQL alongside
timestamps, original scores, stable IDs and rollback. The transaction-level
timing is one sample and includes Django and SQL work. Deployed latency and
lock duration remain unmeasured.

The bounded tab-local cache fixture recorded ten hits, three misses, one
expired entry, one coalesced read, one eviction and one invalidation. This
exercises the counters and the default cache behavior. The application-wide
hit ratio remains unmeasured. The counters record totals only.

### Chrome comparison and wider journey inventory

Six fresh browser contexts used the same synthetic network delays of 200 ms
for learners, 1,000 ms for staff and 300 ms for employers. Browser interception
disabled HTTP caching and blocked external traffic. The browser measured
search to the exact table update using a DOM observer. Initial load medians
include Playwright's locator observation delay.

| Users measure | Progressive full-list UI | Paged UI |
| --- | ---: | ---: |
| First learner row | 958 ms | 952 ms |
| All-source totals visible | 1,791 ms | 1,784 ms |
| First contentful paint | 154 ms | 148 ms |
| Largest contentful paint | 678 ms | 650 ms |
| Search to matching row | 21 ms | 410 ms |
| Initial synthetic learner JSON | 267,705 B | 2,440 B |
| Initial JavaScript bytes | 701,028 B | 611,703 B |

First-row rendering kept the prior progressive behavior. Search now includes
the typing debounce, server round trip and rendering. Layout shift was zero in
these samples. Warm browser cache and field INP remain unverified.

The separate journey pass loaded each route once. Only the Learner Profile
received a complete primary record. Unimplemented service fixtures answered
503 so the record captures the remaining request waterfall and error UI.
The login test stayed signed out. Administration home redirected to Users.
Browser profile results for each journey remain beside the other ignored
benchmark outputs.

| Route exercised | Initial JavaScript before and after | Observed API attempts after |
| --- | ---: | ---: |
| Sign-in shell | 451 KB → 452 KB | 1 |
| Administration home redirect | 701 KB → 612 KB | 6 |
| Learner profile | 1,717 KB → 795 KB | 14 |
| Programme Suitability and RPL tabs | 1,717 KB → 795 KB | 4 |
| Documents and evidence tab | 1,717 KB → 795 KB | 10 |
| Staff onboarding wizard initial step | 991 KB → 992 KB | 4 |
| Skills Radar shell | 991 KB → 992 KB | 5 |
| Programme Structure | 722 KB → 723 KB | 2 |
| Eligibility builder | 633 KB → 634 KB | 2 |
| Wizard builder | 801 KB → 802 KB | 3 |
| Compliance templates shell | 1,413 KB → 1,415 KB | 2 |

Deferring the Board's editor and PDF renderer removed about 922 KB of
initial uncompressed JavaScript in the browser. The single profile ready
observation was 964 to 952 ms. It is insufficient for a latency claim.
The profile still issues multiple ancillary reads, including coach, evidence
and programme lookups. The next useful profile needs complete fixtures for
those reads and for the wizard, reports and templates. The contract signing
route was gated in the measured bundle. Separate LMS dashboard, contract
interaction and full browser workload measurements remain unverified.

### Mixed-role soak and PostgreSQL pool

Three paced workers ran for **420 seconds** using authenticated Django test
clients with real isolated PostgreSQL connections. Staff alternated Users
and document reads. A learner read and saved wizard answers. An employer
loaded an authorised document queue linked to a synthetic learner and PDF
record. The employer fixture substitutes the older review/contract sources.
Dedicated workflow checks cover simulated storage and AI failures.

| Worker | Requests | Expected rejections | Unexpected responses | p95 |
| --- | ---: | ---: | ---: | ---: |
| Staff | 1,362 | 0 | 0 | 99 ms |
| Learner | 1,145 | 38 stale revisions | 0 | 208 ms |
| Employer | 1,362 | 27 unowned routes | 0 | 100 ms |

The 3,869 requests used 106 seconds of server-process CPU time. At five-second
intervals PostgreSQL showed two to four connections excluding the monitor and
no sampled database lock wait. The Windows working set ranged from 58 to
134 MiB. It started at 114 MiB and ended at 115 MiB. Separate verification
processes ran on the same host. Leak behavior and production capacity remain
unverified. An earlier attempt exercised the employer's
missing-template-schema fallback. The final run supplied the corresponding
synthetic schema and asserted the linked document was returned.

The separate authenticated HTTP pool check constrained each local alias to
two connections. Eight clients sent 120 reads at 94 requests per second with a
97 ms p95 and zero errors. On the serving alias 118 checkouts queued and
accumulated about 5.84 seconds of wait across requests. Both connections were
available and the queue was empty afterward. One-client recovery sent 40 reads
with a 32 ms p95, no further queued checkouts and zero errors. This deliberate
saturation exercise used one process and does not set a deployment pool size.

### Historical Users page and authenticated HTTP snapshots

Chrome tested the previous local bundle and the revised bundle on the same
loopback fixture. Each used six fresh browser contexts with 1,000 synthetic
learner rows and one staff row. Learner, staff and employer responses had fixed
delays of 200, 1,000 and 300 ms respectively. Browser interception blocked
external requests and disabled HTTP caching. Each named API was called once per
load. The first visible learner row moved from a median of **1,967 ms to
1,014 ms**. All-source totals appeared at a median of **1,974 ms to 1,853 ms**.
Median first contentful paint was 132 ms and 176 ms, respectively. Median
largest contentful paint was 622 ms and 760 ms. The first-row gain represents
an earlier usable table, while these paint measures did not improve. Recorded
layout shift was below 0.001 in every run. The benchmark did not measure INP or
a true warm browser cache. Results are in `users-browser-before.json` and
`users-browser-after.json` in the ignored benchmark directory.

A follow-up check of the production build filtered the loaded 1,000-row list
to one synthetic learner. The six-run median from entering the query to the
one-row result was 64 ms. No additional directory API request was made. This
isolated interaction uses the loaded list and is a separate measure from INP.

Real loopback WSGI requests used the enrolled test staff member's session cookie,
Django middleware, two logical aliases and the existing GZip policy. An
anonymous call returned 401. All 340 authenticated load-stage calls succeeded.
Uncompressed response sizes were 504,885 bytes for the full 1,000-row response
and 25,272 bytes for 50 rows. Both used four SQL statements including session
and grant checks. These are side-by-side representations served by the same
working tree, rather than a serial code-revision comparison.

| Case | Requests / workers | p50 / p95 ms | Requests/s | GZip bytes |
| --- | ---: | ---: | ---: | ---: |
| Full directory | 60 / 2 | 135.38 / 173.22 | 14.53 | 28,836–28,933 |
| 50 rows | 100 / 2 | 37.18 / 59.66 | 48.51 | 1,819–1,917 |
| 50 rows, spike | 120 / 8 | 101.74 / 132.95 | 76.00 | 1,819–1,917 |
| 50 rows, recovery | 60 / 1 | 30.73 / 41.10 | 30.76 | 1,821–1,918 |

These were unpooled runs with PostgreSQL already seeded. The first authenticated
full request took 891 ms, and the next first paged request took 31 ms. Their
different request order prevents a cold-cache speedup claim. Process CPU time
was 4.17 s for the full stage and 2.08 s for the paged stage. There are too few
samples for a useful p99 at these stages.

The later three-minute authenticated HTTP soak used four concurrent clients on
the 50-row route. It completed **9,967 requests with zero errors** in 180.05 s
at 55.36 requests/s. The p50/p95/p99 were **70.89/104.59/135.52 ms**. The process
used 269.11 CPU seconds across its threads, including the local client and WSGI
server. Each request used four SQL statements. After the soak, 40 requests at one
client passed at p50/p95 of 31.37/57.54 ms. This measures synthetic sustained
directory traffic. It leaves memory trends, pooled saturation and a longer
mixed-actor workload unverified.

In the same benchmark command, the 40-sample RequestFactory directory stages
used two SQL statements in both cases. Closing the database connection and
clearing the application cache before each sample gave 310/467 ms p50/p95 and
3.90 MB peak tracked Python allocations. The connection-reused stage gave
252/300 ms p50/p95 and 3.50 MB peak tracked allocations. Both returned 504,885
bytes. The host was also running verification workloads. Use these as a
separate measurement of the current branch rather than a comparable revision
baseline or an RSS/leak measurement.

All database values come from the disposable local PostgreSQL sandbox and synthetic
records. The benchmark uses the actual Django projection SQL, an isolated transaction
and 10 samples per completed scale. The first sample followed seeding and planning.
It is not evidence of a cold OS or PostgreSQL buffer cache. Each original query had
an eight-second statement budget. The two large original attempts exceeded it.

| Learners and comparable reference rows | Original first / p50 / p95 ms | Indexed first / p50 / p95 ms |
| --- | ---: | ---: |
| 1,000 | 752.068 / 725.543 / 788.111 | 5.975 / 6.048 / 8.970 |
| 10,000 | >8,000 / unavailable / unavailable | 125.882 / 150.611 / 238.486 |
| 50,000 | >8,000 / unavailable / unavailable | 302.233 / 307.023 / 343.490 |

The 1,000-row staff directory view retained two SQL statements and a 504,885-byte
JSON response. Compared with the preserved Phase 0 fixture, p50/p95 changed from
1,206/1,377 ms to 180/211 ms cold and from 1,202/1,317 ms to 160/225 ms warm.
The metrics include view execution and allocation tracing. The view bypasses
real session middleware, proxy, HTTP transport and browser rendering.
The document list cold path went from 12 wrapped SQL statements to two, and signing
went from 13 to three. Warm counts remained one and two respectively. Warm signing
p50 was 5.25 ms compared with 2.30 ms before the Phase 1A correctness transaction.
The document list did not show a latency improvement in this comparison.

The opt-in 50-row page was exercised with bounded RequestFactory load against
1,000 learners. It returned zero errors over 7,718 calls. Each worker reused its
database connection for its stage and then closed it.

| Stage | Seconds / workers | Requests | Requests/s | p50 / p95 / p99 ms |
| --- | ---: | ---: | ---: | ---: |
| Steady | 6 / 2 | 1,124 | 187.25 | 9.92 / 14.48 / 18.30 |
| Spike | 4 / 8 | 789 | 196.28 | 39.57 / 61.05 / — |
| Short soak check | 25 / 4 | 5,122 | 204.80 | 18.56 / 28.95 / 37.50 |
| Load returned to one worker | 6 / 1 | 683 | 113.67 | 8.47 / 11.36 / — |

The p99 is reported only for stages with at least 1,000 samples. This short test
characterizes local view behavior and recovery from a burst. It leaves sustained
soak, pool saturation, memory leak detection, external failure, and real deployment
throughput unverified. Python CPU time, allocations and full plans are preserved
in ignored JSON. No production capacity is inferred.

WizardShell changed from 268,041 to 254,605 bytes. The chunk no longer imports
the 399,589-byte jsPDF chunk statically. The new 13,957-byte renderer imports it
when filing a PDF. Other routes can still load jsPDF. The measured byte difference
describes that import path, not a browser network trace.

The 1,000-row original SQL plan executed 1,000 sequential reference scans.
The revised plan used the existing primary-key index at each scale. PostgreSQL
`EXPLAIN ANALYZE` execution time on the 1,000-row fixture was 703.283 ms before
and 3.133 ms after. Client materialization is included in the separate sample table.

## Files and verification

### Changes and checks in this continuation

- The paged directory contract is in `learner_api/directory.py` and
  `learner_api/views.py`. The normal UI, paged clients, mixed page composition
  and bulk/export regression coverage live under `frontend/src/pages/users`
  and `frontend/src/api/enrolmentUsers.ts`. Directory tests exercised the
  full-list boundary, learner navigation, staff order, attendance filters and
  recovery from an unavailable secondary source. PostgreSQL checked exact
  projections, case and whitespace, Aptem withdrawal and facet totals.
- `frontend/src/hooks/useAuth.tsx` guards its session reads and existing
  cross-tab signal. `cachedRequest.ts` supplies opt-in local counts. The Board
  and the two board API clients retire obsolete read consumers. Document
  rendering imports now load inside the browser download or render action,
  and the revision editor loads when opened.
  Confirmed directory and Board changes also retire the corresponding
  in-flight shared GETs before refreshing, so a refresh cannot join a
  pre-save request. Live-only reads still coalesce pending work and discard
  the payload on completion.
- `enrolment_api/wizard_steps.py` batches the existing KSB row locks. The
  twenty-check PostgreSQL run covered the directory, the receiver, evidence
  schema readiness, opposite transfers, and profile projection under
  concurrent wizard saves in addition to the previously verified paths.
  The KSB signatures, audit signals and history were checked in
  `tools/run_workflow_postgres_checks.py`. `learner_api/evidence_tables.py`
  memoizes only committed schema readiness.
- The guarded backend unit re-run used 1,454 cases and returned the same 18
  failures and nine errors as the last verified working-tree run. The 18
  assertions cover eligibility, review completion, live module resolution,
  booking, dashboard activity, Your Modules and password hashing. The nine
  errors cover attendance tests reaching an unconfigured database, two
  command-tree expectations and two selected-company fixtures. The password
  test runs with the unit fixture's MD5 hasher. The nine legacy PLR fixture
  errors are a separate historical result. See the preserved logs for exact
  test names and tracebacks.
- The final clean Vitest run passed **2,134 of 2,173** cases across 212 files.
  The **39** failure headings match the prior verified run exactly.
  The test inventory grew by seven. The targeted document/Board suite passed
  all 108 cases and the final cache suite passed all 37. TypeScript, lint on
  changed frontend files, the Vite production build and `git diff --check`
  passed. Repository-wide lint reports the existing control-character regex
  error in `routeAccess.ts` and nine Programme Structure warnings.

The 39 frontend cases in both verified full runs break down as follows.
Earlier runs and their intermittent fixture failures remain in the ignored
logs. The final run used the completed source throughout.

| Group | Cases | Existing failure mode |
| --- | ---: | --- |
| Radar module coverage | 9 | Older assertions expect per-module assessed-count text in the current coverage cards. Includes 62, 33, 42 and 71-answer completion and historical-value cases. |
| Radar score help | 6 | Older learner and staff tests expect the previous `About your scores` control. |
| Radar progression | 4 | Tests expect the next numbered behaviour to be actionable directly after saving, including the PCP module boundary. Requires a category-transition and progression review. |
| Apprenticeship application | 2 | Residency confirmation missing in the missing-layout and hidden-moved fixtures. |
| LMS introduction | 2 | Booking fixtures miss a named available time and the empty-day message. |
| Compliance document creation | 1 | The fixture does not reach the required document-creation reason control. |
| Learner presentation | 2 | Staff/admin shell branding assertions differ from the current render. |
| Learner step presentation | 2 | Initial Skills Radar assess/edit control and staff read-only count differ. |
| Learner welcome | 5 | Required markings, signature gating, upload and back/finish fixture interactions differ. |
| Learner date editor | 3 | Date prefill, reversed-range validation and retained edits differ from the fixture. |
| Eligibility builder | 3 | The expected earlier published version is absent in open/copy/archive cases. |

The standalone schema/diagnostic suite returned 26 passes and two existing
errors. Both import the missing `apply_review_detail_tables` command while
checking the enrolment DDL alias. The guarded PostgreSQL runner checks the new
evidence schema path separately.

### Historical verification snapshots

F03 spans `answer_revisions.py`, `extended_ilr.py`, `plr_pdf_import.py`, the
additive SQL file, `frontend/src/api/extendedIlr.ts` and `WizardContext.tsx`.
F04/F05 are in `programme_suitability/rpl_report.py`, `cv_extraction.py` and
`allocation_service.py`. F07/F16/F17 are in `learner_api/directory.py`,
`views.py`, `aptem_status.py` and the Aptem freshness command. F08/F13 touch
`enrolment_api/document_tables.py`, its install command, and `documents.py`.
F09 changes the handoff exporter. F10 changes the contract HTTP client and
preview autosave. F06/F12 touch settings, performance middleware, diagnostics
ingest and the Enrolment URL resolver. F14 is in the wizard PDF filing path.

The continuation extends F01 through `document_issues.py`, `auth.py`, `urls.py`,
`database/enrolment-document-issues.sql`, the generic document endpoints and
Board filing. F03 adds `prune_wizard_answer_receipts.py` and the wizard conflict
review. F04 changes `programme_suitability/notifications.py`. F05 and F11 update
`allocation_service.py` and `approved_plan.py`. F02 adds no-store headers across
the three directory collections. F10 extends `learnerRead.ts`. F12 records
pool snapshots in `config/performance.py`. F16 extends
`tools/refresh_aptem_reference.py`. Reproduction uses the existing PostgreSQL
runners, `tools/benchmark_http_directory.py` and `tools/benchmark_users_browser.mjs`.

- Sixteen isolated PostgreSQL workflow checks passed in the final database run. Signing used authenticated
  requests through the session and CSRF middleware. Test storage was in memory.
  The finalisation check used a signed layout token and real projections. A PLR
  import with a synthetic, verified preview advanced the same answer revision.
  It kept the signed ILR snapshot unchanged and rejected the earlier wizard
  write. Independent canonical ULN writers used separate backend PIDs. One waited
  on the existing advisory lock and then rejected the duplicate. Full PDF
  extraction, protection of outside writers and full catalogue publication
  coverage remain separate gaps.
- The last-seat test observed a blocking PostgreSQL PID and retained one seat.
  It used a synthetic delivery lookup with real cohort, pool, capacity and
  allocation rows. Withdrawal was rolled back across the learner and ledger.
  The guest reservation check used the same results with two queries instead of
  six, including a historical report ID stored as a string.
- The simulated review-mail transport was invoked once. A second connection
  updated the assessment while that call was pending and its newer review
  survived the original delivery result.
- The backend comparison ran 1,454 cases with 18 failures and nine errors. The
  unchanged baseline ran 1,439 with 31 failures and nine errors. The remaining
  failure headings reproduce on the baseline. Six additional ILR fixture fixes
  supplied the independent PLR read and current payload metadata. The password
  hash assertion sees the fixture's MD5 hasher, and other remaining groups include
  missing database mocks in unit tests and differences in old booking, dashboard
  and layout fixtures. The database-free runner discovered 1,126 database cases.
- Reused the project's in-memory fixture runners for another 216 selected cases.
  All 118 allocation, approval, report and publication cases and 53 assessment
  API cases passed. The PLR selection passed 36 of 45. The same nine errors
  occur on the unchanged archive.
  Eight reach the legacy `plr_service.py` path that expects a
  `source_fingerprint` field. One expects `WizardPlr.revision`. Neither model
  exposes these fields. The active URL configuration uses `plr_pdf_import.py`.
  Keep those failures visible until the legacy entry point is inventoried and
  deliberately adapted or retired.
- The radar inventory found old fixtures expecting all skills on the initial
  Knowledge tab. Four tests now traverse all three tabs and assert each exact
  code appears once. Three historic-answer tests open the Skills tab and still
  check the restored value and full source text. The remaining 19 of the 26
  radar failures include removed module-count and score-help controls plus
  questionnaire progression and presentation differences. They need a product
  and fixture review. Rating and historical data semantics were unchanged.
- The final full Vitest run recorded **2,127 passes and 39 failures** across
  211 files without unhandled errors. Every failing file also failed in the
  preserved full baseline. All 37 tests in the ILR details suite now pass with
  the expected learner auth provider. One historical ILR editor assertion raced
  the document editor's render in the previous full suite. Its fixture waits for
  the same frozen wording and passed in the final run. The final targeted suites
  recorded 132 frontend and 64 backend passes. TypeScript, targeted ESLint and
  the production build with the existing PDF renderer passed.

- Seven isolated PostgreSQL workflow checks passed, including provider timeout,
  stale AI results, Aptem coverage, directory paging, snapshot consistency,
  withdrawal lock ordering and revision/receipt rollback.
- The preserved Phase 1A document signing race, denial and rollback checks
  passed again. The regular measurement runner includes the same checks.
- 264 targeted backend tests passed, including future-cohort, privacy, signature
  and date-window assertions.
- 78 focused frontend tests and four historical-document UI tests passed.
  TypeScript and the measured Vite build passed. Compared with
  the original 33 frontend failures and six unhandled errors, correcting a PDF
  fixture and a missing request mock resolved seven failures and all six errors
  in the matching frontend selection. Twenty-six radar failures remain across
  APM, ME, MM and PCP. The failing assertions still exercise counts, progress,
  rating controls and restored historical values. The radar presentation and
  its expectations need a separate review to preserve those checks.
- The broad database-free comparison ran 1,451 cases on this branch and 1,439 on
  the archived baseline. It recorded 24 failures and nine errors, compared with
  31 failures and nine errors on the baseline. The remaining failing headings
  reproduce on the baseline. Cohort tests initially failed only in the broad
  run because the fixture encountered an active LMS reader setting. The test now
  explicitly selects its published-layout path. The guarded runner disables
  dotenv and native psycopg connections. It reported 1,126 cases that depend on
  database fixtures and did not include them in the database-free count.
- The full Vitest run recorded 2,080 passes, 79 failures and four unhandled
  errors across 210 files before the final focused changes. The 26 radar failures
  matched the original selection. Additional failures were reproduced on the
  unchanged archive across onboarding, eligibility builder, learner dates,
  document and learner presentation suites. The four unhandled Board errors came
  from a historical-document fixture missing required board fields and API
  response shapes. After fixture corrections that suite passed all four tests
  without unhandled errors. This run is the preserved pre-continuation snapshot.
  Complete logs are available in the ignored artifacts.

## Rollout and compatibility

For F03, the additive schema is in `database/wizard-answer-revisions.sql`.
It was applied only in the sandbox. The initial implementation records decimal
revisions and actor-scoped UUID mutation receipts, storing a payload hash rather
than answers. A repeated accepted mutation returns the current payload if its
revision is still current. A replay after another edit returns a conflict and
does not change anything. A failed projection rolls back the draft and revision.
The client reuses the same mutation ID for an identical retry. An accepted receipt
can be replayed for seven days while its revision is current. The command
`prune_wizard_answer_receipts` defaults to a read-only count of one eligible
batch. `--apply` deletes at most the batch size with `SKIP LOCKED`. It is unscheduled.
The revision check rejects stale replays before and after pruning. A conflict
pauses queued saves. The explicit review action loads current answers and holds
a comparison in this tab for manual re-entry. Signature and file values are
omitted from the comparison. The browser warns before unload while the review
has edits. Closing the review or changing identity clears it.

Deploy the schema first and keep `ENROLMENT_ANSWER_REVISION_MODE=off` until the
writer/fixture rollout is reviewed. In `compatible` mode legacy writes advance
the revision, but can still submit a stale snapshot themselves. `required` mode
rejects clients missing a revision and mutation ID. Keep `required` off until
all supported clients and out-of-band writers are covered. Reserve ULN handling
retains the existing advisory-lock-before-learner order. PLR import advances the
revision, and a wizard based on the earlier revision must reload before saving.
Validate the retention cadence and the remaining alternate writers, layout
publication races, canonical ULN and full PLR cases before activation. Roll back
enforcement to `compatible` when possible to preserve
revision history and old-client support. Do not re-enable using a token carried
across an interval when writers were running with the feature off.

The in-repository wizard writer inventory found `extended_ilr` for full snapshots
and per-step projections, and `plr_pdf_import.import_report` for imported PLR
records and the protected draft mirror. Both participate. The eligibility-evidence
endpoint changes its independent manifest and the module-selection endpoint
uses its own revision. Validate any manual SQL/importer, production maintenance
command and separate source-record editor before enabling enforcement across all
writers. The contract handoff exports its existing v1 data shape and does not
copy the local mutation receipts.

For F05, the observed order for the default allocation transaction is Assessment,
learner, existing ledger row, cohort, pool and candidate groups by primary key.
Learner mirrors and events are written within that transaction. Withdrawal uses
Assessment, learner, ledger and then profiles. Group configuration explicitly
locks programme, cohort and group. Roster verification follows programme, cohort
and pool before writing groups. `FOR UPDATE OF` restricts the joined group read
to the group row. The new cohort lock is per cohort. Programme-scoped paths
already locked the parent through joined `FOR UPDATE` and now do so explicitly.
Approval and reconciliation add profile, report, programme, group and delivery
locks. Programme Structure publication holds the shared draft and layout locks
on `enrolment`. `reserve_uln()` holds the wizard advisory lock before locking a
learner. Deferred foreign-key checks can add PostgreSQL locks at commit and are
outside this ledger's verified cases. Both aliases resolved to the same verified
sandbox server and marker using independent connections. Confirm the production
topology and run opposite transfers, finalisation, approval and publication
contention before broader lock changes.

For F01, apply `database/enrolment-document-issues.sql` in one reviewed transaction
on the `enrolment` database before exposing its new routes. The collection lives
at `/enrolment_api/documents/<kind>/<id>/issues/`. Issuance accepts a PDF and
`doc_type`. Sign and withdraw carry the issue hash, expected revision, party and
action. Existing linked employer signing stays in its portal. The new generic
issue path supports the scoped learner and authorised Enrolment staff, with the
acting account recorded separately from the signature's reported name. The
private artifact links pin derivatives to a revision. Authorised staff can
retrieve earlier derivatives following withdrawal. These are system-bound drawn
signatures. External uploads explicitly tagged by the Board remain filed
external originals with unverified signatures. Legacy untagged rows retain the
previous filing and verification status.

`ENROLMENT_IMMUTABLE_DOCUMENT_ISSUANCE` defaults to disabled. Keep it disabled
until the operator flow, employer workflow and the receiving LMS contract have
explicit coverage. LMS v1 exports legacy tables and has no destination contract
for immutable issues and events. Older deployments also lack the new external
original guard. To pause the change, disable new issuance and retain the code,
schema and private blobs for access to already issued documents and history.
Do not move signatures from an immutable version into a legacy row on rollback.
Revert the external-provenance handling only after safeguarding any explicitly
filed originals against replacement by the old application. Unknown external
callers and historical partial signatures block retirement of the legacy path.

`check_document_issue_blobs --min-age-hours <hours>` reads one storage page and
checks older names against the original and historical derivative records in
PostgreSQL. It reports counts and a continuation token. An operator needs an
approved retention window and a second reference check at deletion time before
adding any removal operation.

Review email still runs in the request's commit callback. Its `DELIVERING` marker
prevents competing workers from sending the same review. A provider can finish
after a subsequent review; its result updates only the original claim if it is
still current. A process loss or an ambiguous provider reply may leave a claim
requiring operational reconciliation. Recovery must establish the delivery
outcome before re-sending. The existing transport has no verified idempotency
guarantee. Roll back mail handling only after resolving in-flight claims.

The other code changes can be rolled back by finding. Preserve the Phase 1A
authorization and cache fixes. Revert the frontend PDF dynamic import independently
if the filing experience regresses. Disable the recorder using the existing
`PERFORMANCE_DIAGNOSTICS` setting. Keep existing documents and signature artifacts.
The revision schema can remain unused during rollback.

## Cache policy and regression profile

| Data | Present policy | Verification and limits |
| --- | --- | --- |
| Signed or filed PDFs, download authorisations and learner/staff/employer lists | Private no-store over HTTP. Directory learners share only active reads in memory. Artifact reads check the current session and scope. | Signing is evaluated against the authoritative revision and bytes. A cached link or attachment metadata cannot authorise a write. |
| Wizard, dashboard, programme and curriculum display | Existing opt-in browser memory snapshots normally expire after 30 seconds and are limited to 200 entries per resource. A few views explicitly show a prior snapshot for up to five minutes while revalidating. Identical in-flight GETs are shared. | The 30-second and 200-entry defaults are retained pending measured workload and freshness requirements. Display snapshots are scoped by account and resource. Critical writes revalidate server-side. Cross-tab session invalidation is verified. Resource mutations in other tabs, devices or instances await the next independent read. |
| Published layout and catalogue | Published identity and version pinning remain authoritative. Browser caching is a display optimization. | Replacing a published layout requires a fresh compatible version reference on supported writes. Unpublished and alternate-writer paths require full review. |
| Django cache and distributed cache | Existing process-local configuration. The Redis URL is ignored without a connection attempt. | Local cache cannot propagate mutations to another process. Keep decisions and authority in PostgreSQL. Shared-cache infrastructure remains a future option only if measured shared reads justify it. |
| Static assets | Vite emits content-hashed bundles. Browser cache behavior at the deployed proxy remains unverified. | Deploy hashed bundles with long-lived caching only if the HTML entry point can revalidate and old assets remain available during rollout. Private evidence and PDF bytes stay outside this policy. |

For the synthetic profile, use four SQL statements for the 50-row authenticated
directory response as the current regression guard. A representative 50-row
response should stay below 30 KB uncompressed and 3 KB with GZip for this fixed
fixture. Compare the two-worker run with the recorded 60 ms p95 and re-run any
result above 90 ms on the same isolated checkout and machine before attributing
it to code. Keep error count at zero during all measurement stages. The browser
profile records first-row time, all-source readiness, FCP, LCP and layout shift.
Replay the same delays and compare the medians. These are local regression
budgets. Production latency, freshness targets and capacity remain unverified.

For connection budgeting, each process can own one pool per configured alias.
`DB_POOL_MAX_SIZE` defaults to ten per alias in the existing settings. Count
pools from every process sharing the same endpoint against the database limit,
including maintenance connections. Deployment process counts and shared endpoint
limits were not read. The diagnostic log uses cumulative process-local queue and
checkout counters. It never exposes SQL text, bind values or credentials. A
production dashboard needs an explicit aggregation/retention decision before
multi-instance or saturation limits can be recommended.

## Reproduction and next action

Run from the repository root in PowerShell. The tools verify the owned local
PostgreSQL identity, block other database targets and external sockets, and keep
artifacts under ignored `private/performance-reliability/`. Run the PostgreSQL
tools sequentially to avoid sharing benchmark fixtures.

```powershell
backend/.venv/Scripts/python.exe -B tools/performance_postgres.py --provision
backend/.venv/Scripts/python.exe -B tools/run_performance_checks.py --directory-load --directory-http --http-soak-seconds 180 --output roadmap-load.json
backend/.venv/Scripts/python.exe -B tools/benchmark_aptem_directory.py
backend/.venv/Scripts/python.exe -B tools/run_workflow_postgres_checks.py
backend/.venv/Scripts/python.exe -B tools/run_workflow_postgres_checks.py --mixed-soak-seconds 1200 --soak-output release-mixed-soak.json
backend/.venv/Scripts/python.exe -B tools/run_performance_checks.py --directory-http --users-migration --output users-migration-http.json
backend/.venv/Scripts/python.exe -B tools/run_performance_checks.py --directory-http --users-pool-profile --output users-pool-profile.json
backend/.venv/Scripts/python.exe -B tools/run_backend_checks.py --unit-only enrolment_api learner_api programme_suitability enrollment_service login system_audit
backend/.venv/Scripts/python.exe -B tools/run_backend_checks.py --fixtures suitability programme_suitability.test_allocation_service programme_suitability.test_approved_plan programme_suitability.test_rpl_report programme_suitability.test_publication programme_suitability.test_rpl_workflow_regressions
backend/.venv/Scripts/python.exe -B tools/run_backend_checks.py --fixtures plr enrolment_api.tests_plr_pdf_import enrolment_api.tests_plr_legacy_regression enrolment_api.tests_plr_uln enrolment_api.test_plr_service
backend/.venv/Scripts/python.exe -B tools/run_backend_checks.py --fixtures documents enrolment_api.document_templates.test_revisions enrolment_api.document_templates.test_discard enrolment_api.document_templates.test_blank_documents
node tools/benchmark_users_browser.mjs private/performance-reliability/bundle-release-candidate 'C:/Program Files/Google/Chrome/Application/chrome.exe'
node tools/benchmark_users_browser.mjs private/performance-reliability/bundle-release-candidate 'C:/Program Files/Google/Chrome/Application/chrome.exe' --directory-tabs
node tools/benchmark_users_browser.mjs private/performance-reliability/bundle-release-candidate 'C:/Program Files/Google/Chrome/Application/chrome.exe' --journeys
```

F01 still needs the operator and employer UI and a receiving LMS artifact
contract. The identified legacy callers include staff filing on the Board,
wizard PDF filing and the linked employer portal's existing signature action.
Confirm out-of-repository callers and who retains employer access when the
learner changes employer before activating immutable issuance. For LMS, retain
v1 row semantics and negotiate an explicit version or capability for immutable
issues, artifact hashes, revision events and private downloads. Reconcile the
proposed contract against a destination schema and interrupted transfer tests
before enabling irreversible state changes.

For the remaining F04 fresh-signature paths, the existing signing envelope
still supplies rendered fields and actual timestamps inside the current
transaction. Any follow-up must prove the envelope and eventual artifact describe
the same bytes and preserve concurrent sign, withdrawal, and retry behavior.
The kept-signature candidate change can be reverted independently by restoring
the previous finalisation call. Existing PDF history stays readable.

F03 and F05 still need full-path concurrent publication, approval and
reconciliation on a representative schema. The stale publication and
idempotent reconciliation cases have local lock evidence. External and
maintenance writers remain a wizard activation gate. The supported release
defaults are `ENROLMENT_ANSWER_REVISION_MODE=off` and
`ENROLMENT_IMMUTABLE_DOCUMENT_ISSUANCE` disabled.

F08 and F11 still need other lifecycle write inventories and query plans before
further schema changes. F13 still needs storage retention ownership before
deleting ambiguous orphan candidates. F16 needs verified source ownership and
refresh policy before scheduling. Actual pool saturation, deployed static
cache rules and production resource limits require a representative setup.

Start deployment review with the existing curriculum audit tables, private
document storage, and the two additive enrolment SQL files
`database/enrolment-document-issues.sql` and `database/wizard-answer-revisions.sql`.
Use the verified target aliases and reviewed direct connection path. The
`ENROLMENT_SKIP_LOCAL_ENV` switch belongs to isolated tooling. The supported
cache default is process-local, including when a leftover Redis URL is set.
Those details do not require app developers to configure a new service.

The Users migration requires no additive schema or data migration. Deliver
the new directory API contract before the default paged frontend during rollout.
To roll it back, restore the prior Users UI and retain the legacy list endpoint.
The count and page use short independent reads, and export detects changed
counts or duplicate IDs across requests. Offset paging can move records between
pages during same-count replacements. A snapshot export only warrants a new
contract if the requirement calls for point-in-time evidence. To roll back the
KSB optimization, restore the original per-answer `update_or_create` in
`project_draft`. No stored KSB fields, constraints, scale or audit receiver
must change.
