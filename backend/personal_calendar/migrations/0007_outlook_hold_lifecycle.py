from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('personal_calendar', '0006_reservation_query_indexes')]
    operations = [
        migrations.AddField('meetingreservation','hold_operations',models.JSONField(default=list)),
        migrations.AddField('meetingreservation','hold_state',models.CharField(default='not_requested',max_length=24)),
        migrations.AddField('meetingreservation','hold_next_attempt_at',models.DateTimeField(null=True)),
        migrations.AddField('meetingreservation','hold_lease_id',models.UUIDField(null=True)),
        migrations.AddField('meetingreservation','hold_lease_until',models.DateTimeField(null=True)),
        migrations.AddIndex('meetingreservation',models.Index(fields=('hold_next_attempt_at',),condition=models.Q(hold_state__in=('pending','cleanup_pending')),name='pc_hold_due')),
        migrations.AddIndex('meetingreservation',models.Index(fields=('hold_lease_until',),condition=models.Q(hold_state='processing'),name='pc_hold_lease')),
        migrations.AddConstraint('meetingreservation',models.CheckConstraint(condition=models.Q(hold_state__in=('not_requested','pending','processing','ready','cleanup_pending','cleaned','attention_required')),name='pc_hold_state')),
        migrations.AddConstraint('meetingreservation',models.CheckConstraint(condition=(models.Q(hold_state='processing',hold_lease_id__isnull=False,hold_lease_until__isnull=False) | (~models.Q(hold_state='processing') & models.Q(hold_lease_id__isnull=True,hold_lease_until__isnull=True))),name='pc_hold_claim')),
    ]
