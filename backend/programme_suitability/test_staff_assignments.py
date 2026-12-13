"""Real PostgreSQL FK, permissions, isolation and LMS-sync persistence checks."""
import json
from copy import deepcopy
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4
from django.conf import settings
from django.test import TestCase, RequestFactory
from django.db import connection,transaction,IntegrityError
from django.core.exceptions import ValidationError
from django.db.models.deletion import ProtectedError
from learner_api.models import StaffUser
from login.models import LoginAccount
from enrolment_api import programme_catalog as api
from personal_calendar.test_occurrences import fixture
from . import staff_assignments as staff
from .catalog_models import CatalogGroup,CatalogDelivery,CatalogProgramme


@skipUnless(getattr(settings,'PERSONAL_CALENDAR_OCCURRENCE_STORAGE',False),'Requires isolated PostgreSQL')
class StaffAssignmentTests(TestCase):
    def setUp(self):
        _,self.academic=fixture('PCP_L6')
        self.programme=CatalogProgramme.objects.get(pk=self.academic['programmeId'])
        self.programme.code='PROG-PCP-L6';self.programme.save()
        self.group=CatalogGroup.objects.first()
        self.delivery=CatalogDelivery.objects.first()
        self.admin=self.person(7101,'Same Name','Admin','coach')
        self.admin2=self.person(7102,'Same Name','Admin','enrolment')
        self.tutor=self.person(7103,'Tutor One','Tutor','tutor')
        self.extra=self.person(7104,'Tutor Extra','Tutor','curriculum',extra='tutor')

    def person(self,pk,name,position,access,extra='',active=True):
        person=StaffUser.objects.create(id=pk,username=name,email=f'{pk}@example.test',position=position,
            access=access,access_extra=extra,status='Active')
        LoginAccount.objects.create(id=pk,subject_type='staff',subject_id=pk,email=person.email,role='staff',is_active=active)
        return person

    def assign(self,record,person,revision=0):
        return staff.assign(type(record).objects.filter(pk=record.pk),str(person.uuid) if person else None,revision,'account:9000')

    def request(self,record,*,method='patch',person=None,revision=0,admin=True,program=None,data=None):
        request=getattr(RequestFactory(),method)('/',data=json.dumps(data if data is not None else {'staff_id':str(person.uuid) if person else None,'revision':revision}),content_type='application/json')
        request._dont_enforce_csrf_checks=True
        request.user=SimpleNamespace(is_authenticated=True,is_staff=True,is_superuser=admin,pk=9000)
        return api.staff_assignment(request,programme_id=(program or self.programme).pk,
            resource='groups' if isinstance(record,CatalogGroup) else 'deliveries',record_id=record.pk)

    def test_directory_uses_admin_identity_and_real_tutor_access(self):
        admins=staff.directory('coach');tutors=staff.directory('tutor')
        self.assertEqual({p['id'] for p in admins},{str(self.admin.uuid),str(self.admin2.uuid)})
        self.assertEqual({p['id'] for p in tutors},{str(self.tutor.uuid),str(self.extra.uuid)})
        self.assertNotEqual(admins[0]['staffId'],admins[1]['staffId'])
        self.assertTrue(all(p['eligible'] for p in admins+tutors))

    def test_directory_updates_names_status_and_role_without_sync(self):
        self.assign(self.delivery,self.tutor)
        self.tutor.username='Updated Tutor';self.tutor.access='coach'
        self.tutor.save(update_fields=['username','access'])
        row=next(r for r in staff.directory('tutor') if r['id']==str(self.tutor.uuid))
        self.assertEqual(row['name'],'Updated Tutor');self.assertFalse(row['eligible'])
        self.assertEqual(staff.describe(CatalogDelivery.objects.get(pk=self.delivery.pk))['selected']['id'],str(self.tutor.uuid))
        fresh=self.person(7200,'New Admin','Admin','enrolment')
        self.assertIn(str(fresh.uuid),[r['id'] for r in staff.directory('coach')])

    def test_catalogue_read_is_independent_of_assignment_service_and_local_columns(self):
        request=RequestFactory().get('/')
        request.user=SimpleNamespace(is_authenticated=True,is_staff=True,is_superuser=True,pk=9000)
        with patch.object(staff,'directory',side_effect=RuntimeError('Unavailable')):
            self.assertEqual(api.programme_detail(request,programme_id=self.programme.pk).status_code,200)
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as queries:
            response=api.programme_detail(request,programme_id=self.programme.pk)
        self.assertEqual(response.status_code,200)
        for query in queries:
            self.assertNotIn('local_skills_coach_id',query['sql'])
            self.assertNotIn('local_tutor_id',query['sql'])
            self.assertNotIn('staff_assignment_history',query['sql'])

    def test_each_group_and_programme_is_independent_and_coach_is_optional(self):
        for index,code in enumerate(('ME_L4','MM_L6','PCP_L6','APM_L4')):
            if index:
                _,academic=fixture(code,5100+index)
                group=CatalogGroup.objects.get(cohort_id=academic['homeCohort']['id'])
            else: group=self.group
            self.assertIsNone(group.local_skills_coach_id)
            self.assign(group,self.admin)
        other=CatalogGroup.objects.exclude(pk=self.group.pk).first()
        self.assign(other,self.admin2,1)
        self.group.refresh_from_db()
        self.assertEqual(self.group.local_skills_coach_id,self.admin.uuid)
        self.assertEqual(staff.describe(self.group)['selected']['name'],'Same Name')
        self.assign(self.group,None,1)
        self.group.refresh_from_db();other.refresh_from_db()
        self.assertIsNone(self.group.local_skills_coach_id)
        self.assertEqual(other.local_skills_coach_id,self.admin2.uuid)
        self.assertEqual(len(self.group.staff_assignment_history),2)

    def test_delivery_assignment_does_not_change_curriculum_or_other_delivery(self):
        other=CatalogDelivery.objects.exclude(pk=self.delivery.pk).first()
        original=(self.delivery.tutor_id,self.delivery.module_revision_id,self.delivery.revision,self.group.revision)
        self.assertEqual(self.request(self.delivery,person=self.tutor).status_code,200)
        self.assertEqual(self.request(other,person=self.tutor).status_code,200)
        self.assertEqual(self.request(self.delivery,person=self.extra,revision=1).status_code,200)
        self.delivery.refresh_from_db();other.refresh_from_db();self.group.refresh_from_db()
        self.assertEqual(self.delivery.local_tutor_id,self.extra.uuid)
        self.assertEqual(other.local_tutor_id,self.tutor.uuid)
        self.assertEqual((self.delivery.tutor_id,self.delivery.module_revision_id,self.delivery.revision,self.group.revision),original)
        self.assertEqual(self.request(self.delivery,revision=2).status_code,200)
        self.delivery.refresh_from_db();self.assertIsNone(self.delivery.local_tutor_id)

    def test_same_module_can_have_different_tutors_in_different_groups(self):
        other_group=CatalogGroup.objects.create(cohort=self.group.cohort,name='Another group')
        other=CatalogDelivery.objects.create(group=other_group,module=self.delivery.module,
            module_revision=self.delivery.module_revision,start_date=self.delivery.start_date)
        self.assign(self.delivery,self.tutor);self.assign(other,self.extra)
        self.delivery.refresh_from_db();other.refresh_from_db()
        self.assertEqual(self.delivery.module_id,other.module_id)
        self.assertNotEqual(self.delivery.local_tutor_id,other.local_tutor_id)

    def test_assignment_changes_do_not_rewrite_saved_meeting_records(self):
        from personal_calendar import service
        from personal_calendar.models import MonthlyCoachingMeeting,ProgressReview,LearningCalendar
        from personal_calendar.test_occurrences import NOW
        academic=deepcopy(self.academic)
        with patch('personal_calendar.academic.resolve',return_value=academic), \
             patch('personal_calendar.sessions.project',return_value=([],[],[],'unchanged')), \
             patch('personal_calendar.service.timezone.now',return_value=NOW):
            current=service.build('apprenticeship',5001)
            service.save('apprenticeship',5001,{'action':'save_recurring','revision':0,'contextKey':current['contextKey'],
                'recurring':{'coaching':{'key':'last:2','time':'11:00'},'progress':{'key':'2','time':'13:00'}}},'fixture')
            before=[list(model.objects.values()) for model in (MonthlyCoachingMeeting,ProgressReview,LearningCalendar)]
            self.assign(self.group,self.admin);self.assign(self.delivery,self.tutor)
            self.assertEqual(before,[list(model.objects.values()) for model in (MonthlyCoachingMeeting,ProgressReview,LearningCalendar)])
            self.assertEqual(current['academic']['coach'],academic['coach'])

    def test_backend_rejects_unauthorised_invalid_roles_ids_and_cross_programme(self):
        self.assertEqual(self.request(self.group,person=self.admin,admin=False).status_code,403)
        self.assertEqual(self.request(self.group,person=self.tutor).status_code,400)
        self.assertEqual(self.request(self.delivery,person=self.admin).status_code,400)
        self.assertEqual(self.request(self.group,data={'staff_id':str(uuid4()),'revision':0}).status_code,400)
        self.assertEqual(self.request(self.group,data={'staff_id':7101,'revision':0}).status_code,400)
        self.assertEqual(self.request(self.group,data={'staff_id':None,'revision':True}).status_code,400)
        self.assertEqual(self.request(self.group,data={'staff_id':None,'revision':0,'coach_id':str(self.admin.uuid)}).status_code,400)
        other=CatalogProgramme.objects.create(name='Other',code='OTHER',level=4,total_cost=0,epa_cost=0)
        self.assertEqual(self.request(self.group,program=other,person=self.admin).status_code,404)
        self.programme.code='PROG-ME-L4';self.programme.save()
        self.assertEqual(self.request(self.delivery,person=self.tutor).status_code,400)

    def test_inactive_or_reclassified_accounts_are_retained_and_reported(self):
        self.assign(self.group,self.admin)
        LoginAccount.objects.filter(subject_id=self.admin.pk).update(is_active=False)
        self.group.refresh_from_db()
        described=staff.describe(self.group)
        self.assertEqual(described['selected']['id'],str(self.admin.uuid))
        self.assertFalse(described['selected']['eligible'])
        other=CatalogGroup.objects.create(cohort=self.group.cohort,name='Another group')
        with self.assertRaises(ValidationError):self.assign(other,self.admin)
        self.admin.position='Tutor';self.admin.save(update_fields=['position'])
        self.assertIn('no longer eligible',staff.describe(self.group)['selected']['issue'])
        self.assign(self.group,None,1)
        self.group.refresh_from_db();self.assertEqual(len(self.group.staff_assignment_history),2)

    def test_archive_stale_revision_and_noop_preserve_history(self):
        self.assign(self.group,self.admin)
        self.assign(self.group,self.admin,1)
        self.group.refresh_from_db();self.assertEqual(len(self.group.staff_assignment_history),1)
        with self.assertRaises(ValidationError):self.assign(self.group,self.admin2,0)
        self.group.archived_at=__import__('django').utils.timezone.now();self.group.save(update_fields=['archived_at'])
        self.assertTrue(staff.describe(self.group)['recordUnavailable'])
        with self.assertRaises(ValidationError):self.assign(self.group,self.admin2,1)
        self.group.refresh_from_db();self.assertEqual(self.group.local_skills_coach_id,self.admin.uuid)

    def test_actual_uuid_foreign_keys_and_delete_protection(self):
        self.assign(self.group,self.admin)
        with self.assertRaises(ProtectedError):self.admin.delete()
        with self.assertRaises(IntegrityError),transaction.atomic():
            CatalogGroup.objects.filter(pk=self.group.pk).update(local_skills_coach_id=uuid4())
            connection.check_constraints()
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='public.programme_suitability_cataloggroup'::regclass AND contype='f'")
            self.assertTrue(any('Staff_users' in row[0] and '(uuid)' in row[0] for row in cursor.fetchall()))

    def test_stale_catalogue_and_sync_save_cannot_overwrite_local_staff(self):
        stale_group=CatalogGroup.objects.get(pk=self.group.pk)
        stale_delivery=CatalogDelivery.objects.get(pk=self.delivery.pk)
        self.assign(self.group,self.admin);self.assign(self.delivery,self.tutor)
        stale_group.name='LMS renamed group';stale_group.save()
        stale_delivery.source_revision='next-source';stale_delivery.save()
        self.group.refresh_from_db();self.delivery.refresh_from_db()
        self.assertEqual(self.group.local_skills_coach_id,self.admin.uuid)
        self.assertEqual(self.delivery.local_tutor_id,self.tutor.uuid)
        self.assertEqual(self.group.staff_assignment_revision,1)
        self.assertEqual(self.delivery.staff_assignment_revision,1)

    def test_manual_and_automatic_source_updates_preserve_local_assignments(self):
        from .test_catalog_lms import snapshot,preview,PRICING,MODULE_COUNTS
        from .catalog_lms import approve_import
        from .catalog_sync import check
        value=snapshot()
        with patch('programme_suitability.catalog_lms.preview_import',return_value=preview(value)):
            created=approve_import('a'*64,'PROG-ME-L4',pricing=PRICING,module_counts=MODULE_COUNTS,actor='fixture')
        programme=CatalogProgramme.objects.get(pk=created['programme_id'])
        group=CatalogGroup.objects.get(cohort__programme=programme)
        delivery=CatalogDelivery.objects.get(group=group)
        self.assign(group,self.admin);self.assign(delivery,self.tutor)
        for index,kind in enumerate(('manual','scheduled')):
            changed=deepcopy(value);changed['groups'][0]['name']=f'Source rename {index}';changed['fingerprint']=str(index)*64
            with patch('programme_suitability.catalog_lms.normalize_snapshot',return_value=changed), \
                 patch('programme_suitability.catalog_lms.read_catalogue_snapshot',return_value={'metrics':{},'performance_warnings':[]}), \
                 patch('programme_delivery_sessions.service.refresh_for_sync',return_value={}):
                check(programme,kind=kind,apply_safe=True)
            group.refresh_from_db();delivery.refresh_from_db();programme.refresh_from_db()
            self.assertEqual(group.local_skills_coach_id,self.admin.uuid)
            self.assertEqual(delivery.local_tutor_id,self.tutor.uuid)
            self.assertEqual(len(group.staff_assignment_history),1)
