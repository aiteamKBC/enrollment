import json
import logging

from django.db import DatabaseError, IntegrityError
from django.db.migrations.recorder import MigrationRecorder
from django.db import connection
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods
from django.views.decorators.cache import never_cache

from enrolment_api.auth import enrolment_login_required
from programme_suitability.permissions import is_staff
from programme_suitability.catalog_models import CatalogProgramme
from .service import build, save, preview, CalendarConflict
from .sessions import sync
from .session_source import SessionsUnavailable
from . import occurrences


def availability_actor(request):
    import hashlib
    account = getattr(request, 'login_account', None)
    user = getattr(request, 'user', None)
    session = request.COOKIES.get('kbc_session', '') or getattr(getattr(request, 'session', None), 'session_key', '') or ''
    return hashlib.sha256(f'{getattr(account,"pk",None)}:{getattr(user,"pk",None)}:{session}'.encode()).hexdigest()


@never_cache
@enrolment_login_required
@require_http_methods(['GET'])
def meeting_availability(request, kind, learner_id):
    from .on_demand import fetch
    from .graph_availability import Unavailable
    try:
        current = build(kind, learner_id)
        if request.GET.get('context') and request.GET['context'] != current.get('contextKey'):
            return JsonResponse({'error':'The meeting schedule changed. Reload before checking availability.',
                                 'code':'context_changed'}, status=409)
        return JsonResponse(fetch(current, kind, learner_id, availability_actor(request)))
    except Unavailable as exc:
        return JsonResponse({'error':str(exc),'code':exc.code}, status=503)
    except LookupError:
        return JsonResponse({'error':'Not found.'}, status=404)
    except DatabaseError:
        return JsonResponse({'error':'Internal meeting availability could not be verified.'}, status=503)

logger = logging.getLogger(__name__)


def calendar_payload(data, request):
    """Keep legacy detailed reads; recurring UI does not need per-date grids.

    Server snapshots and full options remain available to existing consumers.
    Scheduling validation always uses the complete internal build result.
    """
    result={key:value for key,value in data.items() if key!='_projectedPreferences'}
    if request.GET.get('projection')=='recurring':
        result.pop('snapshot',None)
        for collection in ('requirements', 'contingentRequirements'):
            if collection in result:
                result[collection]=[{key:value for key,value in item.items() if key not in ('options','ownershipByDate')} for item in result[collection]]
    return result


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['GET','POST'])
def meeting_reservation(request,kind,learner_id):
    from . import reservations
    if not reservations.enabled():
        return JsonResponse(reservations.summary(None) if request.method=='GET' else {'enabled':False,'error':'Temporary meeting reservations are not enabled.'},status=200 if request.method=='GET' else 409)
    try:
        if request.method=='GET': return JsonResponse(reservations.summary(reservations.observe(kind,learner_id)))
        body=json.loads(request.body)
        account=getattr(request,'login_account',None)
        response_context={}
        result=reservations.reserve(kind,learner_id,body,str(account.pk) if account else 'staff',response_context=response_context)
    except reservations.ScheduleNeedsChanges as exc:
        return JsonResponse({'error':str(exc),'code':'schedule_needs_changes',
                             'preview':exc.preview,'availability':exc.availability},status=409)
    except (ValueError,TypeError,KeyError) as exc:
        return JsonResponse({'error':str(exc) or 'Check the meeting reservation fields.','code':'reservation_not_saved'},status=409)
    except IntegrityError:
        return JsonResponse({'error':'Another reservation changed. Reload before retrying.','code':'reservation_not_saved'},status=409)
    except DatabaseError:
        logger.exception('Meeting reservation storage unavailable')
        return JsonResponse({'error':'Reservation storage is not ready. No replacement was partially saved.'},status=503)
    # reserve() has committed. A subsequent read/serialization failure cannot
    # honestly be reported as a failed reservation or invite another POST.
    try:
        calendar=calendar_payload(build(kind,learner_id,resolved=response_context.get('academic'),
            resolved_ownership=response_context.get('ownership')),request)
        return JsonResponse({'reservation':result,'calendar':calendar})
    except (DatabaseError,ValueError,TypeError,KeyError,LookupError) as exc:
        logger.warning('Reservation committed; calendar response unavailable (stage=calendar_response, type=%s)',type(exc).__name__)
        return JsonResponse({'reservation':result,'calendar':None,'code':'reservation_saved_calendar_unavailable',
            'message':'Your schedule was saved internally. Its latest details could not be loaded. Check reservation status before trying again.'},status=202)


def ready():
    recorder = MigrationRecorder(connection)
    migration = occurrences.SCHEMA_MIGRATION if occurrences.enabled() else '0002_occurrence_storage_version'
    return recorder.has_table() and recorder.migration_qs.filter(app='personal_calendar', name=migration).exists()


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
def learning_calendar(request, kind, learner_id):
    if not ready():
        return JsonResponse({'status': 'setup_required', 'message': 'Your Personal Learning Calendar is not available yet. The enrolment team is completing setup.'})
    try:
        if request.method == 'GET':
            result = build(kind, learner_id)
        else:
            data = json.loads(request.body)
            availability_token = data.pop('availabilityToken', None) if isinstance(data, dict) else None
            if isinstance(data, dict) and data.get('action') == 'preview_recurring':
                if set(data) - {'action', 'recurring', 'revision', 'contextKey', 'preferences'}:
                    raise ValueError('Provide only recurring preview fields.')
                current = build(kind, learner_id)
                if data.get('contextKey') != current.get('contextKey') or data.get('revision') != current.get('revision'):
                    raise CalendarConflict('The schedule changed. Reload before calculating preferences.')
                available = None
                if availability_token is not None:
                    from .on_demand import restore
                    available = restore(availability_token,current,kind,learner_id,availability_actor(request))
                return JsonResponse(preview(current, data.get('recurring'), available=available, selections=data.get('preferences')))
            account = getattr(request, 'login_account', None)
            result = save(kind, learner_id, data, str(account.pk) if account else 'staff',
                          availability_token=availability_token,availability_actor=availability_actor(request))
        return JsonResponse(calendar_payload(result,request))
    except LookupError:
        return JsonResponse({'error': 'Not found.'}, status=404)
    except (CalendarConflict, IntegrityError) as error:
        return JsonResponse({'error': str(error) if isinstance(error, CalendarConflict) else 'Another calendar change was saved. Reload and retry.'}, status=409)
    except (ValueError, TypeError, KeyError) as error:
        return JsonResponse({'error': str(error) if isinstance(error, ValueError) else 'Check the supplied calendar preference fields.'}, status=400)
    except DatabaseError:
        logger.exception('Personal calendar read/save failed.')
        return JsonResponse({'error': 'The learning calendar is temporarily unavailable. Existing academic records are unchanged.'}, status=503)


@never_cache
@enrolment_login_required
@csrf_protect
@require_http_methods(['POST'])
def sync_teaching_sessions(request, programme_id):
    if not is_staff(request):
        return JsonResponse({'error': 'Staff access is required.'}, status=403)
    if not ready():
        return JsonResponse({'error': 'Personal calendar storage migration is awaiting approval.'}, status=503)
    try:
        programme = CatalogProgramme.objects.get(pk=programme_id)
        return JsonResponse(sync(programme))
    except CatalogProgramme.DoesNotExist:
        return JsonResponse({'error': 'Programme not found.'}, status=404)
    except (SessionsUnavailable, ValueError) as error:
        return JsonResponse({'error': 'Actual teaching sessions could not be synchronised. The previous successful mirror is retained.',
                             'code': getattr(error, 'code', 'session_source_unavailable')}, status=503)
    except DatabaseError:
        logger.exception('Personal calendar session mirror failed.')
        return JsonResponse({'error': 'Teaching sessions could not be saved. Retry the refresh.', 'code': 'session_mirror_unavailable'}, status=503)
