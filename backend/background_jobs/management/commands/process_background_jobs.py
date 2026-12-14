"""Independent durable worker; run as its own supervised process."""

import logging
import subprocess
import sys
import time

from django.conf import settings
from django.core.management.base import BaseCommand

from background_jobs.services import claim, fail, purge


logger = logging.getLogger(__name__)
JOB_TIMEOUT_SECONDS = 90


class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")
        parser.add_argument("--poll-seconds", type=float, default=1.0)

    def handle(self, *args, **options):
        if options["poll_seconds"] < 0.1:
            raise ValueError("Polling must be at least 0.1 seconds")
        last_purge = 0.0
        while True:
            if time.monotonic() - last_purge >= 60:
                purge()
                last_purge = time.monotonic()
            claimed = claim()
            if claimed:
                job_id, token = claimed
                try:
                    subprocess.run(
                        [sys.executable, str(settings.BASE_DIR / "manage.py"),
                         "execute_background_job", str(job_id), str(token)],
                        cwd=settings.BASE_DIR, timeout=JOB_TIMEOUT_SECONDS,
                        check=True, capture_output=True,
                    )
                except subprocess.TimeoutExpired:
                    logger.warning("Background job %s timed out", job_id)
                    fail(job_id, token, code="timeout")
                except subprocess.CalledProcessError:
                    logger.exception("Background job %s failed", job_id)
                    fail(job_id, token, code="execution_failed")
            if options["once"]:
                return
            if not claimed:
                time.sleep(options["poll_seconds"])
