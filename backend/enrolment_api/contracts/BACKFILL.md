# Legacy relationship backfill review plan

`backfill.classify_legacy()` is read-only. It returns `unassigned`, `orphan`,
`ambiguous`, `inconsistent`, or `candidate`; `candidate` **never** means verified.
No backfill command runs in Phase 3.

For a future isolated rehearsal, export only learner id, `Organisation_id`,
`Employer_id`, manager display name, the referenced Employer id/email/group ids,
and Organisation id/merge target. Classify each row and count categories. Inspect
duplicate Employer emails, conflicting active assignments, merged organisations,
missing accounts, and Employers linked to multiple organisations. Do not infer a
representative from `organisation_contacts.contact_email` or an employer group alone.

After staff approve individual candidates, an additive backfill can create
verified memberships and assignments idempotently in small transactions using
the active-relationship uniqueness indexes. Keep legacy `Employer_id` access
working during this period. Compare old portal learner sets to new scoped sets
and resolve differences before switching authorization to the new assignment
table. Preserve explicit exemptions for unresolved historical records, with an
owner and review date. Any change of legal employer needs its own decision.

Rollout decisions for existing learners must be recorded separately in
`Contract_onboarding_requirements`. Do not rewrite pinned wizard versions or
retroactively require a contract for learners already in Initial Assessment.
