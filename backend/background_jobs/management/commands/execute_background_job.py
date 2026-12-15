"""Child process for one bounded job execution; invoked only by the worker."""

import uuid

from django.core.management.base import BaseCommand

from background_jobs.services import execute


class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument("job_id", type=uuid.UUID)
        parser.add_argument("token", type=uuid.UUID)

    def handle(self, *args, **options):
        if not execute(options["job_id"], options["token"]):
            raise RuntimeError("Job lease was superseded")
