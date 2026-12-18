"""Enrolment-local staff administration. No learner, academic or LMS writes."""
from uuid import UUID
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.migrations.recorder import MigrationRecorder
from django.db import connections
from django.utils import timezone
from learner_api.models import StaffUser
from login.identity import accesses_for_staff
from learner_api.skills_coach_eligibility import active_staff_ids, issue as coach_issue
from .catalog_models import CatalogGroup, CatalogDelivery

MIGRATION = '0032_local_staff_assignments'
INACTIVE = {'inactive','archived','disabled','deleted','suspended','unavailable'}


def ready(using='default'):
    recorder=MigrationRecorder(connections[using])
    return recorder.has_table() and recorder.migration_qs.filter(app='programme_suitability',name=MIGRATION).exists()


def directory(kind, using='default', *, identities=None):
    if kind not in ('coach','tutor'):
        raise ValidationError('Choose coach or tutor.')
    staff_rows=StaffUser.objects.using(using).only('id','uuid','username','email','position','status','access','access_extra')
    if identities is not None:
        staff_rows=list(staff_rows.filter(uuid__in=identities))
    staff_rows=list(staff_rows)
    active_ids=active_staff_ids(staff_rows,using=using)
    model,field=(CatalogGroup,'local_skills_coach_id') if kind=='coach' else (CatalogDelivery,'local_tutor_id')
    assigned=set(identities) if identities is not None else set(model.objects.using(using).exclude(**{field:None}).values_list(field,flat=True)) if ready(using) else set()
    result=[]
    for staff in staff_rows:
        eligible_role=('coach' in accesses_for_staff(staff) if kind=='coach'
                       else 'tutor' in accesses_for_staff(staff))
        if not eligible_role and staff.uuid not in assigned:
            continue
        name=(staff.username or '').strip()
        reason=(coach_issue(staff,using=using,active_ids=active_ids) if kind=='coach' else
                '' if eligible_role and name and (staff.status or '').strip().casefold() not in INACTIVE and staff.pk in active_ids
                else 'Assigned account is no longer eligible for this role' if not eligible_role
                else 'Inactive staff account' if (staff.status or '').strip().casefold() in INACTIVE
                else 'No active sign-in account' if staff.pk not in active_ids else 'Staff name unavailable')
        active=not reason
        result.append({'id':str(staff.uuid),'name':name or 'Unnamed staff member','email':staff.email or '',
            'staffId':staff.pk,'eligible':active,'issue':reason})
    return sorted(result,key=lambda r:(r['name'].casefold(),r['staffId']))


def field_for(record):
    return 'local_skills_coach' if isinstance(record,CatalogGroup) else 'local_tutor'


def unavailable(record):
    group=record if isinstance(record,CatalogGroup) else record.group
    parents=[record,group,group.cohort,group.cohort.programme]
    if isinstance(record,CatalogDelivery): parents.append(record.module)
    return any(item.archived_at or str(getattr(item,'source_status','')).casefold() in INACTIVE
               or str(getattr(item,'status','')).casefold()=='archived' for item in parents)


def describe(record, using='default'):
    kind='coach' if isinstance(record,CatalogGroup) else 'tutor'
    identity=getattr(record,field_for(record)+'_id')
    selected=next((r for r in directory(kind,using) if r['id']==str(identity)),None) if identity else None
    if identity and not selected:
        staff=StaffUser.objects.using(using).filter(uuid=identity).values('id','username','email').first()
        selected={'id':str(identity),'name':(staff or {}).get('username') or 'Unavailable staff member',
            'email':(staff or {}).get('email') or '', 'staffId':(staff or {}).get('id'),
            'eligible':False,'issue':'Assigned account is no longer eligible for this role'}
    return {'kind':kind,'recordId':str(record.pk),'selected':selected,
        'revision':record.staff_assignment_revision,'history':record.staff_assignment_history,
        'recordUnavailable':unavailable(record),'source':'local',
        'legacyStaffId':str(record.coach_id if kind=='coach' else record.tutor_id) if (record.coach_id if kind=='coach' else record.tutor_id) else None}


def assign(queryset, identity, revision, actor):
    alias=queryset.db
    if identity is not None:
        try:
            if not isinstance(identity,str): raise ValueError()
            identity=UUID(identity)
        except (TypeError,ValueError,AttributeError):
            raise ValidationError({'staff_id':'Choose an existing eligible staff account.'})
    if type(revision) is not int or revision<0:
        raise ValidationError({'revision':'Reload this assignment before saving.'})
    with transaction.atomic(using=alias):
        record=queryset.select_for_update().get()
        if unavailable(record):
            raise ValidationError({'assignment':'This record or its parent is archived or unavailable. The assignment is retained.'})
        if record.staff_assignment_revision!=revision:
            raise ValidationError({'revision':'Another administrator changed this assignment. Reload and try again.'})
        field=field_for(record)
        before=getattr(record,field+'_id')
        if before==identity:
            return describe(record,alias)
        kind='coach' if isinstance(record,CatalogGroup) else 'tutor'
        if identity and not any(r['id']==str(identity) and r['eligible'] for r in directory(kind,alias)):
            raise ValidationError({'staff_id':'Choose an active account with Coach access.' if kind=='coach' else 'Choose an active account with Tutor access.'})
        history=[*record.staff_assignment_history,{'revision':revision+1,'before':str(before) if before else None,
            'after':str(identity) if identity else None,'actor':actor,'at':timezone.now().isoformat()}]
        queryset.update(**{field+'_id':identity,'staff_assignment_revision':revision+1,'staff_assignment_history':history})
        record.refresh_from_db()
        if kind=='coach':
            from learner_api.coach_assignment_state import sync_group_change
            sync_group_change(record,actor=actor,using=alias)
        return describe(record,alias)
