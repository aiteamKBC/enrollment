import logging
from django.db import DatabaseError, transaction
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_protect
from enrolment_api.auth import enrolment_login_required
from enrolment_api.wizard_layout import _actor
from .configuration import ConfigurationError
from .programme_assignment import ProgrammeAssignmentError
from . import programme_change as service
from .views import body, payload

logger = logging.getLogger(__name__)


@enrolment_login_required
@csrf_protect
def programme_change(request, kind, learner_id):
    account = getattr(request, 'login_account', None)
    if (kind != 'apprenticeship' or not account or account.role != 'learner'
            or account.subject_type != 'learner' or account.subject_id != learner_id):
        return JsonResponse({'error': 'The owning learner session is required.'}, status=403)
    if request.method not in {'GET', 'PUT'}:
        return JsonResponse({'error': 'Method not allowed.'}, status=405)
    try:
        if request.method == 'GET':
            result = service.load(kind, learner_id)
        else:
            with transaction.atomic(using='default'):
                row, changed = service.change(kind, learner_id, body(request), _actor(request))
                result = {'assessment': payload(row), 'changed': changed,
                          'message': 'Your confirmed programme has been updated. Complete the programme-dependent steps again.' if changed else 'Your programme is unchanged.'}
                response = JsonResponse(result)
                response['Cache-Control'] = 'private, no-store'
                return response
        response = JsonResponse(result)
        response['Cache-Control'] = 'private, no-store'
        return response
    except service.ChangeError as exc:
        return JsonResponse({'error': str(exc), 'code': exc.code}, status=exc.status)
    except ProgrammeAssignmentError as exc:
        return JsonResponse({'error': str(exc), 'code': 'PROGRAMME_CHANGE_REVIEW_REQUIRED'}, status=409)
    except ConfigurationError as exc:
        return JsonResponse({'error': str(exc)}, status=400)
    except DatabaseError:
        logger.exception('Programme change storage unavailable learner_id=%s', learner_id)
        return JsonResponse({'error': 'Programme change could not be completed safely. No partial change was saved. Please retry or contact admissions.'}, status=503)


@enrolment_login_required
@csrf_protect
def programme_change_modules(request, kind, learner_id):
    account = getattr(request, 'login_account', None)
    if kind != 'apprenticeship' or not account or account.role != 'learner' or account.subject_type != 'learner' or account.subject_id != learner_id:
        return JsonResponse({'error': 'The owning learner session is required.'}, status=403)
    if request.method not in {'GET', 'PUT'}:
        return JsonResponse({'error': 'Method not allowed.'}, status=405)
    try:
        result = service.module_choices(kind, learner_id, body(request) if request.method == 'PUT' else None)
        response = JsonResponse(result)
        response['Cache-Control'] = 'private, no-store'
        return response
    except (service.ChangeError, ConfigurationError, ProgrammeAssignmentError) as exc:
        return JsonResponse({'error': str(exc)}, status=getattr(exc, 'status', 409))
    except service.Assessment.DoesNotExist:
        return JsonResponse({'error': 'Confirm your programme first.'}, status=404)
    except DatabaseError:
        logger.exception('Programme-change module preferences unavailable learner_id=%s', learner_id)
        return JsonResponse({'error': 'Pathway preferences could not be saved. Reload and retry.'}, status=503)
