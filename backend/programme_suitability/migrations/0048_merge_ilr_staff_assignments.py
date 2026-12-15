"""Join independent ILR and local staff-assignment migration histories.

The staff-assignment branch adds fields only to CatalogDelivery and CatalogGroup.
The ILR branch creates separate reporting models and PostgreSQL guards. Neither
branch rewrites the other's migration state or existing rows.
"""
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ('programme_suitability', '0032_local_staff_assignments'),
        ('programme_suitability', '0047_phase8b_staff_grant_revocation'),
    ]

    operations = []
