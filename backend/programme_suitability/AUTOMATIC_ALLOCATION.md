# Automatic learner allocation

Migration 0026 adds per-group capacity and activation, allocation states, and append-only assignment history. Migration 0027 removes the duplicate intake-date fields from 0026. Migration 0028 adds persistent PostgreSQL defaults for compatibility with existing application code. The committed Programme Structure Catalogue intake-window resolver determines cohorts from their existing identities and the suitability confirmation date. Existing learner records, cohort and group placements, and pre-existing allocation rows remain unchanged. These migrations do not backfill historical allocations or enable a group.

## Forward-only journey

1. Programme Suitability resolves one cohort from the selected programme and suitability confirmation date using the existing 15/16 February, June and October intake windows and the Programme Structure Catalogue. No group seat is reserved. Skills Radar and Your Modules use the cohort's common or selected reference curriculum.
2. Wizard Finish rechecks the intake window. The selected cohort remains valid while its window is open, even if training has started. If that window has closed, Finish records the cohort change and requires Skills Radar and Your Modules review before submission. Existing placements are protected and are not redistributed.
3. After any required review, successful Finish allocates a group, assigns that group's pinned modules and schedule, and marks the learner Submitted in one Enrolment transaction. A full cohort's groups leave the learner awaiting assignment in that cohort; capacity alone does not cause rollover.
4. Only accepting groups with verified occupancy and pinned deliveries are automatic candidates. The service locks the learner, pool and groups, counts existing occupants and new assignments once, and reserves the first available seat in natural G1, G2, G3 order. Full or closed groups leave the learner in the cohort as `awaiting_group`; missing safe configuration requires administrator review.
5. Administrators select a reference curriculum only when pinned curricula differ, edit each group's maximum capacity, and use one Accept New Learners toggle. Manual placement and reassignment apply to learners managed by this workflow and require a reason. Withdrawal releases their seat and records history. Existing answers, assessments, pinned revisions and signed documents remain intact, with material changes flagged for review.

Programme Suitability marks a newly confirmed cohort as provisional in the existing assessment review. The Learner Profile board reads managed allocation rows for final cohort and group display, including waiting and withdrawal states; it does not create placement rows on GET. Assignment, reassignment, rollover and withdrawal update the existing `Created_users` and linked `LearnerProfile` mirrors in the same transaction. Historical records without a managed allocation or the new provisional marker retain their existing profile display.

## Group activation

All groups start with automatic allocation disabled, including groups imported from LMS. The single Accept New Learners toggle sets both the existing acceptance flag and the internal allocation gate. To turn it on, verify only that group's occupancy using stable Enrolment learner IDs and evidence, confirm its pinned deliveries and set capacity at least as high as occupied seats. Other groups need no certification for a forward-only rollout.

A genuinely empty group may have an empty verified roster. The verification endpoint checks both stable Learner Profile links and matching account placements before accepting zero. For an occupied group, all visible existing members must be accounted for; changes after verification pause that group's allocation until its roster is reverified. The new baseline and evidence are stored on the catalogue group; the existing cohort-wide `CohortGroupPool.verified_members` roster is never rewritten. No historical member is copied into the new assignment ledger. Capacity settings and activation are Enrolment-owned and survive LMS synchronisation.

## Deployment

Apply migrations 0026, 0027 and 0028 once through `default` after validating them on an isolated PostgreSQL copy. Keep all production groups inactive initially. Verify and activate selected groups individually, and retain existing legacy learner workflows for historical assignments. `default` and `enrolment` must address the same physical Enrolment database for submission transactions. LMS access remains read-only.

The isolated regression suite uses SQLite with blocked network access; the concurrency fixture uses two connections to test final-seat contention. PostgreSQL row locks provide transaction serialization. Rolling back after a new learner has a seat above 20 or a waiting allocation requires a data plan because the old schema cannot represent those states.
