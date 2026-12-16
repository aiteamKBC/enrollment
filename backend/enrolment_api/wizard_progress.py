"""Learner Next acknowledgements, separate from academic/evidence completion.

These receipts only drive the wizard's progress display. They never authorize
navigation, signatures, submission, academic decisions or module assignment.
"""
import json

from django.db import connections, transaction, DatabaseError, router
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from .auth import enrolment_login_required
from .models import ExtendedIlr
from .wizard_layout import effective_layout
from learner_api.models import EnrolmentUser, CommercialUser

PROGRESS_KEY = 'wizardStepProgress'
BUILTIN_STEPS = {'introduction', 'before-you-begin', 'ilr-details',
                 'ilr', 'programme-suitability', 'cv-job', 'plr', 'skills-radar',
                 'your-modules', 'inclusion', 'policies', 'contract-of-services',
                 'initial-assessments', 'next-steps'}


def preserve_progress(incoming, previous):
    """A stale autosave or staff edit cannot erase or manufacture Next receipts."""
    result = {k: v for k, v in incoming.items() if k != PROGRESS_KEY}
    if PROGRESS_KEY in previous:
        result[PROGRESS_KEY] = previous[PROGRESS_KEY]
    return result


@enrolment_login_required
@csrf_exempt
def complete_wizard_step(request, kind, learner_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed.'}, status=405)
    account = getattr(request, 'login_account', None)
    if not account or account.role != 'learner':
        return JsonResponse({'error': 'Only the learner can confirm their step.'}, status=403)
    from personal_calendar.reservations import progression_error
    reservation_error=progression_error(request,'complete_wizard_step')
    if reservation_error is not None:return reservation_error
    model = {'apprenticeship': EnrolmentUser, 'commercial': CommercialUser}.get(kind)
    if model is None:
        return JsonResponse({'error': 'Unknown learner kind.'}, status=400)
    try:
        data = json.loads(request.body) if len(request.body) <= 2048 else None
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get('step'), str):
        return JsonResponse({'error': 'Provide the completed step.'}, status=400)
    try:
        # Same learner lock/order as wizard saves and controlled programme changes.
        using = router.db_for_write(ExtendedIlr)
        with transaction.atomic(using=using):
            learner = model.objects.using(using).select_for_update().filter(pk=learner_id).first()
            if learner is None:
                return JsonResponse({'error': 'Learner not found.'}, status=404)
            with connections[using].cursor() as cursor:
                current = effective_layout(cursor, kind, int(learner_id), layout_keys=('steps', 'contractRollout', 'programmeSuitability'))
            steps = current[1].get('steps', []) if current else []
            visible = {s['slug'] for s in steps if not s.get('hidden')} if steps else set(BUILTIN_STEPS)
            if steps:
                # Match the existing frontend resolver's historical built-in fallback.
                visible |= BUILTIN_STEPS - {s['slug'] for s in steps} - {'your-modules', 'contract-of-services'}
                if (current[1].get('programmeSuitability') or {}).get('enabled'):
                    visible.add('programme-suitability')
            if kind == 'apprenticeship':
                visible.add('ilr-details')  # Existing learner layout always restores this signed step.
            else:
                visible -= {'inclusion', 'contract-of-services'}
            visible.discard('personal-details')
            if data['step'] not in visible:
                return JsonResponse({'error': 'This step is not in your enrolment layout.'}, status=400)
            row = ExtendedIlr.objects.using(using).filter(learner_kind=kind, learner_id=learner_id).first()
            if row is None:
                return JsonResponse({'error': 'Save your answers before continuing.'}, status=409)
            draft = row.wizard_draft or {}
            progress = dict(draft.get(PROGRESS_KEY) or {})
            receipt = progress.get(data['step']) or {}
            revision = draft.get('programmeChangeRevision')
            if not receipt.get('completedAt') or receipt.get('programmeChangeRevision') != revision:
                progress[data['step']] = {'completedAt': timezone.now().isoformat(), 'programmeChangeRevision': revision}
                # No answer, projection, signature, status or academic record is written.
                row.wizard_draft = {**draft, PROGRESS_KEY: progress}
                row.save(using=using, update_fields=['wizard_draft'])
            return JsonResponse({'progress': progress})
    except DatabaseError:
        return JsonResponse({'error': 'Your step confirmation could not be saved. Please retry.'}, status=503)
