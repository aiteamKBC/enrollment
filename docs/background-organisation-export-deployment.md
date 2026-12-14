# Background Organisation export deployment

`BACKGROUND_ORGANISATION_EXPORTS_ENABLED` is a server-side flag and defaults to
`false`. With the flag off, the Organisations page uses the existing synchronous
`GET /learner_api/organisations/export/` path even above 5,000 rows. The queue
endpoint also refuses new work before touching the job ledger. No worker, Redis,
or new index is required for the synchronous path.

## Activation order

1. Deploy application code with the flag unset or `false`. Confirm synchronous
   exports, including filtered large exports, still work.
2. Apply `background_jobs/migrations/0001_initial.py` to the application’s
   PostgreSQL `default` database through the approved migration process. It
   creates the job ledger, two indexes, and the active-job deduplication
   constraint. This is separate from the optional unmanaged Organisations
   directory index.
3. Start and supervise `python manage.py process_background_jobs` using the
   same release, database connection, and application settings as the web
   process. Confirm the worker can claim and complete a synthetic export and
   that its child process can start. Monitor worker liveness, queued age,
   failures, lease recovery, disk/database size, and the 24-hour result expiry.
4. Set `BACKGROUND_ORGANISATION_EXPORTS_ENABLED=true` on web processes only
   after the ledger and supervised worker are ready. Keep the flag consistent
   across web instances. Verify a filtered export above 5,000 rows through
   enqueue, status, and private result download.

## Failure and rollback

- If the flag is off, the browser uses synchronous export. A stale browser
  seeing the old capability receives an explicit pre-acceptance refusal and
  may safely use synchronous export.
- If the ledger table is missing, the queue endpoint identifies that before
  enqueue and explicitly permits synchronous fallback. A connection error or
  enqueue error cannot prove non-acceptance; the browser does not repeat the
  export automatically.
- If a worker stops after a job is accepted, the job stays queued or is
  reclaimed after its lease expires. The browser does not start a synchronous
  duplicate. Restart the supervised worker and inspect the existing job.
- To roll back activation, set the flag to `false` on every web instance while
  keeping the ledger and worker available long enough to drain accepted jobs.
  Status and result endpoints remain available with the flag off. Do not drop
  the ledger while accepted jobs or unexpired results remain.
- Redis is not the queue broker and its absence does not change this export
  gate. Deploy and verify Redis separately for existing shared cache features.

The Organisations name/ID index in
`backend/learner_api/sql/organisation_directory_name_index.sql` is optional
and independently deployable after review. It is not a prerequisite for the
job feature. No operational migration or index is applied by this document.

## Release gates and related infrastructure

- Keep `BACKGROUND_ORGANISATION_EXPORTS_ENABLED=false` until the PostgreSQL
  job-ledger migration, a supervised worker, and an end-to-end synthetic job
  have all been verified in the target environment. Deploying application
  code first is compatible with the existing synchronous export path. Do not
  activate the flag merely because the migration succeeded: a stopped worker
  can leave an accepted job queued, and the browser must not repeat it.
- Deploy Redis separately when shared cross-worker cache semantics are needed.
  An unset `CACHE_URL` uses the existing local-memory configuration, which
  cannot provide cross-worker invalidation or atomic state. With a configured
  but unavailable Redis, reads can miss; security-critical writes and atomic
  operations fail closed. Redis is not required by the job queue, but do not
  promise full application availability during a Redis outage.
- The active Organisations name/ID index is a separate reviewed SQL change.
  Verify the unmanaged `Merged_into_organisation_id` column first. Its
  `CREATE INDEX CONCURRENTLY` statement must run outside a transaction. The
  application works without the index; its measured benefit was on synthetic
  data, so monitor production plans and write cost after any approved rollout.
- For rollback, disable the export flag before changing worker deployment.
  Continue serving status/results and let accepted jobs drain or reconcile
  them explicitly. Leave the additive ledger and index in place until a
  separately reviewed removal; neither is required by the older synchronous
  export code. No rollback action is performed by this document.
