from django.core.management.base import BaseCommand,CommandError
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.conf import settings
from personal_calendar.models import MeetingReservation
from personal_calendar import reservations, holds

class Command(BaseCommand):
    help='Materialize elapsed reservation expiry. Effective expiry is enforced on every validation even without this command.'
    def add_arguments(self,parser):
        parser.add_argument('--batch-size',type=int,default=200)
        parser.add_argument('--max-batches',type=int,default=10)
        parser.add_argument('--hold-limit',type=int,default=20)
        parser.add_argument('--diagnostics',action='store_true')
    def handle(self,*args,**options):
        if options['diagnostics']:
            # Operational only: counts/states, never mailboxes or event content.
            from django.db.models import Count
            self.stdout.write(str(list(MeetingReservation.objects.exclude(hold_state='not_requested').values('hold_state').annotate(count=Count('pk')))))
            return
        if not reservations.enabled():raise CommandError('Reservation enforcement is disabled; no records were changed.')
        size=options['batch_size'];batches=options['max_batches']
        if not 1<=size<=1000 or not 1<=batches<=100 or not 1<=options['hold_limit']<=100:
            raise CommandError('Use batch-size 1..1000, max-batches 1..100 and hold-limit 1..100.')
        count=0
        for _ in range(batches):
            with transaction.atomic():
                rows=list(MeetingReservation.objects.select_for_update(skip_locked=True,no_key=True).filter(
                    status='temporarily_reserved',expires_at__lte=timezone.now()).only('id').order_by('expires_at','pk')[:size])
                count+=MeetingReservation.objects.filter(pk__in=[row.pk for row in rows],status='temporarily_reserved').update(
                    status='expired',expired_at=F('expires_at'),reason=reservations.EXPIRY_REASON)
                if holds.enabled():
                    for row in MeetingReservation.objects.filter(pk__in=[row.pk for row in rows]):
                        holds.pending_expiry(row,timezone.now())
            if len(rows)<size:break
        self.stdout.write(f'Expired {count} reservations; historical occurrences retained.')
        if holds.enabled():
            if not getattr(settings,'PERSONAL_CALENDAR_OUTLOOK_WRITES_ENABLED',False):
                self.stdout.write('Outlook writes disabled; durable operations retained.')
                return
            self.stdout.write(f'Processed {holds.run(limit=options["hold_limit"])} hold lifecycles.')
