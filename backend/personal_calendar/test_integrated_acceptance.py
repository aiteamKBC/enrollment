"""Routed local acceptance: synthetic identities, PostgreSQL and mocked Graph.

The established academic fixture supplies scheduling inputs in RoutedTests;
this does not claim real Outlook or browser acceptance.
"""
from copy import deepcopy
from datetime import timedelta
import json
from unittest.mock import patch

from django.conf import settings
from django.db import connection
from django.test import Client, TransactionTestCase, override_settings
from login.models import LoginAccount, LoginSession
from login.sessions import COOKIE_NAME, issue_session
from programme_suitability.catalog_models import CatalogDelivery, CatalogGroup
from . import test_manager_review as fixtures, holds, manager_review as manager, reservations, occurrences
from .graph_availability import Client as GraphClient, Provider
from .models import LearningCalendar, MeetingReservation, MonthlyCoachingMeeting, ProgressReview
from .test_graph_availability import config, Transport


class SevenDayTransport(Transport):
    def __call__(self,url,**kwargs):
        response=super().__call__(url,**kwargs)
        for row in response.json().get('value',[]):
            row['workingHours']['daysOfWeek']=['monday','tuesday','wednesday','thursday','friday','saturday','sunday']
        return response


@override_settings(
    DATABASE_ROUTERS=['learner_api.routers.EnrolmentRouter'],
    PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True,
    PERSONAL_CALENDAR_OUTLOOK_HOLDS_ENABLED=True,
    PERSONAL_CALENDAR_MANAGER_REVIEW_ENABLED=True,
    MIDDLEWARE=[*settings.MIDDLEWARE, 'personal_calendar.manager_views.ManagerReviewMiddleware'],
)
class RoutedTests(TransactionTestCase):
    databases = {'default', 'enrolment'}
    person = fixtures.ManagerTests.person
    context = fixtures.ManagerTests.context
    build = fixtures.ManagerTests.build
    body = fixtures.ManagerTests.body
    _fixture_teardown = fixtures.ManagerTests._fixture_teardown
    authority = fixtures.ManagerTests.authority

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The existing isolated runner deliberately creates only calendar
        # dependencies. Add the real session model solely in its disposable DB.
        if connection.settings_dict['HOST'] != '127.0.0.1' or not connection.settings_dict['NAME'].startswith('occurrence_suite_'):
            raise RuntimeError('Disposable PostgreSQL required.')
        with connection.cursor() as cursor:
            cursor.execute('SELECT to_regclass(%s)',[connection.ops.quote_name(LoginSession._meta.db_table)])
            exists=cursor.fetchone()[0]
        if not exists:
            with connection.schema_editor() as editor:editor.create_model(LoginSession)

    def setUp(self):
        with override_settings(DATABASE_ROUTERS=[]):
            fixtures.ManagerTests.setUp(self)
        self.learner_client = self.client_for('learner', self.learner.pk, 9801)
        self.manager_client = self.client_for('employer', 9901, 9901)
        self.addCleanup(patch.stopall)
        # All Graph calls go through a synthetic transport, including token
        # acquisition. A separate runner denies every non-local socket.
        self.enterContext(patch('personal_calendar.on_demand.Provider', side_effect=lambda: Provider(GraphClient(config(), SevenDayTransport()))))

    def client_for(self, role, subject, identity):
        account, _ = LoginAccount.objects.get_or_create(pk=identity, defaults={
            'subject_id':subject, 'subject_type':role, 'role':role,
            'is_active':True, 'email':f'{identity}@example.invalid'})
        client = Client(enforce_csrf_checks=True)
        client.cookies[COOKIE_NAME] = issue_session(account)[0]
        response = client.get('/learner_api/enrollment-csrf/')
        self.assertEqual(response.status_code, 200)
        return client

    def url(self, endpoint):
        return f'/enrolment_api/programme-suitability/apprenticeship/{self.learner.pk}/{endpoint}/'

    def request(self, client, url, body=None, status=200):
        if body is None:
            response = client.get(url)
        else:
            response = client.post(url, json.dumps(body), content_type='application/json',
                HTTP_X_CSRFTOKEN=client.cookies[settings.CSRF_COOKIE_NAME].value)
        self.assertEqual(response.status_code, status, response.content[:1500])
        return response.json()

    def test_delayed_assignments_all_programmes_no_graph_or_countdown_then_dynamic_recovery(self):
        for index, code in enumerate(('PCP_L6','APM_L4','ME_L4','MM_L6')):
            with self.subTest(programme=code):
                if index:
                    with override_settings(DATABASE_ROUTERS=[]):
                        for staff in (self.coach,self.first,self.second): staff.refresh_from_db(using='default')
                        self.context(code, 5100+index)
                    self.learner_client = self.client_for('learner', self.learner.pk, 9801+index)
                self.academic['confirmedProgrammeId'] = code
                if code in ('PCP_L6','APM_L4'):
                    CatalogDelivery.objects.filter(pk__in=[d.pk for d in self.deliveries]).update(local_tutor_id=None)
                else:
                    # Marketing resolves actual membership, never a reference
                    # group's coach or the legacy programme-level label.
                    self.learner.group=self.group.name;self.learner.save(update_fields=['group'])
                    CatalogGroup.objects.filter(pk=self.group.pk).update(local_skills_coach_id=None)
                with patch('personal_calendar.on_demand.Provider', side_effect=AssertionError('Missing staff must not initialise Graph')):
                    current=self.request(self.learner_client,self.url('personal-learning-calendar'))
                    self.assertEqual(current['status'],'ready')
                    availability=self.request(self.learner_client,self.url('meeting-availability'))
                    self.assertEqual(availability['status'],'attention_required')
                    self.request(self.learner_client,self.url('meeting-reservation'),self.body(),409)
                self.assertFalse(MeetingReservation.objects.filter(learner_id=self.learner.pk).exists())
                self.assertFalse(LearningCalendar.objects.filter(learner_id=self.learner.pk).exists())
                CatalogDelivery.objects.filter(pk__in=[d.pk for d in self.deliveries]).update(local_tutor_id=self.first.uuid)
                CatalogGroup.objects.filter(pk=self.group.pk).update(local_skills_coach_id=self.coach.uuid)
                # A later assignment is read dynamically without restart or a
                # substitute identity. Invalid staff still cannot reach Graph.
                staff=self.first if code in ('PCP_L6','APM_L4') else self.coach
                staff.status='Inactive';staff.save(update_fields=['status'])
                with patch('personal_calendar.on_demand.Provider', side_effect=AssertionError('Inactive staff must not initialise Graph')):
                    self.assertEqual(self.request(self.learner_client,self.url('meeting-availability'))['status'],'attention_required')
                    self.request(self.learner_client,self.url('meeting-reservation'),self.body(),409)
                self.assertFalse(MeetingReservation.objects.filter(learner_id=self.learner.pk).exists())
                staff.status='Active';staff.save(update_fields=['status'])
                result=self.request(self.learner_client,self.url('meeting-reservation'),self.body())
                row=MeetingReservation.objects.get(pk=result['reservation']['id'])
                self.assertEqual(row.expires_at-row.created_at,timedelta(hours=48))
                self.assertEqual({o.metadata['ownership']['staffUuid'] for o in occurrences.rows(row.calendar)}, {str(staff.uuid)})
                # Prevent synthetic cross-learner staff/time collisions in the
                # following programme case; retain every occurrence as history.
                MeetingReservation.objects.filter(pk=row.pk).update(status='expired')

    def test_routed_manager_replacement_expiry_cleanup_and_rebooking(self):
        result=self.request(self.learner_client,self.url('meeting-reservation'),self.body())
        row=MeetingReservation.objects.get(pk=result['reservation']['id'])
        deadline=row.expires_at
        holds.run(client=self.graph,limit=1)
        row.refresh_from_db()
        before=list(MonthlyCoachingMeeting.objects.filter(learner_id=self.learner.pk).order_by('id').values())
        ids=list(ProgressReview.objects.filter(learner_id=self.learner.pk).order_by('id').values_list('id',flat=True))
        url=f'/learner_api/manager-meeting-review/apprenticeship/{self.learner.pk}/'
        self.assertTrue(self.request(self.manager_client,url)['required'])
        self.request(self.manager_client,url,{'action':'confirm',**self.authority(row)})
        row.refresh_from_db();self.assertEqual(row.status,'temporarily_reserved')
        with patch('personal_calendar.holds.own_availability',side_effect=lambda data,kind,learner,provider:provider):
            self.request(self.manager_client,url,{'action':'reschedule',**fixtures.ManagerTests.proposal(self,row)},202)
        # Until verification the original learner schedule is still authoritative.
        self.assertEqual(list(MonthlyCoachingMeeting.objects.filter(learner_id=self.learner.pk).order_by('id').values()),before)
        holds.run(client=self.graph,limit=3)
        row.refresh_from_db()
        self.assertEqual(row.status,'temporarily_reserved');self.assertEqual(row.expires_at,deadline)
        self.assertEqual(list(MonthlyCoachingMeeting.objects.filter(learner_id=self.learner.pk).order_by('id').values()),before)
        self.assertEqual(list(ProgressReview.objects.filter(learner_id=self.learner.pk).order_by('id').values_list('id',flat=True)),ids)
        calendar=self.request(self.learner_client,self.url('personal-learning-calendar'))
        self.assertTrue(all(v['time']=='14:00' for v in calendar['preferences'].values() if v.get('requirement',{}).get('type')=='progress'))
        with patch('django.utils.timezone.now',return_value=deadline):
            self.learner_client=self.client_for('learner',self.learner.pk,9801)
            expired=self.request(self.learner_client,self.url('meeting-reservation'))
            self.assertEqual(expired['status'],'expired')
            holds.run(client=self.graph,limit=3)
        row.refresh_from_db();self.assertEqual(row.status,'expired')
        self.assertFalse(self.graph.events)
        with patch('django.utils.timezone.now',return_value=deadline):
            replacement=self.request(self.learner_client,self.url('meeting-reservation'),self.body())
        new=MeetingReservation.objects.get(pk=replacement['reservation']['id'])
        self.assertNotEqual(new.pk,row.pk)
        self.assertEqual(new.expires_at-new.created_at,timedelta(hours=48))
        self.assertEqual(MeetingReservation.objects.filter(learner_id=self.learner.pk).count(),2)


@override_settings(
    DATABASE_ROUTERS=['learner_api.routers.EnrolmentRouter'],
    ENROLMENT_PROGRAMME_SOURCE='catalogue',
    DOCUMENT_TEMPLATES_ENABLED=False,
    PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True,
    PERSONAL_CALENDAR_OUTLOOK_HOLDS_ENABLED=True,
    PERSONAL_CALENDAR_MANAGER_REVIEW_ENABLED=True,
    MIDDLEWARE=[*settings.MIDDLEWARE, 'personal_calendar.manager_views.ManagerReviewMiddleware'],
)
class ApprovedWorkflowTests(TransactionTestCase):
    """Real academic approval/activities/issuance/signers, existing legacy renderer.

    LMS enrichment is synthetic at its read boundary; no academic approval,
    document readiness, ownership, reservation or signature gate is mocked.
    Template publication/revision coverage remains the existing 108-test evidence.
    """
    databases={'default','enrolment'}
    person=fixtures.ManagerTests.person
    body=fixtures.ManagerTests.body
    build=fixtures.ManagerTests.build
    authority=fixtures.ManagerTests.authority
    client_for=RoutedTests.client_for
    request=RoutedTests.request
    url=RoutedTests.url
    _fixture_teardown=fixtures.ManagerTests._fixture_teardown

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict['HOST']!='127.0.0.1' or not connection.settings_dict['NAME'].startswith('occurrence_suite_'):
            raise RuntimeError('Disposable PostgreSQL required.')
        from enrolment_api.models import ExtendedIlr, WizardKsbAssessment
        from learner_api.models import LearnerTrainingPlanModule,LearnerTrainingPlanWeek,LearnerTrainingPlanComponent
        for model in (LoginSession,ExtendedIlr,WizardKsbAssessment,LearnerTrainingPlanModule,LearnerTrainingPlanWeek,LearnerTrainingPlanComponent):
            with connection.cursor() as cursor:
                cursor.execute('SELECT to_regclass(%s)',[connection.ops.quote_name(model._meta.db_table)])
                exists=cursor.fetchone()[0]
            if not exists:
                with connection.schema_editor() as editor: editor.create_model(model)

    def setUp(self):
        from programme_suitability.test_approved_plan import ApprovedPlanTests
        from .test_occurrences import NOW
        from datetime import date
        from learner_api.programme_meetings import MeetingResult
        self.enterContext(patch('django.utils.timezone.now',return_value=NOW))
        self.case=ApprovedPlanTests();self.addCleanup(self.case.doCleanups)
        with override_settings(DATABASE_ROUTERS=[]):
            self.case.setUp()
            self.coach=self.person(72001,'Admin','coach')
            self.first=self.person(72002,'Tutor','tutor')
            self.second=self.person(72003,'Tutor','tutor')
            self.admin=self.person(72004,'Admin','enrolment')
        self.learner=self.case.source
        self.learner.learner_start_date=date(2027,1,15)
        self.learner.line_manager_contact_id=9901
        self.learner.save(update_fields=['learner_start_date','line_manager_contact_id'])
        # The short academic reader fixture has four-week modules, which
        # cannot contain its required month+1/month+3 PR windows. Provision a
        # genuine long synthetic delivery schedule before academic approval.
        from programme_suitability.catalog_models import CatalogModule,CatalogModuleRevision
        from programme_suitability.rpl_review import catalogue_baseline
        CatalogModule.objects.filter(programme=self.case.programme).update(weeks=20)
        CatalogModuleRevision.objects.filter(module__programme=self.case.programme).update(weeks=20)
        CatalogDelivery.objects.filter(group_id=self.case.profile.group_id).exclude(module=self.case.second).update(end_date_override=date(2027,6,20))
        CatalogDelivery.objects.filter(group_id=self.case.profile.group_id,module=self.case.second).update(start_date=date(2027,6,21),end_date_override=date(2028,1,31))
        self.case.snapshot['trainingPlan']=catalogue_baseline('apprenticeship',self.learner.pk)
        # Real fixture finalisation applies the assessor's canonical plan and
        # pins its curriculum revisions; the scheduling adapter is NOT mocked.
        with override_settings(DATABASE_ROUTERS=[]):self.case.finalise()
        self.learner.refresh_from_db()
        CatalogGroup.objects.filter(pk=self.case.profile.group_id).update(local_skills_coach_id=self.coach.uuid)
        self.academic=None
        # Synthetic LMS-only enrichment follows the existing official reader
        # fixture. Local canonical assignments and calculations remain real.
        for target,value in (
            ('learner_api.training_plan_document._employer_address','Synthetic employer'),
            ('enrolment_api.document_templates.learner_sources.employment_details',None),
            ('enrolment_api.document_templates.learner_sources.document_dates',(date(2027,1,15),date(2028,1,31),'synthetic')),
            ('enrolment_api.document_templates.learner_sources.lms_apprenticeship_end',(date(2028,6,30),'')),
            ('learner_api.training_plan_activities.confirmed_programme_meetings',MeetingResult([],'')),
            ('learner_api.training_plan_activities.get_document_week_dates',{'weeks':{},'blockers':[]}),
            ('learner_api.training_plan_activities.read_document_review_definitions',{'definitions':{},'blockers':[]}),
        ): self.enterContext(patch(target,return_value=value))
        self.graph=fixtures.fixtures.FakeGraph()
        self.enterContext(patch('personal_calendar.on_demand.Provider',side_effect=lambda:Provider(GraphClient(config(),SevenDayTransport()))))
        self.learner_client=self.client_for('learner',self.learner.pk,9801)
        self.manager_client=self.client_for('employer',9901,9901)
        self.admin_client=self.client_for('staff',self.admin.pk,self.admin.pk)
        self._seed_sessions()
        self.academic=self.build()['academic']

    def _seed_sessions(self):
        from programme_delivery_sessions.models import ProgrammeScheduleSync,DeliverySession
        from .policy import UK
        from datetime import datetime,time
        from django.utils import timezone
        ProgrammeScheduleSync.objects.create(programme=self.case.programme,last_success_at=timezone.now())
        for delivery in CatalogDelivery.objects.filter(group_id=self.case.profile.group_id):
            start=datetime.combine(delivery.start_date,time(9),tzinfo=UK)
            DeliverySession.objects.create(programme_id=delivery.module.programme_id,cohort_id=delivery.group.cohort_id,
                group_id=delivery.group_id,delivery=delivery,curriculum_revision_id=delivery.module_revision_id,
                week_id='week-one',component_id='component-one',occurrence_id=str(delivery.pk),
                delivery_date=delivery.start_date,start_at=start,end_at=start+timedelta(hours=2),title='Synthetic teaching')

    def test_approved_plan_reservation_manager_issue_reissue_and_two_signatures(self):
        self.assertEqual(self.academic['status'],'approved')
        self.assertTrue(self.build()['sessionCoverageComplete'])
        result=self.request(self.learner_client,self.url('meeting-reservation'),self.body())
        row=MeetingReservation.objects.get(pk=result['reservation']['id']);deadline=row.expires_at
        holds.run(client=self.graph,limit=1)
        url=f'/learner_api/manager-meeting-review/apprenticeship/{self.learner.pk}/'
        issue=f'/learner_api/training-plan-document/{self.learner.pk}/issue/'
        # Admin issuance cannot bypass Manager review or academic readiness.
        self.request(self.admin_client,issue,{},409)
        row.refresh_from_db()
        self.request(self.manager_client,url,{'action':'confirm',**self.authority(row)})
        first=self.request(self.admin_client,issue,{},201)['document']
        from learner_api.models import TrainingPlanDocument
        old=TrainingPlanDocument.objects.get(pk=first['id']);old_snapshot=deepcopy(old.otjh)
        row.refresh_from_db()
        with patch('personal_calendar.holds.own_availability',side_effect=lambda data,kind,learner,provider:provider):
            proposal=fixtures.ManagerTests.proposal(self,row)
            self.request(self.manager_client,url,{'action':'reschedule',**proposal},202)
        holds.run(client=self.graph,limit=3)
        row.refresh_from_db();self.assertEqual(row.status,'temporarily_reserved');self.assertEqual(row.expires_at,deadline)
        second=self.request(self.admin_client,issue,{},201)['document']
        self.assertNotEqual(first['id'],second['id'])
        old.refresh_from_db();self.assertEqual(old.otjh,old_snapshot)
        self.assertEqual(old.status,TrainingPlanDocument.STATUS_SUPERSEDED)
        self.assertNotEqual(second['otjh']['meetingReservation']['scheduleHash'],old_snapshot['meetingReservation']['scheduleHash'])
        sign=f'/learner_api/training-plan-document/{self.learner.pk}/sign/'
        body={'signature':'data:image/png;base64,c3ludGhldGlj','name':'Synthetic signer','position':'Manager'}
        self.request(self.learner_client,sign,{**body,'party':'apprentice'})
        row.refresh_from_db();self.assertEqual(row.status,'temporarily_reserved');self.assertIsNone(row.confirmed_at)
        events=deepcopy(self.graph.events)
        self.request(self.manager_client,sign,{**body,'party':'employer'})
        row.refresh_from_db();self.assertEqual(row.status,'confirmed_internally');self.assertEqual(row.expires_at,deadline)
        self.assertEqual(self.graph.events,events)
        self.assertFalse(TrainingPlanDocument.objects.get(pk=second['id']).provider_signature)
