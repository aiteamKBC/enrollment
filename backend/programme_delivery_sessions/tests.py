from copy import deepcopy
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from django.test import TestCase, SimpleTestCase, RequestFactory
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone as django_timezone
from enrollment_service.lms_catalogue_source import SOURCE_BRANCH_ID, SOURCE_PROJECT_ID
from programme_suitability.catalog_models import CatalogProgramme,CatalogCohort,CatalogGroup,CatalogModule,CatalogModuleRevision,CatalogDelivery,CatalogSourceLink
from . import projection, source, service, views
from .models import DeliverySession, ProgrammeScheduleSync


def snapshot(module='source-module', group='source-group', programme='source-programme', saved_date='2027-02-09'):
    return {'modules':[{'module_catalogue_id':module,'programme_id':programme,'cohort_id':'source-cohort','group_id':group,'title':'Module','status':'active'}],
        'weeks':[{'id':module+'-week','module_catalogue_id':module,'week_number':2,'display_order':1,'status':'active','copied_from_id':'pinned-week'}],
        'components':[{'id':module+'-component','module_catalogue_id':module,'week_id':module+'-week','type':'live_session','title':'Teaching',
            'status':'active','copied_from_id':'pinned-component','saved_date':saved_date,'saved_time':'09:00','duration_minutes':'120',
            'saved_instant':None,'saved_timezone':None,'series_id':None,'occurrence_id':None,'session_number':None,'extra_series_id':None}],
        'occurrences':[]}


PINNED={'planned_otj_hours':'138.00','weeks':[{'id':'pinned-week','week':2,'components':[
    {'id':'pinned-component','type':'live_session','source_status':'active','planned_otj_hours':'2.50'},
    {'id':'quiz','type':'quiz','planned_otj_hours':'0.50'}]}]}


def occurrence(identifier, start='2027-02-09T09:00:00+00:00', end='2027-02-09T11:00:00+00:00', **extra):
    return {'id':identifier,'live_session_id':'series','module_catalogue_id':'source-module','session_number':1,
        'scheduled_start':start,'scheduled_end':end,'timezone':'GMT Standard Time','title':'Teaching','status':'scheduled','series_status':'active',**extra}


class ProjectionTests(SimpleTestCase):
    def test_saved_lms_date_is_not_a_fabricated_occurrence_or_otj_duration(self):
        value=snapshot(); before=deepcopy((value,PINNED)); rows=projection.project(value,value['modules'][0],PINNED)
        self.assertEqual(len(rows),1); row=rows[0]
        self.assertEqual(row['delivery_date'],date(2027,2,9)); self.assertEqual(row['date_basis'],'authored')
        self.assertEqual(row['occurrence_id'],''); self.assertEqual(row['end_at'].hour,11)
        self.assertEqual(row['component_id'],'pinned-component'); self.assertEqual((value,PINNED),before)

    def test_one_component_explicit_series_retains_multiple_occurrences(self):
        value=snapshot(); value['components'][0]['series_id']='series'
        value['occurrences']=[occurrence('one'),occurrence('two',start='2027-02-16T09:00:00Z',end='2027-02-16T11:00:00Z')]
        rows=projection.project(value,value['modules'][0],PINNED)
        self.assertEqual([r['occurrence_id'] for r in rows],['one','two'])
        self.assertTrue(all(r['date_basis']=='occurrence' for r in rows))
        self.assertEqual(rows[1]['authored_delivery_date'],date(2027,2,9))

    def test_explicit_occurrence_is_exact_after_reschedule(self):
        value=snapshot(); value['components'][0].update(series_id='series',occurrence_id='moved')
        value['occurrences']=[occurrence('other'),occurrence('moved',start='2027-02-12T09:00:00Z')]
        rows=projection.project(value,value['modules'][0],PINNED)
        linked=next(r for r in rows if r['component_id'])
        self.assertEqual(linked['delivery_date'],date(2027,2,12)); self.assertEqual(linked['occurrence_id'],'moved')
        self.assertEqual(next(r for r in rows if r['occurrence_id']=='other')['match_basis'],'unlinked')

    def test_ambiguous_date_never_binds_an_arbitrary_occurrence(self):
        value=snapshot(); value['occurrences']=[occurrence('one'),occurrence('two')]
        rows=projection.project(value,value['modules'][0],PINNED)
        self.assertEqual(rows[0]['date_basis'],'authored'); self.assertEqual(rows[0]['match_basis'],'ambiguous_occurrence_date')
        self.assertEqual(len([r for r in rows if r['match_basis']=='unlinked']),2)

    def test_cross_module_explicit_link_cannot_be_used(self):
        value=snapshot(); value['components'][0]['occurrence_id']='wrong'
        value['occurrences']=[occurrence('wrong',module_catalogue_id='another-module')]
        row=projection.project(value,value['modules'][0],PINNED)[0]
        self.assertEqual(row['date_basis'],'authored'); self.assertEqual(row['match_basis'],'occurrence_link_unavailable')

    def test_declared_shared_series_parent_is_allowed_without_borrowing_an_unrelated_module(self):
        value=snapshot(); value['modules'][0]['teams_shared_source_module_id']='shared-parent'
        value['modules'].append({**value['modules'][0],'module_catalogue_id':'shared-parent','group_id':'shared-group'})
        value['components'][0].update(series_id='series',occurrence_id='shared-occurrence')
        value['occurrences']=[occurrence('shared-occurrence',module_catalogue_id='shared-parent')]
        row=projection.project(value,value['modules'][0],PINNED)[0]
        self.assertEqual(row['date_basis'],'occurrence'); self.assertEqual(row['source_module_id'],'source-module')
        self.assertEqual(row['match_basis'],'shared_explicit_occurrence')

    def test_same_day_multiple_occurrences_and_missing_times_remain_separate(self):
        value=snapshot(); value['components'][0]['series_id']='series'
        value['occurrences']=[occurrence('one'),occurrence('two',start='2027-02-09T13:00:00Z',end=None)]
        rows=projection.project(value,value['modules'][0],PINNED)
        self.assertEqual(len(rows),2); self.assertIsNone(rows[1]['end_at'])

    def test_uk_midnight_and_dst_are_instant_based(self):
        value=snapshot(); value['components'][0]['series_id']='series'
        value['occurrences']=[occurrence('summer',start='2027-06-01T23:30:00Z',end='2027-06-02T01:00:00Z')]
        self.assertEqual(projection.project(value,value['modules'][0],PINNED)[0]['delivery_date'],date(2027,6,2))

    def test_missing_date_or_clock_is_unavailable_not_inferred_from_week_number(self):
        value=snapshot(); value['components'][0].update(saved_date=None,saved_time=None,duration_minutes=None)
        row=projection.project(value,value['modules'][0],PINNED)[0]
        self.assertIsNone(row['delivery_date']); self.assertIsNone(row['start_at']); self.assertIsNone(row['end_at'])
        self.assertEqual(row['date_basis'],'unavailable')

    def test_unknown_copied_component_never_uses_week_number_to_change_a_pin(self):
        value=snapshot(); value['components'][0]['copied_from_id']='unknown'
        row=projection.project(value,value['modules'][0],PINNED)[0]
        self.assertEqual(row['component_id'],''); self.assertEqual(row['match_basis'],'pinned_component_unavailable')

    def test_inactive_component_is_not_treated_as_teaching(self):
        value=snapshot(); value['components'][0]['status']='deleted'
        self.assertEqual(projection.project(value,value['modules'][0],PINNED),[])

    def test_additional_meeting_scope_does_not_borrow_a_primary_occurrence(self):
        value=snapshot(); value['components'][0].update(meeting_scope='additional',series_id='primary',occurrence_id='primary-occ',extra_series_id='extra')
        value['occurrences']=[occurrence('primary-occ',live_session_id='primary'),occurrence('extra-occ',live_session_id='extra')]
        rows=projection.project(value,value['modules'][0],PINNED)
        self.assertEqual(next(r for r in rows if r['component_id'])['occurrence_id'],'extra-occ')
        value['components'][0]['extra_series_id']=''
        rows=projection.project(value,value['modules'][0],PINNED)
        self.assertEqual(next(r for r in rows if r['component_id'])['date_basis'],'authored')


class SourceTests(SimpleTestCase):
    def connection(self, allowed=True):
        conn=MagicMock(); cursor=conn.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value={'read_only':'on','reader_role':'enrolment_modules_reader'}
        metadata=[{'table_name':t,'column_name':c,'readable':allowed} for t,columns in source.REQUIRED.items() for c in columns]
        value=snapshot(); cursor.fetchall.side_effect=[metadata,value['modules'],value['weeks'],value['components'],value['occurrences']]
        return conn,cursor

    def test_permissions_checked_before_any_data_read_and_transaction_is_read_only(self):
        conn,cursor=self.connection()
        with patch('programme_delivery_sessions.source.connect',return_value=conn): data=source.read('source-programme')
        self.assertTrue(conn.read_only); self.assertEqual(data['components'][0]['saved_date'],'2027-02-09')
        self.assertEqual(cursor.execute.call_count,6)
        self.assertTrue(all(c.args[0].lstrip().startswith('SELECT') for c in cursor.execute.call_args_list))
        conn.rollback.assert_called_once(); conn.close.assert_called_once(); conn.commit.assert_not_called()

    def test_denied_select_reports_exact_tables_and_reads_no_data(self):
        conn,cursor=self.connection(False)
        with patch('programme_delivery_sessions.source.connect',return_value=conn), self.assertRaises(source.SourceUnavailable) as error:
            source.read('source-programme')
        self.assertEqual(error.exception.code,'schedule_select_denied')
        self.assertIn('curriculum.live_sessions',error.exception.missing); self.assertEqual(cursor.execute.call_count,2)

    def test_wrong_branch_never_opens_connection(self):
        with patch('programme_delivery_sessions.source.catalogue._source_identity_is_exact',return_value=False), patch('programme_delivery_sessions.source.reader._connect_safely') as connect:
            with self.assertRaises(source.SourceUnavailable): source.connect()
        connect.assert_not_called()


class StorageTests(TestCase):
    def setUp(self):
        self.programme=CatalogProgramme.objects.create(name='Test programme',code='TEST',level=4,total_cost=6000,epa_cost=500,source_system='lms',external_id='source-programme')
        CatalogSourceLink.objects.create(source_system='lms',source_project_id=SOURCE_PROJECT_ID,source_branch_id=SOURCE_BRANCH_ID,
            source_entity_type='programme',source_entity_id='source-programme',local_entity_type='programme',local_record_id=self.programme.pk,
            accepted_fingerprint='a'*64,last_synced_at=django_timezone.now())
        self.cohort=CatalogCohort.objects.create(programme=self.programme,name='Cohort',start_date='2027-02-01',training_end_date='2028-01-31',external_id='source-cohort')
        self.group=CatalogGroup.objects.create(cohort=self.cohort,name='Group 1',external_id='source-group')
        self.module=CatalogModule.objects.create(programme=self.programme,name='Test module',weeks=20,external_id='source-module')
        self.revision=CatalogModuleRevision.objects.create(module=self.module,number=1,name=self.module.name,weeks=20,ksbs=[],weekly_topics=[],source_curriculum=deepcopy(PINNED))
        self.delivery=CatalogDelivery.objects.create(group=self.group,module=self.module,module_revision=self.revision,start_date='2027-02-01')

    def sync(self,value=None):
        with patch('programme_delivery_sessions.service.read',return_value=value or snapshot()): return service.sync(self.programme)

    def test_sync_is_idempotent_and_changes_only_own_storage(self):
        protected=tuple(list(model.objects.values()) for model in (CatalogProgramme,CatalogCohort,CatalogGroup,CatalogModule,CatalogDelivery,CatalogModuleRevision))
        self.sync(); identity=DeliverySession.objects.get().pk; self.sync()
        self.assertEqual(DeliverySession.objects.count(),1); self.assertEqual(DeliverySession.objects.get().pk,identity)
        self.assertEqual(protected,tuple(list(model.objects.values()) for model in (CatalogProgramme,CatalogCohort,CatalogGroup,CatalogModule,CatalogDelivery,CatalogModuleRevision)))
        with CaptureQueriesContext(connection) as queries: response=service.get_schedule(self.delivery)
        self.assertTrue(all(q['sql'].lstrip().upper().startswith('SELECT') for q in queries))
        self.assertEqual(response['records'][0]['component_id'],'pinned-component')

    def test_same_revision_in_two_groups_keeps_distinct_delivery_dates(self):
        second_group=CatalogGroup.objects.create(cohort=self.cohort,name='Group 2',external_id='group-two')
        second=CatalogDelivery.objects.create(group=second_group,module=self.module,module_revision=self.revision,start_date='2027-02-02',external_id='module-two')
        value=snapshot(); other=snapshot(module='module-two',group='group-two',saved_date='2027-02-10')
        for key in value: value[key].extend(other[key])
        self.sync(value)
        self.assertEqual(service.get_schedule(self.delivery)['records'][0]['delivery_date'],date(2027,2,9))
        self.assertEqual(service.get_schedule(second)['records'][0]['delivery_date'],date(2027,2,10))
        self.assertEqual(DeliverySession.objects.count(),2)

    def test_resynchronisation_updates_rescheduled_dates_and_removes_only_obsolete_own_rows(self):
        value=snapshot(); value['components'][0]['series_id']='series'; value['occurrences']=[occurrence('one'),occurrence('two')]
        self.sync(value); self.assertEqual(DeliverySession.objects.count(),2)
        value['occurrences']=[occurrence('one',start='2027-02-12T09:00:00Z')]
        self.sync(value); self.assertEqual(DeliverySession.objects.count(),1)
        self.assertEqual(DeliverySession.objects.get().delivery_date,date(2027,2,12))

    def test_previous_pinned_revision_mirror_is_preserved(self):
        self.sync(); new=CatalogModuleRevision.objects.create(module=self.module,number=2,name=self.module.name,weeks=20,ksbs=[],weekly_topics=[],source_curriculum=deepcopy(PINNED))
        self.delivery.module_revision=new; self.delivery.save()
        self.sync(); self.assertEqual(DeliverySession.objects.count(),2)
        self.assertEqual(len(service.get_schedule(self.delivery)['records']),1)

    def test_failed_lms_read_keeps_previous_successful_dates(self):
        self.sync()
        with patch('programme_delivery_sessions.service.read',side_effect=source.SourceUnavailable('schedule_select_denied',['curriculum.live_sessions'])):
            result=service.refresh_for_sync(self.programme)
        self.assertEqual(result['state'],'unavailable'); self.assertEqual(DeliverySession.objects.count(),1)
        self.assertEqual(service.get_schedule(self.delivery)['error_code'],'schedule_select_denied')

    def test_older_concurrent_read_cannot_overwrite_a_newer_saved_schedule(self):
        from datetime import timedelta
        self.sync()
        def newer(_):
            ProgrammeScheduleSync.objects.filter(programme=self.programme).update(last_success_at=django_timezone.now()+timedelta(seconds=1))
            return snapshot(saved_date='2027-02-12')
        with patch('programme_delivery_sessions.service.read',side_effect=newer), self.assertRaisesRegex(source.SourceUnavailable,'newer_sync_already_saved'):
            service.sync(self.programme)
        self.assertEqual(DeliverySession.objects.get().delivery_date,date(2027,2,9))

    def test_wrong_group_source_cannot_leak_dates_to_delivery(self):
        self.sync(snapshot(group='another-group'))
        self.assertEqual(service.get_schedule(self.delivery)['records'],[])

    def test_source_change_during_read_is_rejected(self):
        def read(_):
            CatalogDelivery.objects.filter(pk=self.delivery.pk).update(module_revision=CatalogModuleRevision.objects.create(module=self.module,number=2,name='Changed',weeks=20,ksbs=[],weekly_topics=[],source_curriculum=PINNED))
            return snapshot()
        with patch('programme_delivery_sessions.service.read',side_effect=read), self.assertRaisesRegex(source.SourceUnavailable,'changed_during_sync'):
            service.sync(self.programme)
        self.assertEqual(DeliverySession.objects.count(),0)

    def test_sync_now_refreshes_own_schedule_and_still_requires_curriculum_approval(self):
        from programme_suitability.catalog_sync import check
        comparison={'changes':[],'performance_warnings':[],'unchanged_count':1,'preview_fingerprint':'a'*64}
        with patch('programme_suitability.catalog_sync.check_updates',return_value=comparison),patch('programme_delivery_sessions.service.read',return_value=snapshot()):
            response=check(self.programme)
        self.assertEqual(response['session_scheduling']['state'],'ready')
        self.assertEqual(DeliverySession.objects.count(),1); self.revision.refresh_from_db(); self.assertEqual(self.revision.source_curriculum,PINNED)

    def test_endpoint_is_staff_only_and_cross_programme_delivery_is_hidden(self):
        factory=RequestFactory(); request=factory.get('/')
        request.login_account=SimpleNamespace(role='learner',subject_id=1,subject_type='learner',is_active=True)
        self.assertIn(views.delivery_schedule(request,programme_id=self.programme.pk,delivery_id=self.delivery.pk).status_code,(403,404))
        request.login_account=SimpleNamespace(role='admin',subject_id=1,subject_type='staff',is_active=True)
        with patch('enrolment_api.auth._accesses_of',return_value={'enrolment'}):
            self.assertEqual(views.delivery_schedule(request,programme_id=self.programme.pk,delivery_id=self.delivery.pk).status_code,200)
            self.assertEqual(views.delivery_schedule(request,programme_id='00000000-0000-0000-0000-000000000000',delivery_id=self.delivery.pk).status_code,404)
