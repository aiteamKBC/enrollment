"""Opt-in, per-calendar atomic migration of legacy JSON into typed occurrences."""
from copy import deepcopy
import json
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction, DatabaseError
from django.utils import timezone
from learner_api.models import EnrolmentUser
from programme_suitability.enrolment_catalogue import PROGRAMME_CODES
from personal_calendar import occurrences
from personal_calendar.models import LearningCalendar, LearningCalendarRevision
from personal_calendar.requirements import requirements, coaching_period
from personal_calendar.scheduling import reconcile
from personal_calendar.recurring import rules
from personal_calendar.policy import UK


def plan(calendar):
    if not EnrolmentUser.all_learners.using(calendar._state.db).filter(pk=calendar.learner_id).exists():
        raise ValueError('Legacy calendar has no authoritative learner. Nothing was converted.')
    snapshot=deepcopy(calendar.academic_snapshot)
    programme=occurrences.reference(occurrences.CatalogProgramme,snapshot.get('programmeId'),strict=True)
    if not snapshot.get('confirmedProgrammeId'):
        matches=[key for key,value in PROGRAMME_CODES.items() if value in (programme.code,programme.external_id)]
        if len(matches)!=1:
            raise ValueError('Legacy programme has no unambiguous stable programme mapping.')
        snapshot['confirmedProgrammeId']=matches[0]
    now=timezone.now().astimezone(UK)
    required,contingent,issues=requirements(snapshot,now.date())
    preferences,summary=reconcile(calendar.preferences,required,snapshot.get('teaching',[]),now=now,coaching_scope=coaching_period(snapshot) or {})
    snapshot['schedulingRules']=rules(snapshot)
    return snapshot,preferences,required,contingent,summary


class Command(BaseCommand):
    help='Plan legacy occurrence backfill (read-only by default). --apply requires separately approved Enrolment migration/activation.'

    def add_arguments(self, parser):
        parser.add_argument('--apply',action='store_true')
        parser.add_argument('--calendar-id',type=int)

    def handle(self, *args, **options):
        if not occurrences.enabled():
            raise CommandError('Normalized occurrence storage is disabled in these settings.')
        query=LearningCalendar.objects.filter(occurrence_storage_version=0).order_by('pk')
        if options['calendar_id']:
            query=query.filter(pk=options['calendar_id'])
        results=[]
        for calendar_id in query.values_list('pk',flat=True).iterator():
            try:
                if not options['apply']:
                    calendar=LearningCalendar.objects.get(pk=calendar_id)
                    snapshot,prefs,required,contingent,summary=plan(calendar)
                    results.append({'calendarId':calendar_id,'mode':'plan_only','legacyPreferences':len(calendar.preferences),
                                    'requiredOccurrences':len(required),'contingentOccurrences':len(contingent),'requiresReview':len(summary['affected'])})
                    continue
                with transaction.atomic():
                    calendar=LearningCalendar.objects.select_for_update().get(pk=calendar_id)
                    if calendar.occurrence_storage_version:
                        continue
                    snapshot,prefs,required,contingent,summary=plan(calendar)
                    # Preserve original evidence even for a legacy import which
                    # predates the regular revision-writing service.
                    LearningCalendarRevision.objects.get_or_create(calendar=calendar,number=calendar.revision,defaults={
                        'academic_snapshot':calendar.academic_snapshot,'preferences':deepcopy(calendar.preferences),
                        'summary':{'event':'LEGACY_JSON_BASELINE'},'actor':'occurrence-backfill'})
                    calendar.revision+=1
                    calendar.academic_snapshot=snapshot
                    calendar.save(update_fields=['revision','academic_snapshot','updated_at'])
                    revision=LearningCalendarRevision.objects.create(calendar=calendar,number=calendar.revision,academic_snapshot=snapshot,
                        preferences=prefs,summary={'event':'OCCURRENCE_BACKFILL',**summary},actor='occurrence-backfill')
                    occurrences.persist(calendar,prefs,required,contingent,snapshot,revision)
                    results.append({'calendarId':calendar_id,'mode':'applied','occurrences':len(occurrences.rows(calendar))})
            except (ValueError,KeyError,TypeError) as error:
                results.append({'calendarId':calendar_id,'mode':'blocked','reason':str(error)})
            except DatabaseError:
                results.append({'calendarId':calendar_id,'mode':'blocked','reason':'Occurrence constraints could not be satisfied; legacy JSON retained.'})
        self.stdout.write(json.dumps({'apply':options['apply'],'calendars':results}))
