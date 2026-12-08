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

logger = logging.getLogger(__name__)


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
            if isinstance(data, dict) and data.get('action') == 'preview_recurring':
                if set(data) - {'action', 'recurring', 'revision', 'contextKey'}:
                    raise ValueError('Provide only recurring preview fields.')
                current = build(kind, learner_id)
                if data.get('contextKey') != current.get('contextKey') or data.get('revision') != current.get('revision'):
                    raise CalendarConflict('The schedule changed. Reload before calculating preferences.')
                return JsonResponse(preview(current, data.get('recurring')))
            account = getattr(request, 'login_account', None)
            result = save(kind, learner_id, data, str(account.pk) if account else 'staff')
        result.pop('_projectedPreferences', None)
        return JsonResponse(result)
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
