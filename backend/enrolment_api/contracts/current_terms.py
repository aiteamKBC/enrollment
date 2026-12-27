"""Read-only comparison of an issued contract with later learner approvals."""
from decimal import Decimal, InvalidOperation


def approved_terms_conflict(programme, learner, review):
    """Only compare decisions explicitly approved for this learner."""
    programme = programme if isinstance(programme, dict) else {}
    review = review if isinstance(review, dict) else {}
    dates = review.get('programmeDatesApproval') or {}
    if (dates.get('status') == 'approved'
            and dates.get('startDate') == str(getattr(learner, 'learner_start_date', '') or '')
            and dates.get('apprenticeshipEndDate') == str(getattr(learner, 'apprenticeship_end_date', '') or '')):
        if (programme.get('planned_start_date') != dates['startDate']
                or programme.get('planned_end_date') != dates['apprenticeshipEndDate']):
            return 'The issued Contract of Services dates differ from the later approved learner programme dates.'
    from programme_suitability.learner_price import approved_quote
    quote = approved_quote(review)
    if quote:
        try:
            issued = Decimal(str(programme.get('total_cost')))
            approved = Decimal(str(quote['total_cost']))
        except (InvalidOperation, TypeError, KeyError):
            return 'The issued Contract of Services has no verifiable price for the approved learner price.'
        if issued != approved:
            return 'The issued Contract of Services price differs from the later approved learner price.'
    return ''


def contract_terms_conflict(contract):
    """Check every active learner scope without modifying contract evidence."""
    from learner_api.models import EnrolmentUser
    from programme_suitability.models import Assessment
    from .models import ContractScope

    programme = (contract.draft_answers or {}).get('programme') or {}
    learner_ids = ContractScope.objects.using('enrolment').filter(
        contract=contract, status='active').values_list('learner_id', flat=True).distinct()
    for learner_id in learner_ids:
        learner = EnrolmentUser.all_learners.using('enrolment').filter(pk=learner_id).first()
        if learner is None:
            continue
        review = Assessment.objects.using('default').filter(
            learner_id=learner_id, learner_kind='apprenticeship').values_list('review', flat=True).first()
        conflict = approved_terms_conflict(programme, learner, review)
        if conflict:
            return conflict + ' Review the signed revision and use an authorised successor agreement before provider signing.'
    return ''
