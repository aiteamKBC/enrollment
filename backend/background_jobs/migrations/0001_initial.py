import uuid

from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [
        migrations.CreateModel(name="BackgroundJob", fields=[
            ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
            ("kind", models.CharField(max_length=64)),
            ("owner_account_id", models.BigIntegerField()),
            ("payload", models.JSONField()),
            ("dedupe_key", models.CharField(max_length=64)),
            ("status", models.CharField(max_length=16, default="queued")),
            ("attempts", models.PositiveSmallIntegerField(default=0)),
            ("max_attempts", models.PositiveSmallIntegerField(default=3)),
            ("run_after", models.DateTimeField()),
            ("lease_expires_at", models.DateTimeField(null=True, blank=True)),
            ("lease_token", models.UUIDField(null=True, blank=True)),
            ("result_bytes", models.BinaryField(null=True, blank=True)),
            ("result_content_type", models.CharField(max_length=128, blank=True)),
            ("result_filename", models.CharField(max_length=128, blank=True)),
            ("result_expires_at", models.DateTimeField(null=True, blank=True)),
            ("error_code", models.CharField(max_length=64, blank=True)),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("started_at", models.DateTimeField(null=True, blank=True)),
            ("finished_at", models.DateTimeField(null=True, blank=True)),
        ], options={"indexes": [
            models.Index(fields=["status", "run_after"], name="bgjob_ready_idx"),
            models.Index(fields=["owner_account_id", "created_at"], name="bgjob_owner_idx"),
        ], "constraints": [
            models.UniqueConstraint(fields=["dedupe_key"],
                                    condition=Q(status__in=["queued", "running"]),
                                    name="bgjob_active_dedupe"),
        ]}),
    ]
