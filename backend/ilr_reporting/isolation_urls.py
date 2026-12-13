"""Only the Phase 2B rehearsal endpoints, unavailable in normal settings."""
from django.conf import settings
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.urls import path
from django.views.decorators.csrf import ensure_csrf_cookie

from . import learner_views, template_views, views


@ensure_csrf_cookie
def csrf_token(request):
    return JsonResponse({'csrfToken': get_token(request)})


urlpatterns = [
    path('learner_api/enrollment-csrf/', csrf_token),
    path('enrolment_api/ilr-reference/releases/', views.reference_releases),
    path('enrolment_api/ilr-reference/options/', views.reference_options),
    path('enrolment_api/ilr-reference/learning-aims/', views.learning_aim_search),
    path('enrolment_api/ilr-reference/validate-aim/', views.validate_aim_record),
    path('enrolment_api/ilr-reference/standards/', views.apprenticeship_standard_search),
    path('enrolment_api/programme-structure/catalog/ilr-template/preflight/', views.template_preflight),
    path('enrolment_api/programme-structure/catalog/programmes/<uuid:programme_id>/ilr-template/', template_views.programme_template),
    path('enrolment_api/programme-structure/catalog/programmes/<uuid:programme_id>/ilr-template/draft/', template_views.programme_template_draft),
    path('enrolment_api/programme-structure/catalog/programmes/<uuid:programme_id>/ilr-template/publish/', template_views.programme_template_publish),
    path('enrolment_api/programme-structure/catalog/programmes/<uuid:programme_id>/ilr-template/versions/<uuid:version_id>/', template_views.programme_template_version),
    path('enrolment_api/learners/<int:learner_id>/ilr/episodes/', learner_views.learner_episodes),
    path('enrolment_api/learners/<int:learner_id>/ilr/episodes/<uuid:episode_id>/', learner_views.learner_episode),
    path('enrolment_api/learners/<int:learner_id>/ilr/episodes/<uuid:episode_id>/aims/', learner_views.learner_aims),
    path('enrolment_api/learners/<int:learner_id>/ilr/episodes/<uuid:episode_id>/aims/<uuid:aim_id>/', learner_views.learner_aim),
    path('enrolment_api/learners/<int:learner_id>/ilr/episodes/<uuid:episode_id>/aims/<uuid:aim_id>/reconciliation/', learner_views.learner_aim_reconciliation),
    path('enrolment_api/learners/<int:learner_id>/ilr/episodes/<uuid:episode_id>/aims/<uuid:aim_id>/children/<str:kind>/', learner_views.learner_aim_children),
    path('enrolment_api/learners/<int:learner_id>/ilr/episodes/<uuid:episode_id>/aims/<uuid:aim_id>/children/<str:kind>/<uuid:record_id>/', learner_views.learner_aim_children),
]

if getattr(settings, 'ILR_PHASE4B_PERSISTENCE_ENABLED', False):
    from . import phase4b_views, phase5_views, phase6_views

    urlpatterns += [
        path('enrolment_api/ilr/providers/', phase4b_views.reporting_providers),
        path('enrolment_api/ilr/providers/<uuid:provider_id>/access/', phase4b_views.reporting_provider_access),
        path('enrolment_api/ilr/providers/<uuid:provider_id>/approve/', phase4b_views.reporting_provider_approve),
        path('enrolment_api/ilr/providers/<uuid:provider_id>/config/', phase4b_views.reporting_provider_configs),
        path('enrolment_api/ilr/providers/<uuid:provider_id>/config/<uuid:config_id>/approve/', phase4b_views.reporting_config_approve),
        path('enrolment_api/learners/<int:learner_id>/ilr/reporting-profile/<str:year>/', phase4b_views.learner_reporting_profile),
        path('enrolment_api/learners/<int:learner_id>/ilr/reporting-profile/<str:year>/admin/<str:kind>/<str:record_id>/', phase4b_views.learner_admin_record),
        path('enrolment_api/learners/<int:learner_id>/ilr/reporting-profile/<str:year>/corrections/', phase4b_views.learner_corrections),
        path('enrolment_api/learners/<int:learner_id>/ilr/reporting-profile/<str:year>/corrections/<uuid:draft_id>/', phase4b_views.learner_corrections),
        path('enrolment_api/learners/<int:learner_id>/ilr/reporting-profile/<str:year>/corrections/<uuid:draft_id>/seal/', phase4b_views.learner_correction_seal),
        path('enrolment_api/learners/<int:learner_id>/ilr/reporting-profile/<str:year>/corrections/<uuid:draft_id>/sources/', phase4b_views.learner_correction_sources),
        path('enrolment_api/learners/<int:learner_id>/ilr/reporting-profile/<str:year>/batch-decisions/', phase4b_views.learner_batch_decision),
        path('enrolment_api/learners/<int:learner_id>/ilr/reporting-profile/<str:year>/validation/', phase5_views.validation),
        path('enrolment_api/learners/<int:learner_id>/ilr/reporting-profile/<str:year>/qa-decision/', phase5_views.qa_decision),
        path('enrolment_api/learners/<int:learner_id>/ilr/reporting-profile/<str:year>/diagnostic-xml/', phase6_views.diagnostic_xml),
        path('enrolment_api/learners/<int:learner_id>/ilr/reporting-profile/<str:year>/diagnostic-xml/<uuid:event_id>/download/', phase6_views.diagnostic_download),
    ]

if getattr(settings, 'ILR_PHASE7_BATCH_ENABLED', False):
    from . import phase7_views
    urlpatterns += [
        path('enrolment_api/ilr/management/', phase7_views.management),
        path('enrolment_api/ilr/batches/preview/', phase7_views.preview),
        path('enrolment_api/ilr/batches/', phase7_views.generate),
        path('enrolment_api/ilr/batches/<uuid:batch_id>/', phase7_views.detail),
        path('enrolment_api/ilr/batches/<uuid:batch_id>/download/', phase7_views.download),
    ]
