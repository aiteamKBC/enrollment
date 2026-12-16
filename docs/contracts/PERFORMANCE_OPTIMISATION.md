# Contract of Services performance

Measured on 14 December 2026. Learner 1631 was inspected read-only. No test email,
shared learner change, template change, migration or calendar operation was made.

## Established bottlenecks

The learner status GET prepared the academic/programme prefill three times: once
through the Initial Assessment prerequisite, once for the card and once through
the current draft lookup. Each preparation executed 37 database queries. Runtime
schema checks also repeated inside the same request. The response was only
1,233 bytes; neither PDF content nor the legal text was returned to the browser.
The expensive work happened internally before that small response was produced.

Send repeated preparation/readiness/status work and synchronously waited for
`login.email_azure.send_mail`. That transport makes a token request on a token
cache miss and a Graph sendMail submission, with a 15-second timeout per request.
There is no Azure operation polling in this transport. Graph acceptance is
submission evidence, not proof of recipient delivery.

The wizard context and the visible contract step can both request status. React
StrictMode can repeat their mount effects. These reads now share only an
in-flight request through the existing cache architecture with a zero TTL.
Completed statuses are never reused. Existing auth cache clearing still applies.

## Changes

* The learner's existing unissued contract uses one fresh, learner-scoped status
  projection: current identity/contact, scalar programme metadata, module-presence
  predicate, latest invitation/delivery and prerequisite evidence. It retrieves
  no module list, legal clauses, PDF bytes, token hash, OTP or complete history.
* New preparations, changed source data/cohort, newer academic/catalogue data,
  changed published-layout identities, issued documents and earlier
  employer-signed scopes retain the established full validation path. Status
  labels alone never unlock Initial Assessments. Staff retain their diagnostics.
* Contract request/job-local reads reuse schema checks, the published legal
  version and prefill. Prefill passes its already loaded Assessment/learner to
  the existing academic services. No cross-request backend cache was introduced.
* Send persists an `invitation_delivery_requested` event under the existing
  contract lock, then returns HTTP 202 with a persisted job identity. This is
  **queued**, not sent. No provider call happens in that request.
* The dedicated worker rechecks live account authorisation, learner type,
  programme/organisation scope, full legal approval, recipient provenance,
  corrections and invitation readiness. Existing invitation reuse, expiry,
  OTP and send rate limits remain in place. No document is prepared for signing
  by a status read or a queue acknowledgement.
* Copy remains independent of email delivery. It uses the existing secure issuer,
  source identity and full legal checks, reusing the active invitation generation.
* Background delivery does not block the page or Copy. The UI makes at most five
  bounded progress reads for an explicit pending job (1/2/4/8/15 seconds), stops
  on completion/unmount, and leaves Refresh status available. There is no idle
  refresh timer or page reload.

## Background infrastructure and recovery

No `background_jobs` package, pending migration, queue table, Celery worker or
existing durable email service was present in this checkout/schema. Redis is
used for existing chat/cache functions. It was not repurposed as an unreliable
queue. No migration was applied or added.

The existing, append-only `enrolment."Contract_events"` stores request, claim and
completion events. The existing contract/occurred_at index supports targeted
lookups. A transactional NOTIFY contains only the job ID. The worker uses a
direct Enrolment PostgreSQL LISTEN connection, not the transaction-pool endpoint.
It listens before draining durable work, so lost notifications or restarts do
not lose queued requests. It runs no calendar worker, scheduler or expiry job.

Claims have a five-minute recovery lease. A crashed **pre-provider** claim may
be reclaimed. A persisted provider attempt without a result becomes
`unconfirmed`; it is never blindly resent. A persisted accepted submission is
recovered without another provider call. A duplicate barrier under the contract
lock also protects an explicit resend if two workers outlive the same lease.

Job events contain authenticated actor identity, stage, safe reason/error type,
frame locations and timing. Provider result events retain sanitised status/error
codes and preparation/submission timings. No message bodies, tokens, OTPs or
secure invitation URLs are written into jobs or failure diagnostics.

The listener performs no periodic SQL when idle. A pending interrupted lease is
checked for recovery. A live LISTEN connection can keep Neon compute awake; run
this local worker only while testing. Hosting supervision and any future
deployment configuration remain separate operational work.

## Measurements and their limits

| Measurement | Before | After |
| --- | ---: | ---: |
| Actual decorated learner status, application cold, DB connection ready | 26,902 ms | 492 ms |
| Same status, warm samples | 25,517 / 25,759 ms | 419 / 442 ms |
| Status SQL count, including stored actor lookup | 147 | 3 |
| Summed DB round trips, application-cold sample | 26,162 ms | 431 ms |
| Status response bytes | 1,233 | 1,233 |
| PostgreSQL execution of projection (EXPLAIN ANALYZE) | — | 1.796 ms |
| Local PostgreSQL blocking delivery boundary, artificial 1,250 ms provider delay | 1,286 ms | — |
| Local PostgreSQL durable Send acknowledgement | — | 12 ms / 4 queries |
| Same invitation Copy, local PostgreSQL | — | 27 ms |
| Neon read-only Send dry run | — | 1,053 ms cold / 933 ms warm |

Status measurements use the actual decorated view, stored learner identity and
real Neon data, with SQL mutation guards and read-only transactions. HTTP/auth
middleware is excluded. Full learner-visible payload parity was checked for 33
fields. The EXPLAIN plan returned one learner and used existing identity/contract
indexes; small-table sequential scans are not evidence of an inappropriate scan.

The Neon Send measurement is explicitly a **dry run**, replacing INSERT/NOTIFY
with SELECT and removing the row lock: it did not commit a job. Durable
acceptance, real locking/notification, concurrency and restart recovery were
verified separately on disposable local PostgreSQL with fictional data. Do not
describe these numbers as an actual live Send/email test.

A completely new single-connection status measurement took **2,449–2,577 ms**, including
connection/pool setup. That cold-connect cost is not eliminated by reducing
queries. The under-one-second goal is achieved for the measured warm status
path, not guaranteed for fresh Neon connections, first-time academic preparation,
issued/signature evidence checks or all network conditions. Live email latency
was deliberately not remeasured because sending real test email was prohibited.

Actual Chrome/component/API-client verification with intercepted fictional API
transport: one initial GET per mount, 155 ms click-to-queued feedback with a
25 ms mocked acknowledgement, two progress reads, usable Copy during delivery,
one explicit send, and zero further requests over two simulated idle minutes.
Cold/warm fixture navigation including bundle/render time was 1,272/1,087 ms with
430 ms response latency injected. These are UI fixture timings, not live Azure
or end-to-end production benchmarks.

## Configuration and commands

The new `CONTRACT_EMAIL_ASYNC_ENABLED` gate defaults off. The ignored local
`backend/.env` enables it alongside the already authorised email gate and
`CONTRACT_FRONTEND_URL=http://localhost:3001`. No deployment settings were changed.

From `F:\Projects\The new Enrolment\enrollment\backend`:

```powershell
# Read-only readiness check; no email submission.
.venv\Scripts\python.exe manage.py process_contract_invitations --check

# Dedicated local worker, durable startup recovery and notification-driven wake-up.
.venv\Scripts\python.exe manage.py process_contract_invitations --watch

# Targeted recovery of a safely queued request, preserving duplicate protection.
.venv\Scripts\python.exe manage.py process_contract_invitations --job-id <REQUEST_EVENT_ID>
```

Ctrl+C stops a foreground worker. Do not start a second worker unnecessarily.
The local API and a single idle mail worker were started after confirming zero
pending jobs. They sent no email during verification. Current hidden-process
identities are recorded in the ignored performance artifacts' `local-service-pids.json`;
stop only those processes after confirming their command and workspace. To disable async for a future
installation without a worker, leave `CONTRACT_EMAIL_ASYNC_ENABLED=0`; the
existing synchronous service remains available. Do not turn off a worker with
pending requests without retaining and reviewing their durable ledger state.

## Verification

* 166 Contract backend tests passed; a final focused 29-test rerun passed after
  the learner-type guard was added.
* 66 frontend contract/status/consumer tests passed.
* Disposable PostgreSQL rehearsal passed: transactional notification, durable
  restart, concurrent claims, one provider submission, invitation/token/expiry
  preservation, unknown-send protection, accepted-send recovery and changed
  legal-readiness rejection. Provider transport and academic/legal fixtures were
  explicitly mocked. No shared database writes or real emails occurred.
* Vite production build passed. Full TypeScript app check remains blocked by
  13 existing errors in Personal Calendar components/test fixtures; no reported
  error is in the changed contract files. These unrelated files were not edited.
* Screenshots and sanitised timings are under the ignored
  `private/contract-readiness-review/performance/` directory.

Remaining verification before a future deployment: host supervision for this
worker, cold/network latency on the actual host, larger audit-ledger queue
EXPLAIN/load measurements, and normal authorised manual email/OTP acceptance.
An `unconfirmed` send requires investigation, not an automatic retry or invitation
rotation. Published terms, signing and Initial Assessment evidence remain owned
by the existing canonical workflow.
