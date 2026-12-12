from django.http import JsonResponse
from django.urls import include, path
from .handoff import handoff
from coach_api.csrf import coach_csrf_token
from personal_calendar.manager_views import manager_queue, manager_schedule


def health(request):
    return JsonResponse({"service": "enrollment", "status": "ok"})


urlpatterns = [
    path('learner_api/manager-meeting-review/',manager_queue,name='manager-meeting-queue'),
    path('learner_api/manager-meeting-review/<str:kind>/<int:learner_id>/',manager_schedule,name='manager-meeting-schedule'),
    path("health/", health),
    path("learner_api/lms-handoff/", handoff, name='enrollment-lms-handoff'),
    path("learner_api/enrollment-csrf/", coach_csrf_token, name='enrollment-csrf'),
    path("enrolment_api/", include("enrolment_api.urls")),
    path("enrolment_api/programme-suitability/", include("programme_suitability.urls")),
    path("login_api/", include("enrollment_service.login_urls")),
    path("learner_api/", include("enrollment_service.learner_api_urls")),
    path("curriculum_api/", include("enrollment_service.curriculum_api_urls")),
    path("coach_api/", include("enrollment_service.coach_api_urls")),
]
