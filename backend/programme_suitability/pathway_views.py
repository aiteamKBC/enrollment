import logging

from django.db import DatabaseError, transaction
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_protect
from enrolment_api.auth import enrolment_login_required
from enrolment_api.wizard_layout import _actor
from .configuration import ConfigurationError
from .models import Assessment, ModuleConfigurationDraft
from .modules_configuration import validate
from .modules_service import published_modules
from .permissions import is_staff
from .programme_assignment import ProgrammeAssignmentError
from .programme_change import ChangeError
from .pathway_catalogue import pcp, sources, inspect, whole_pathway_configuration, module_name_options
from .views import body

logger = logging.getLogger(__name__)


@enrolment_login_required
@csrf_protect
def cohort_pathway_draft(request, programme_id, cohort_id):
    if not is_staff(request):
        return JsonResponse({'error': 'Admissions staff access required.'}, status=403)
    if request.method not in {'GET', 'PUT'}:
        return JsonResponse({'error': 'Method not allowed.'}, status=405)
    from copy import deepcopy
    from . import cohort_pathways as scoped
    from .catalog_models import CatalogCohort
    try:
        account = getattr(request, 'login_account', None)
        actor = f'platform:{account.pk}' if account else f'django:{request.user.pk}'
        key = scoped.draft_key(actor, cohort_id)
        with transaction.atomic():
            source = scoped.source(programme_id, cohort_id)
            # Serialize first saves as well as updates without adding a table.
            CatalogCohort.objects.select_for_update().get(pk=cohort_id)
            version, published = published_modules(validate_rules=False)
            prior = next((r for r in scoped.records(published) if r['cohortId'] == str(cohort_id)), None)
            draft = ModuleConfigurationDraft.objects.select_for_update().filter(pk=key).first()
            record = deepcopy(draft.configuration['cohort'] if draft else prior or scoped.seed(published, source))
            base = draft.base_version if draft else version
            base_fingerprint = draft.configuration['baseFingerprint'] if draft else scoped.fingerprint(prior)
            if request.method == 'PUT':
                data = body(request)
                if data.get('baseVersion') != base or data.get('draftUpdatedAt') != (draft.updated_at.isoformat() if draft else None):
                    raise ChangeError('This cohort draft changed in another editor. Your unsaved edits remain on this page; reload and review before saving.')
                incoming = data.get('programme')
                if not isinstance(incoming, dict) or incoming.get('id') != 'PCP_L6':
                    raise ConfigurationError('Provide the PCP cohort pathway configuration.')
                if incoming.get('catalogueCohortId') != str(cohort_id):
                    raise ConfigurationError('The pathway mapping belongs to a different cohort.')
                history = deepcopy(draft.configuration.get('reviews', [])) if draft else []
                if 'reviewedPublishedFingerprint' in data:
                    if data['reviewedPublishedFingerprint'] != scoped.fingerprint(prior):
                        raise ChangeError('The cohort publication changed during review. Reload its current settings.')
                    history.append({'baseVersion': base, 'baseFingerprint': base_fingerprint, 'cohort': record})
                    base, base_fingerprint = version, scoped.fingerprint(prior)
                record = scoped.normalize([{'programmeId': str(programme_id), 'cohortId': str(cohort_id),
                    'cohortName': source['cohortName'], 'pathways': incoming.get('pathways')}])[0]
                scoped.review(record, source, reject_foreign=True)  # Allow unmapped drafts.
                draft, _ = ModuleConfigurationDraft.objects.update_or_create(pk=key, defaults={
                    'base_version': base, 'configuration': {'cohort': record, 'baseFingerprint': base_fingerprint, 'reviews': history}})
            check = scoped.review(record, source)
            stale = base_fingerprint != scoped.fingerprint(prior) and scoped.content(record) != scoped.content(prior or {})
            if stale:
                check['issues'].append('This cohort was published after the draft began. Compare it with the current publication before review; publication is blocked.')
                check['publishable'] = False
            response = JsonResponse({'configuration': scoped.configuration(record), 'baseVersion': base,
                'draftUpdatedAt': draft.updated_at.isoformat() if draft else None, 'hasDraft': bool(draft),
                'publishedVersion': version, 'publicationReviewRequired': stale, 'source': source,
                'publishedFingerprint': scoped.fingerprint(prior),
                'moduleOptions': scoped.options(source), 'published': prior, **check})
            response['Cache-Control'] = 'private, no-store'
            return response
    except (ConfigurationError, ChangeError) as exc:
        return JsonResponse({'error': str(exc)}, status=getattr(exc, 'status', 400))
    except DatabaseError:
        logger.exception('Cohort pathway draft unavailable')
        return JsonResponse({'error': 'Cohort pathways could not be loaded or saved. Please retry.'}, status=503)


@enrolment_login_required
@csrf_protect
def pathway_draft(request, programme_id):
    if not is_staff(request):
        return JsonResponse({'error': 'Admissions staff access required.'}, status=403)
    if request.method not in {'GET', 'PUT'}:
        return JsonResponse({'error': 'Method not allowed.'}, status=405)
    try:
        account = getattr(request, 'login_account', None)
        actor = f'platform:{account.pk}' if account else f'django:{request.user.pk}'
        with transaction.atomic():
            source = sources(programme_id)
            version, published = published_modules(validate_rules=False)
            draft = ModuleConfigurationDraft.objects.select_for_update().filter(pk=actor).first()
            config = whole_pathway_configuration(draft.configuration if draft else published)
            base = draft.base_version if draft else version
            if request.method == 'PUT':
                data = body(request)
                # A private draft may predate the publication. Saving its names
                # must not silently rebase it, publish it or discard other edits.
                # Keep its original base for the existing publication review.
                if 'baseVersion' not in data or data['baseVersion'] != base:
                    raise ChangeError('The draft version changed. Your edits are still on this page; review the latest saved draft before retrying.')
                if data.get('draftUpdatedAt') != (draft.updated_at.isoformat() if draft else None):
                    raise ChangeError('The shared modules draft changed in another editor. Reload before saving.')
                incoming = data.get('programme')
                if not isinstance(incoming, dict) or incoming.get('id') != 'PCP_L6':
                    raise ConfigurationError('Provide the PCP pathway configuration only.')
                incoming = {**incoming, 'catalogueBindingsVersion': 1}
                incoming.pop('catalogueSnapshot', None)
                config['programmes'] = [incoming if p['id'] == 'PCP_L6' else p for p in config['programmes']]
                config = whole_pathway_configuration(config)
                config = validate(config, publishing=False)
                draft, _ = ModuleConfigurationDraft.objects.update_or_create(pk=actor,
                    defaults={'configuration': config, 'base_version': base})
            review = inspect(config, source)
            stale = base != version
            if stale:
                review['issues'].append(f'This draft uses version {base}; review it alongside published version {version} before publishing.')
                review['publishable'] = False
            response = JsonResponse({'configuration': config, 'baseVersion': base,
                'draftUpdatedAt': draft.updated_at.isoformat() if draft else None, 'hasDraft': bool(draft),
                'publishedVersion': version, 'publicationReviewRequired': stale,
                'moduleNameOptions': module_name_options(source),
                'source': source, **review, 'published': pcp(published)})
            response['Cache-Control'] = 'private, no-store'
            return response
    except (ConfigurationError, ChangeError) as exc:
        return JsonResponse({'error': str(exc)}, status=getattr(exc, 'status', 400))
    except DatabaseError:
        logger.exception('PCP pathway configuration unavailable')
        return JsonResponse({'error': 'Pathway configuration could not be loaded or saved. Please retry.'}, status=503)


@enrolment_login_required
@csrf_protect
def pathway_choices(request, kind, learner_id):
    account = getattr(request, 'login_account', None)
    owner = bool(account and account.role == 'learner' and account.subject_type == 'learner' and account.subject_id == learner_id)
    staff_read = request.method == 'GET' and is_staff(request)
    if kind != 'apprenticeship' or not (owner or staff_read):
        return JsonResponse({'error': 'The owning learner session is required.'}, status=403)
    if request.method not in {'GET', 'PUT'}:
        return JsonResponse({'error': 'Method not allowed.'}, status=405)
    try:
        from .pathway_choices import choices
        result = choices(kind, learner_id, body(request) if request.method == 'PUT' else None, _actor(request))
        if staff_read:
            result['editable'] = False
            result['reasons'] = [*result['reasons'], 'Only the learner can change these pathway preferences.']
        response = JsonResponse(result)
        response['Cache-Control'] = 'private, no-store'
        return response
    except (ConfigurationError, ChangeError, ProgrammeAssignmentError) as exc:
        return JsonResponse({'error': str(exc)}, status=getattr(exc, 'status', 409))
    except Assessment.DoesNotExist:
        return JsonResponse({'error': 'Confirm PCP first.'}, status=404)
    except DatabaseError:
        logger.exception('PCP preferences unavailable learner_id=%s', learner_id)
        return JsonResponse({'error': 'Pathway preferences could not be saved safely. Reload and retry.'}, status=503)
