from django.urls import path
from . import views
from . import modules_views
from . import pathway_views
from .programme_change_views import programme_change, programme_change_modules
from . import rpl_report
from .programme_dates import programme_dates
from .learner_price import learner_price
from .module_schedules import learner_module_schedule
from .cohort_confirmation import cohort_module_confirmation
from .your_modules import your_modules, cohort_curriculum_review
from learner_api.module_activities import learner_module_activities_view
from personal_calendar.views import learning_calendar, sync_teaching_sessions, meeting_reservation, meeting_availability

urlpatterns = [
    path('pathways/<uuid:programme_id>/draft/', pathway_views.pathway_draft, name='pcp-pathway-draft'),
    path('pathways/<uuid:programme_id>/cohorts/<uuid:cohort_id>/draft/', pathway_views.cohort_pathway_draft, name='pcp-cohort-pathway-draft'),
    path('<str:kind>/<int:learner_id>/pathway-choices/', pathway_views.pathway_choices, name='pcp-pathway-choices'),
    path('<str:kind>/<int:learner_id>/programme-change/', programme_change, name='learner-programme-change'),
    path('<str:kind>/<int:learner_id>/programme-change/module-choices/', programme_change_modules, name='programme-change-module-choices'),
    path('<str:kind>/<int:learner_id>/personal-learning-calendar/', learning_calendar, name='personal-learning-calendar'),
    path('<str:kind>/<int:learner_id>/meeting-reservation/', meeting_reservation, name='meeting-reservation'),
    path('<str:kind>/<int:learner_id>/meeting-availability/', meeting_availability, name='meeting-availability'),
    path('calendar/programmes/<uuid:programme_id>/sync-sessions/', sync_teaching_sessions, name='personal-calendar-sync-sessions'),
    path('<str:kind>/<int:learner_id>/cohort-curriculum-review/', cohort_curriculum_review, name='cohort-curriculum-review'),
    path('<str:kind>/<int:learner_id>/your-modules/', your_modules, name='learner-your-modules'),
    path('<str:kind>/<int:learner_id>/module-activities/', learner_module_activities_view, name='learner-module-activities'),
    path('<str:kind>/<int:learner_id>/cohort-module-confirmation/', cohort_module_confirmation, name='cohort-module-confirmation'),
    path('<str:kind>/<int:learner_id>/module-schedules/', learner_module_schedule, name='learner-module-schedules'),
    path('modules/defaults/', modules_views.modules_defaults, name='modules-defaults'),
    path('modules/draft/', modules_views.modules_draft, name='modules-draft'),
    path('<str:kind>/<int:learner_id>/modules/', modules_views.learner_modules, name='learner-modules'),
    path("defaults/", views.configuration_defaults, name="suitability-defaults"),
    path("preview/", views.preview, name="suitability-preview"),
    path('<str:kind>/<int:learner_id>/suitability-rpl/', rpl_report.suitability_rpl_report, name='suitability-rpl-report'),
    path('<str:kind>/<int:learner_id>/programme-dates/', programme_dates, name='programme-dates'),
    path('<str:kind>/<int:learner_id>/learner-price/', learner_price, name='learner-price'),
    path('<str:kind>/<int:learner_id>/suitability-rpl/calculations/', rpl_report.rpl_calculations, name='suitability-rpl-calculations'),
    path('<str:kind>/<int:learner_id>/suitability-rpl/refresh-evidence/', rpl_report.refresh_rpl_evidence, name='suitability-rpl-refresh'),
    path('<str:kind>/<int:learner_id>/suitability-rpl/preview-pdf/', rpl_report.preview_suitability_rpl_report, name='suitability-rpl-preview-pdf'),
    path('<str:kind>/<int:learner_id>/suitability-rpl/issue/', rpl_report.issue_suitability_rpl_report, name='suitability-rpl-issue'),
    path('<str:kind>/<int:learner_id>/suitability-rpl/issued/', rpl_report.suitability_rpl_issued_documents, name='suitability-rpl-issued-documents'),
    path('<str:kind>/<int:learner_id>/suitability-rpl/issued/<uuid:issue_id>/signatures/', rpl_report.suitability_rpl_signatures, name='suitability-rpl-signatures'),
    path('<str:kind>/<int:learner_id>/suitability-rpl/ai/rpl-analysis/', rpl_report.suitability_rpl_analysis, name='suitability-rpl-analysis'),
    path('<str:kind>/<int:learner_id>/suitability-rpl/ai/stream/<str:draft_type>/', rpl_report.suitability_rpl_ai_stream, name='suitability-rpl-ai-stream'),
    path('<str:kind>/<int:learner_id>/suitability-rpl/ai/<str:draft_type>/', rpl_report.suitability_rpl_ai, name='suitability-rpl-ai'),
    path("<str:kind>/<int:learner_id>/", views.assessment, name="suitability-assessment"),
    path("<str:kind>/<int:learner_id>/review/", views.review, name="suitability-review"),
]
