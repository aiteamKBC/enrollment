"""Staff-owned job acceptance, status and private result download."""

from django.conf import settings
from django.db import DatabaseError, connections
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST

from login.permissions import staff_only

from .models import BackgroundJob
from .services import enqueue


EXPORT_FILTERS = frozenset({"search", "type", "postcode", "cityTown", "status",
                            "category", "contactName", "contactEmail", "includeMerged"})


def _private(response):
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@require_POST
@csrf_protect
@staff_only()
def queue_organisations_export(request):
    if not settings.BACKGROUND_ORGANISATION_EXPORTS_ENABLED:
        return _private(JsonResponse({"code": "background_exports_disabled",
                                      "fallbackAllowed": True}, status=409))
    if any(key not in EXPORT_FILTERS for key in request.GET):
        return _private(JsonResponse({"error": "Unsupported export filter."}, status=400))
    filters = {key: request.GET.getlist(key) for key in sorted(request.GET)}
    if any(len(values) > 20 or any(len(value) > 200 for value in values)
           for values in filters.values()):
        return _private(JsonResponse({"error": "Export filter is too long."}, status=400))
    # A missing migration is provably pre-acceptance. A failure during enqueue
    # could have happened after commit, so never tell the client to run a
    # second synchronous export in that ambiguous case.
    try:
        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT to_regclass(%s)", [BackgroundJob._meta.db_table])
            ledger = cursor.fetchone()[0]
    except DatabaseError:
        return _private(JsonResponse({"code": "job_ledger_unavailable"}, status=503))
    if ledger is None:
        return _private(JsonResponse({"code": "job_ledger_missing",
                                      "fallbackAllowed": True}, status=503))
    try:
        job = enqueue(kind="organisations_export", owner_account_id=request.login_account.pk,
                      payload={"filters": filters})
    except DatabaseError:
        return _private(JsonResponse({"code": "job_acceptance_uncertain"}, status=503))
    return _private(JsonResponse({"id": str(job.pk), "status": job.status}, status=202))


def _owned_job(request, job_id, *, with_result=False):
    queryset = BackgroundJob.objects.filter(pk=job_id,
                                            owner_account_id=request.login_account.pk)
    return (queryset if with_result else queryset.defer("result_bytes")).first()


@require_GET
@staff_only()
def job_status(request, job_id):
    job = _owned_job(request, job_id)
    if job is None:
        return _private(JsonResponse({"error": "Job not found."}, status=404))
    result_ready = job.status == "completed" and (
        job.result_expires_at is None or job.result_expires_at > timezone.now())
    return _private(JsonResponse({"id": str(job.pk), "status": job.status,
                                  "attempts": job.attempts, "resultReady": result_ready,
                                  "errorCode": job.error_code if job.status == "failed" else ""}))


@require_GET
@staff_only()
def job_result(request, job_id):
    job = _owned_job(request, job_id, with_result=True)
    if job is None:
        return _private(JsonResponse({"error": "Job not found."}, status=404))
    if job.status != "completed" or job.result_bytes is None or (
        job.result_expires_at is not None and job.result_expires_at <= timezone.now()
    ):
        return _private(JsonResponse({"error": "Result is unavailable."}, status=404))
    response = HttpResponse(bytes(job.result_bytes), content_type=job.result_content_type)
    response["Content-Disposition"] = f'attachment; filename="{job.result_filename}"'
    return _private(response)
