"""Admin correction of the ILR Prior Attainment effective date."""
import json

from django.db import DatabaseError, transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_protect

from .auth import enrolment_login_required
from .extended_ilr import KINDS
from .ilr_effective_dates import EDUCATION_KEY, correct_education_date, education_date
from .models import ExtendedIlr
from .wizard_steps import read_ilr_details


def _admin(request):
    account = getattr(request, 'login_account', None)
    if account is not None:
        return account.role == 'admin' and account.subject_type == 'staff' and account.is_active
    return bool(getattr(getattr(request, 'user', None), 'is_superuser', False))


def _response(details, row):
    metadata = (row.wizard_draft or {}).get(EDUCATION_KEY) if row else None
    return {'educationLevel': (details or {}).get('highestQualification') or '',
            'dateLevelAppliesFrom': education_date(metadata),
            'firstSavedAt': (metadata or {}).get('firstSavedAt') if isinstance(metadata, dict) else None}


@enrolment_login_required
@csrf_protect
def education_level_date(request, kind, learner_id):
    if request.method not in {'GET', 'PATCH'}:
        return JsonResponse({'error': 'Method not allowed.'}, status=405)
    if not _admin(request):
        return JsonResponse({'error': 'Administrators only.'}, status=403)
    model = KINDS.get(kind)
    if model is None:
        return JsonResponse({'error': 'Unknown learner kind.'}, status=400)
    try:
        learner = model.objects.filter(pk=learner_id).first()
        if learner is None:
            return JsonResponse({'error': 'Learner not found.'}, status=404)
        details = read_ilr_details(kind, learner_id)
        if request.method == 'GET':
            row = ExtendedIlr.objects.filter(learner_kind=kind, learner_id=learner_id).first()
            return JsonResponse(_response(details, row))
        if len(request.body) > 2048:
            return JsonResponse({'error': 'Payload too large.'}, status=413)
        try:
            payload = json.loads(request.body)
            if not isinstance(payload, dict) or 'dateLevelAppliesFrom' not in payload:
                raise ValueError('Date Level Applies From is required in the request.')
            proposed = payload['dateLevelAppliesFrom']
            if proposed and not (details or {}).get('highestQualification'):
                raise ValueError('Save the learner education level before setting its effective date.')
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            return JsonResponse({'error': str(exc)}, status=400)
        with transaction.atomic(using='enrolment'):
            learner = model.objects.select_for_update().get(pk=learner_id)
            row = ExtendedIlr.objects.select_for_update().filter(
                learner_kind=kind, learner_id=learner_id).first()
            draft = dict(row.wizard_draft or {}) if row else {}
            account = getattr(request, 'login_account', None)
            try:
                draft[EDUCATION_KEY] = correct_education_date(
                    draft.get(EDUCATION_KEY), proposed,
                    actor_id=getattr(account, 'subject_id', None) or getattr(getattr(request, 'user', None), 'pk', None),
                    actor=str(getattr(account, 'email', '') or getattr(getattr(request, 'user', None), 'username', '')),
                    now=timezone.now())
            except ValueError as exc:
                return JsonResponse({'error': str(exc)}, status=400)
            if row is None:
                row = ExtendedIlr(learner_kind=kind, learner_id=learner_id,
                                  learner_name=learner.username, answers={}, wizard_draft=draft)
            else:
                row.wizard_draft = draft
            row.save()
            return JsonResponse(_response(details, row))
    except DatabaseError:
        return JsonResponse({'error': 'Education level date could not be saved. Please try again.'}, status=503)
