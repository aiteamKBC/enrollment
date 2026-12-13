"""Normalized occurrence authority; legacy JSON is read only until adoption.

Only this adapter writes the two personal_calendar occurrence tables. It never
writes learner, academic, staff or external-calendar records.
"""
from copy import deepcopy
from datetime import date, datetime
from uuid import UUID

from django.conf import settings
from learner_api.models import EnrolmentUser
from programme_suitability.catalog_models import CatalogProgramme, CatalogCohort, CatalogModule, CatalogDelivery
from .models import MonthlyCoachingMeeting, ProgressReview
from .policy import UK, SUPPORT_MEETING_MINUTES

VERSION = 1
SCHEMA_MIGRATION = '0004_monthlycoachingmeeting_pc_mcm_original_month_and_more'
MODELS = (MonthlyCoachingMeeting, ProgressReview)
PROTECTED = {'confirmed','historical','cancelled'}


def enabled():
    return getattr(settings, 'PERSONAL_CALENDAR_OCCURRENCE_STORAGE', True)


def adopted(calendar):
    return bool(enabled() and calendar and calendar.occurrence_storage_version == VERSION)


def rows(calendar):
    return [row for model in MODELS for row in model.objects.using(calendar._state.db or 'default').filter(
        calendar_id=calendar.pk, learner_id=calendar.learner_id).order_by('requirement_id')]


def payload(row):
    result = deepcopy(row.metadata)
    result.update(date=row.actual_date.isoformat() if row.actual_date else '',
                  time=row.start_at.astimezone(UK).strftime('%H:%M') if row.start_at else '',
                  start=row.start_at.astimezone(UK).isoformat() if row.start_at else None,
                  end=row.end_at.astimezone(UK).isoformat() if row.end_at else None,
                  status=row.status, requirement=deepcopy(row.requirement_snapshot),
                  externalEventId=row.outlook_event_id or None, occurrenceId=str(row.pk))
    return result


def read(calendar, *, loaded=None):
    if not calendar:
        return {}
    if not adopted(calendar):
        return deepcopy(calendar.preferences)
    return {row.requirement_id: payload(row) for row in (loaded if loaded is not None else rows(calendar)) if row.required and row.start_at
            and (not row.metadata.get('_programmeChangeArchived') or row.status in PROTECTED or row.outlook_event_id)}


def canonical(preferences):
    return {key:{k:v for k,v in value.items() if k != 'occurrenceId'} for key,value in preferences.items()}


def reference(model, value, *, strict=False, using='default'):
    try:
        identity = UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        identity = None
    found = model.objects.using(using).filter(pk=identity).first() if identity else None
    if strict and not found:
        raise ValueError(f'A verified local {model._meta.verbose_name} reference is required for occurrence persistence.')
    return found


def persist(calendar, preferences, required, contingent, academic, revision, *, strict=True):
    """Called inside the calendar transaction, after saving its history revision.

    One UUID row per learner/requirement survives updates. Earlier complete values
    remain in LearningCalendarRevision; rows are never deleted by reconciliation.
    """
    source = EnrolmentUser.all_learners.using(calendar._state.db).only('id','learner_type').filter(pk=calendar.learner_id).first()
    if not source or (source.learner_type or 'apprenticeship') != calendar.learner_kind:
        raise ValueError('The calendar must refer to an existing learner of the same learner type.')
    alias=calendar._state.db or 'default'
    programme = reference(CatalogProgramme, academic.get('programmeId'), strict=strict, using=alias)
    home = reference(CatalogCohort, (academic.get('homeCohort') or {}).get('id'), using=alias)
    if home and programme and home.programme_id != programme.pk:
        raise ValueError('The occurrence cohort does not belong to its programme.')
    definitions = {r['id']:r for r in required}
    # Contingent home reviews can coexist with a selected alternative delivery
    # for the same academic requirement. They are separate, unscheduled evidence.
    contingent_defs = {f"contingent:{r.get('deliveryId')}:{r['id']}":r for r in contingent}
    reference_rows = [*definitions.values(), *contingent_defs.values(),
                      *(v.get('requirement') or {} for v in preferences.values())]
    def identities(key):
        found=set()
        for value in reference_rows:
            try: found.add(UUID(str(value.get(key))))
            except (ValueError,TypeError,AttributeError): pass
        return found
    references={CatalogModule:CatalogModule.objects.using(alias).in_bulk(identities('moduleId')),
        CatalogDelivery:CatalogDelivery.objects.using(alias).select_related('module','group__cohort').in_bulk(identities('deliveryId'))}
    def scoped_reference(model,value,required):
        try: found=references[model].get(UUID(str(value)))
        except (ValueError,TypeError,AttributeError): found=None
        if required and not found:
            raise ValueError(f'A verified local {model._meta.verbose_name} reference is required for occurrence persistence.')
        return found
    all_keys = set(preferences) | set(definitions) | set(contingent_defs)
    existing = {row.requirement_id:row for row in rows(calendar)}
    from .ownership import held_ids
    from django.utils import timezone
    held = held_ids(calendar, timezone.now(), alias) if existing else set()
    for key in sorted(all_keys):
        old = existing.get(key)
        if old and (old.status in PROTECTED or old.outlook_event_id):
            continue
        value = deepcopy(preferences.get(key) or {})
        requirement = deepcopy(definitions.get(key) or contingent_defs.get(key) or value.get('requirement') or {})
        requirement.pop('options', None)  # Candidate choices are not persisted meeting state.
        requirement.pop('ownershipByDate', None)
        kind = requirement.get('type') or ('coaching' if key.startswith('coaching:') else 'progress')
        model = MonthlyCoachingMeeting if kind == 'coaching' else ProgressReview
        if old and not isinstance(old, model):
            raise ValueError('A saved occurrence cannot change meeting type.')
        status = value.get('status') or ('contingent' if key in contingent_defs else 'needs_rescheduling')
        if status not in dict(model._meta.get_field('status').choices):
            raise ValueError('A legacy preference has an unsupported status; review it before backfilling.')
        if status == 'availability_verified' and (old is None or old.status != status):
            raise ValueError('Calendar availability cannot be certified during occurrence backfill.')
        start = datetime.fromisoformat(value['start']) if value.get('start') else None
        end = datetime.fromisoformat(value['end']) if value.get('end') else None
        if bool(start) != bool(end) or start and (start.tzinfo is None or end.tzinfo is None):
            raise ValueError('Occurrence start and end must be explicit timezone-aware datetimes.')
        actual = date.fromisoformat(value['date']) if start and value.get('date') else start.astimezone(UK).date() if start else None
        minutes = int((end-start).total_seconds()//60) if start else SUPPORT_MEETING_MINUTES
        if start and (actual != start.astimezone(UK).date() or end <= start):
            raise ValueError('Occurrence date and interval are inconsistent.')
        if status not in PROTECTED | {'superseded'} and start and (end-start).total_seconds() != SUPPORT_MEETING_MINUTES*60:
            raise ValueError('Future provisional occurrences must last exactly 50 minutes.')
        delivery = scoped_reference(CatalogDelivery, requirement.get('deliveryId'), strict and kind=='progress' and key in definitions)
        module = scoped_reference(CatalogModule, requirement.get('moduleId'), strict and kind=='progress' and key in definitions)
        if (delivery and programme and (delivery.module.programme_id != programme.pk or delivery.group.cohort.programme_id != programme.pk)
                or module and programme and module.programme_id != programme.pk):
            raise ValueError('An occurrence references curriculum outside its programme.')
        cohort = delivery.group.cohort if delivery else home
        fields = {'calendar_id':calendar.pk, 'learner_id':source.pk, 'programme_id':programme.pk if programme else None,
            'cohort_id':cohort.pk if cohort else None, 'preference_revision_id':revision.pk,
            'preference_key':kind, 'confirmed_programme_id':academic.get('confirmedProgrammeId') or '',
            'actual_date':actual, 'start_at':start, 'end_at':end, 'timezone':'Europe/London', 'duration_minutes':minutes,
            'status':status, 'required':key not in contingent_defs, 'academic_status':requirement.get('status') or academic.get('status',''),
            'approved_exception':{}, 'requirement_snapshot':requirement,
            'metadata':{k:v for k,v in value.items() if k not in ('date','time','start','end','status','requirement','externalEventId','occurrenceId')},
            'outlook_event_id':value.get('externalEventId') or ''}
        fields['booking_status'] = 'confirmed' if status == 'confirmed' else 'cancelled' if status == 'cancelled' else 'preference'
        if old and ('*' in held or str(old.pk) in held):
            fields['requirement_snapshot']['organiser'] = deepcopy(old.requirement_snapshot.get('organiser') or {})
            if 'ownership' in old.metadata:
                fields['metadata']['ownership'] = deepcopy(old.metadata['ownership'])
            else:
                fields['metadata'].pop('ownership', None)
        spec = (calendar.academic_snapshot.get('_recurringPreferences') or {}).get(kind) or {}
        if key in spec.get('exceptions',{}):
            fields['approved_exception']={'time':spec['exceptions'][key], 'preferredTime':spec.get('time'), 'explicitlyApproved':True}
        if kind == 'coaching':
            month = requirement.get('month') or key.removeprefix('coaching:')
            fields['coaching_month'] = date.fromisoformat(month+'-01')
        else:
            ordinal = requirement.get('reviewNumber') or (key.rsplit(':',1)[-1] if key.rsplit(':',1)[-1] in ('1','2') else None)
            fields.update(academic_module_id=module.pk if module else None, module_delivery_id=delivery.pk if delivery else None,
                          review_number=int(ordinal) if ordinal else None,
                          window_start=date.fromisoformat(requirement['windowStart']) if requirement.get('windowStart') else None,
                          window_end=date.fromisoformat(requirement['windowEnd']) if requirement.get('windowEnd') else None)
        if old:
            changed = any(getattr(old,k) != v for k,v in fields.items() if k != 'preference_revision_id')
            if changed:
                for name,value in fields.items():
                    setattr(old,name,value)
                old.save()
        else:
            model.objects.using(alias).create(requirement_id=key, **fields)
    for key,row in existing.items():
        if key not in all_keys and row.status not in PROTECTED and not row.outlook_event_id and row.status != 'superseded':
            row.status='superseded'; row.preference_revision=revision; row.save(update_fields=['status','preference_revision','updated_at'])
    calendar.occurrence_storage_version=VERSION
    # Current occurrence JSON is retired, not maintained as a second source.
    # Its earlier values remain in the immutable revision archive.
    calendar.preferences={}
    calendar.save(update_fields=['occurrence_storage_version','preferences'])
    revision.preferences=read(calendar)
    revision.summary={**revision.summary, 'occurrenceRows':describe(calendar)}
    revision.save(update_fields=['preferences','summary'])


def describe(calendar, *, loaded=None):
    return [{'id':str(r.pk), 'type':r.preference_key, 'requirementId':r.requirement_id, 'learnerId':r.learner_id,
             'programmeId':str(r.programme_id) if r.programme_id else None, 'cohortId':str(r.cohort_id) if r.cohort_id else None,
             'status':r.status, 'required':r.required, 'date':r.actual_date.isoformat() if r.actual_date else None,
             'start':r.start_at.astimezone(UK).isoformat() if r.start_at else None, 'end':r.end_at.astimezone(UK).isoformat() if r.end_at else None,
             'durationMinutes':r.duration_minutes, 'timezone':r.timezone,
             'coachingMonth':r.coaching_month.strftime('%Y-%m') if isinstance(r,MonthlyCoachingMeeting) else None,
             'moduleId':str(r.academic_module_id) if isinstance(r,ProgressReview) and r.academic_module_id else None,
             'deliveryId':str(r.module_delivery_id) if isinstance(r,ProgressReview) and r.module_delivery_id else None,
             'reviewNumber':r.review_number if isinstance(r,ProgressReview) else None,
             'windowStart':r.window_start.isoformat() if isinstance(r,ProgressReview) and r.window_start else None,
             'windowEnd':r.window_end.isoformat() if isinstance(r,ProgressReview) and r.window_end else None,
             'approvedException':r.approved_exception, 'academicStatus':r.academic_status,
             'createdAt':r.created_at.isoformat(), 'updatedAt':r.updated_at.isoformat(),
             'ownership':deepcopy(r.metadata.get('ownership')),
             'preferenceRevisionId':r.preference_revision_id, 'requiredParticipants':r.requirement_snapshot.get('participants') or ['Learner','Skills Coach'] + (['Manager'] if isinstance(r,ProgressReview) else [])}
            for r in (loaded if loaded is not None else rows(calendar))]


def archive_programme_change(calendar, revision):
    if not adopted(calendar):
        return
    for row in rows(calendar):
        if row.status in PROTECTED or row.outlook_event_id:
            continue
        row.status='superseded'
        row.metadata={**row.metadata, '_programmeChangeArchived':True}
        row.preference_revision=revision
        row.save(update_fields=['status','metadata','preference_revision','updated_at'])
    revision.summary={**revision.summary, 'occurrenceRows':describe(calendar)}
    revision.save(update_fields=['summary'])
