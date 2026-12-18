"""Read-only preflight for the existing individual Compliance Issue actions."""
from django.db import DatabaseError
from django.http import JsonResponse

from login.permissions import staff_only
from enrolment_api.document_templates import service
from enrolment_api.document_templates.revisions import source_record
from learner_api.models import EnrolmentUser


DOCUMENTS = (
    ('apprenticeship-agreement', 'Apprenticeship Agreement'),
    ('ilr', 'Individual Learner Record'),
    ('training-plan', 'Training Plan'),
    ('written-agreement', 'Written Agreement'),
)


def _check(key, learner):
    if source_record(key, learner.pk) is not None:
        return 'already_issued', 'The current document is already issued.'
    if not service.final_learner_document_ready(learner):
        return 'blocked', 'Finish the learner enrolment before issuing final documents.'
    blocker = service.issue_blocker(key, learner)
    if blocker:
        return 'blocked', blocker
    if not service.ready():
        return 'blocked', 'Document template storage is unavailable.'
    selected = service.issuance_reference(key, learner)
    if selected['content'].get('designTheme') != 'purple-reference-v2':
        return 'blocked', 'Publish the applicable purple document template before issuing.'
    if key == 'apprenticeship-agreement':
        from .apprenticeship_agreement import derive_particulars
        derive_particulars(learner)
    elif key == 'ilr':
        from .ilr_document import derive_learner_details, derive_answers
        derive_learner_details(learner)
        derive_answers(learner)
    elif key == 'training-plan':
        from .training_plan_document import derive_content
        from .training_plan_activities import require_applied_plan, require_ready
        from .learning_providers import provider_snapshot
        derived = derive_content(learner, activities=True, provider=provider_snapshot(learner, include_logo=True))
        require_applied_plan(learner, derived.get('activitiesOverview'))
        require_ready(derived.get('activitiesOverview'))
    else:
        from .written_agreement import derive_content
        from .learning_providers import provider_snapshot
        derive_content(learner, provider=provider_snapshot(learner, include_logo=True))
    return 'ready', 'Ready to issue.'


@staff_only()
def document_issue_readiness(request, pk):
    if request.method != 'GET':
        return JsonResponse({'error': 'Method not allowed.'}, status=405)
    learner = EnrolmentUser.all_learners.filter(pk=pk).first()
    if learner is None:
        return JsonResponse({'error': 'Learner not found.'}, status=404)
    items = []
    for key, label in DOCUMENTS:
        try:
            status, reason = _check(key, learner)
        except (service.TemplateError, ValueError) as exc:
            status, reason = 'blocked', str(exc)
        except DatabaseError:
            status, reason = 'blocked', 'The document source is temporarily unavailable. Retry after checking the database connection.'
        items.append({'key': key, 'label': label, 'status': status, 'reason': reason})
    response = JsonResponse({'documents': items})
    response['Cache-Control'] = 'private, no-store'
    return response
