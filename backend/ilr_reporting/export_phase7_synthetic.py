"""Copy one verified synthetic multi-learner batch from the disposable DB to docs."""
import os
from pathlib import Path

import django
django.setup()

from django.conf import settings  # noqa: E402
from django.db.models import Count  # noqa: E402
from learner_api.models import EnrolmentUser  # noqa: E402
from programme_suitability.phase7_models import IlrBatch, IlrBatchMembership, IlrXmlArtifact  # noqa: E402
from .phase6_xml import schema_release  # noqa: E402
from lxml import etree  # noqa: E402


def main():
    if settings.SETTINGS_MODULE != 'ilr_reporting.postgres_phase7_settings' or os.environ.get('ILR_DISPOSABLE_POSTGRES_APPROVED') != '1':
        raise RuntimeError('Synthetic export requires approved disposable settings')
    batch = (IlrBatch.objects.annotate(member_count=Count('memberships'))
             .filter(member_count=2, reason='Synthetic batch test').order_by('-created_at').first())
    if batch is None:
        raise RuntimeError('Synthetic two-learner batch was not found')
    members = IlrBatchMembership.objects.filter(batch=batch)
    ids = [row.profile.learner_id for row in members]
    names = list(EnrolmentUser.all_learners.using('enrolment').filter(pk__in=ids).values_list('username', flat=True))
    if len(names) != 2 or not all(name.startswith('Synthetic ') for name in names):
        raise RuntimeError('Refusing to export non-synthetic learner data')
    artifact = IlrXmlArtifact.objects.get(batch=batch)
    payload = bytes(artifact.xml_bytes)
    if not schema_release()[0].validate(etree.fromstring(payload)):
        raise RuntimeError('Stored synthetic batch does not pass the pinned XSD')
    destination = Path(__file__).resolve().parents[2] / 'docs/ilr-phase7-synthetic-batch.xml'
    destination.write_bytes(payload)
    print(f'Exported synthetic batch: learners=2, bytes={len(payload)}, sha256={artifact.artifact_sha256}')


if __name__ == '__main__':
    main()
