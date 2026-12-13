"""Provider/second scoped official serials for immutable diagnostic filenames."""
from django.db import connections

from programme_suitability.phase7_models import IlrXmlArtifact
from .phase4b_service import fail
from .phase6_xml import diagnostic_filename


def allocate_filename(ukprn, generated_at):
    prefix = f'DIAGNOSTIC-ILR-{ukprn:08d}-2627-{generated_at:%Y%m%d-%H%M%S}-'
    with connections['default'].cursor() as cursor:
        cursor.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))',
                       [f'ilr-artifact:{prefix}'])
    used = {int(name[-6:-4]) for name in IlrXmlArtifact.objects.filter(
        filename__startswith=prefix).values_list('filename', flat=True)}
    serial = next((value for value in range(1, 100) if value not in used), None)
    if serial is None:
        fail('filename_serial_exhausted', 'Too many ILR diagnostics generated in one second')
    return serial, diagnostic_filename(ukprn, generated_at, serial)
