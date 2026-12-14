"""PostgreSQL job claiming, fencing, retry and result retention."""

import hashlib
import json
import uuid
from datetime import timedelta

from django.db import IntegrityError, connections, transaction
from django.db.models import F, Q
from django.utils import timezone

from .models import BackgroundJob


LEASE_SECONDS = 120
RESULT_HOURS = 24


def _postgres(using):
    if connections[using].vendor != "postgresql":
        raise RuntimeError("Durable background jobs require PostgreSQL")


def enqueue(*, kind, owner_account_id, payload, using="default"):
    """Register a job on the caller's DB connection, safe inside an outer atomic block."""
    _postgres(using)
    canonical = json.dumps([kind, owner_account_id, payload], sort_keys=True, separators=(",", ":"))
    dedupe_key = hashlib.sha256(canonical.encode()).hexdigest()
    try:
        with transaction.atomic(using=using):
            job = BackgroundJob.objects.using(using).create(
                kind=kind, owner_account_id=owner_account_id, payload=payload,
                dedupe_key=dedupe_key, run_after=timezone.now(),
            )
        return job
    except IntegrityError:
        # The partial unique constraint arbitrates concurrent enqueue calls.
        return BackgroundJob.objects.using(using).get(
            dedupe_key=dedupe_key, status__in=["queued", "running"],
        )


def claim(*, using="default"):
    _postgres(using)
    now = timezone.now()
    with transaction.atomic(using=using):
        BackgroundJob.objects.using(using).filter(
            status="running", lease_expires_at__lte=now,
            attempts__gte=F("max_attempts"),
        ).update(status="failed", error_code="lease_expired", finished_at=now,
                 lease_token=None, lease_expires_at=None)
        job = (BackgroundJob.objects.using(using).select_for_update(skip_locked=True)
               .filter(attempts__lt=F("max_attempts"))
               .filter(Q(status="queued", run_after__lte=now) |
                       Q(status="running", lease_expires_at__lte=now))
               .order_by("run_after", "created_at").first())
        if job is None:
            return None
        job.status = "running"
        job.attempts += 1
        job.lease_token = uuid.uuid4()
        job.lease_expires_at = now + timedelta(seconds=LEASE_SECONDS)
        job.started_at = now
        job.error_code = ""
        job.save(using=using, update_fields=["status", "attempts", "lease_token",
                                             "lease_expires_at", "started_at", "error_code"])
        return job.id, job.lease_token


def finish(job_id, token, *, content, filename, content_type, using="default"):
    _postgres(using)
    now = timezone.now()
    with transaction.atomic(using=using):
        job = BackgroundJob.objects.using(using).select_for_update().get(pk=job_id)
        if job.status != "running" or job.lease_token != token:
            return False  # Another worker reclaimed the expired lease.
        job.status = "completed"
        job.result_bytes = content
        job.result_filename = filename
        job.result_content_type = content_type
        job.result_expires_at = now + timedelta(hours=RESULT_HOURS)
        job.finished_at = now
        job.lease_token = None
        job.lease_expires_at = None
        job.save(using=using)
        return True


def fail(job_id, token, *, code, using="default"):
    _postgres(using)
    now = timezone.now()
    with transaction.atomic(using=using):
        job = BackgroundJob.objects.using(using).select_for_update().get(pk=job_id)
        if job.status != "running" or job.lease_token != token:
            return False
        job.status = "failed" if job.attempts >= job.max_attempts else "queued"
        job.run_after = now + timedelta(seconds=min(60, 2 ** job.attempts))
        job.finished_at = now if job.status == "failed" else None
        job.lease_token = None
        job.lease_expires_at = None
        job.error_code = code[:64]
        job.save(using=using)
        return True


def purge(*, using="default"):
    _postgres(using)
    now = timezone.now()
    BackgroundJob.objects.using(using).filter(
        status="completed", result_expires_at__lte=now,
    ).update(result_bytes=None)
    BackgroundJob.objects.using(using).filter(
        status__in=["completed", "failed"],
        finished_at__lt=now - timedelta(days=7),
    ).delete()


def execute(job_id, token, *, using="default"):
    _postgres(using)
    job = BackgroundJob.objects.using(using).get(pk=job_id)
    if job.status != "running" or job.lease_token != token:
        return False
    if job.kind == "organisations_export":
        from django.http import QueryDict
        from learner_api.employers import _filtered_organisations
        from learner_api.organisation_export import organisations_workbook

        params = QueryDict(mutable=True)
        for key, values in job.payload["filters"].items():
            params.setlist(key, values)
        content = organisations_workbook(_filtered_organisations(params))
        return finish(job_id, token, content=content, filename="organisations.xlsx",
                      content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                      using=using)
    raise ValueError("Unknown background job kind")
