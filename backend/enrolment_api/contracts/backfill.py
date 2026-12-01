"""Read-only classification for a future *reviewed* legacy relationship backfill.

No entry point here performs writes. Rows are supplied by a caller from an
isolated database or a reviewed export. Human review remains required before
creating verified memberships or changing portal authorization.
"""


def classify_legacy(learner, employer, organisation):
    """Return (category, reason) without guessing a missing legal relationship."""
    if not learner.get('employer_id'):
        return 'unassigned', 'No legacy Employer_id.'
    if employer is None:
        return 'orphan', 'Employer_id does not resolve to an Employer.'
    if learner.get('organisation_id') is None or organisation is None:
        return 'ambiguous', 'No resolved direct organisation.'
    if organisation.get('merged_into_organisation_id'):
        return 'ambiguous', 'Organisation was merged; resolve the canonical entity.'
    ids = {str(value) for value in (employer.get('employer_group_ids') or [])}
    if str(organisation['id']) not in ids:
        return 'inconsistent', 'Employer is not associated with learner organisation.'
    if not employer.get('email'):
        return 'ambiguous', 'Employer has no usable account email.'
    return 'candidate', 'Exact legacy learner, employer and organisation links; review before verifying.'
