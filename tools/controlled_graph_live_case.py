"""One explicit controlled acceptance case; never discovered by product tests."""
from copy import deepcopy
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from hashlib import sha256
import json
import os

from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext

from personal_calendar.test_integrated_acceptance import ApprovedWorkflowTests
from personal_calendar import holds,reservations,manager_review,invitations
from personal_calendar.models import MeetingReservation,MonthlyCoachingMeeting,ProgressReview
from controlled_graph_guard import require,ORGANIZER,LEARNER,MANAGER
from controlled_live_probe import FOLDER,connection as graph_connection
from controlled_graph_bridge import ProductBridge,ScheduleClient


@override_settings(PERSONAL_CALENDAR_OUTLOOK_WRITES_ENABLED=True,
    PERSONAL_CALENDAR_OUTLOOK_FINALISATION_ENABLED=True,PERSONAL_CALENDAR_OUTLOOK_INVITATIONS_ENABLED=True)
class ControlledAcceptance(ApprovedWorkflowTests):
    def setUp(self):
        from programme_suitability.test_approved_plan import ApprovedPlanTests
        from programme_suitability.catalog_models import CatalogModule,CatalogModuleRevision,CatalogDelivery,CatalogGroup
        from programme_suitability.rpl_review import catalogue_baseline
        from learner_api.models import OrganisationContact
        from learner_api.programme_meetings import MeetingResult
        # All dates/identities are synthetic, established BEFORE the actual
        # academic approval writer. No academic reader or approval is overridden.
        self.case=ApprovedPlanTests();self.addCleanup(self.case.doCleanups)
        with override_settings(DATABASE_ROUTERS=[]):
            self.case.setUp()
            self.coach=self.person(72001,'Admin','coach')
            self.admin=self.person(72004,'Admin','enrolment')
        self.learner=self.case.source
        self.learner.learner_start_date=date(2026,1,1)
        self.learner.line_manager_contact_id=9901
        self.learner.email=LEARNER
        self.learner.save(update_fields=['learner_start_date','line_manager_contact_id','email'])
        self.coach.email=ORGANIZER;self.coach.save(update_fields=['email'])
        cohort=self.case.cohort;cohort.start_date=date(2026,1,1);cohort.training_end_date=date(2026,12,31)
        cohort.save(update_fields=['start_date','training_end_date'])
        CatalogModule.objects.filter(programme=self.case.programme).update(weeks=20)
        CatalogModuleRevision.objects.filter(module__programme=self.case.programme).update(weeks=20)
        CatalogDelivery.objects.filter(group__cohort=cohort).exclude(module=self.case.second).update(
            start_date=date(2026,1,1),end_date_override=date(2026,8,31))
        CatalogDelivery.objects.filter(group__cohort=cohort,module=self.case.second).update(
            start_date=date(2026,9,1),end_date_override=date(2026,12,31))
        self.case.context['practicalStartDate']='2026-01-01'
        self.case.snapshot['trainingPlan']=catalogue_baseline('apprenticeship',self.learner.pk)
        with override_settings(DATABASE_ROUTERS=[]):self.case.finalise()
        self.learner.refresh_from_db()
        CatalogGroup.objects.filter(pk=self.case.profile.group_id).update(local_skills_coach_id=self.coach.uuid)
        with connection.cursor() as cursor:
            cursor.execute('SELECT to_regclass(%s)',[connection.ops.quote_name(OrganisationContact._meta.db_table)])
            exists=cursor.fetchone()[0]
        if not exists:
            with connection.schema_editor() as editor:editor.create_model(OrganisationContact)
        OrganisationContact.objects.create(pk=9901,contact_name='Synthetic approved test manager',contact_email=MANAGER)
        for target,value in (
            ('learner_api.training_plan_document._employer_address','Synthetic employer'),
            ('enrolment_api.document_templates.learner_sources.employment_details',None),
            ('enrolment_api.document_templates.learner_sources.document_dates',(date(2026,1,1),date(2026,12,31),'synthetic')),
            ('enrolment_api.document_templates.learner_sources.lms_apprenticeship_end',(date(2027,6,30),'')),
            ('learner_api.training_plan_activities.confirmed_programme_meetings',MeetingResult([],'')),
            ('learner_api.training_plan_activities.get_document_week_dates',{'weeks':{},'blockers':[]}),
            ('learner_api.training_plan_activities.read_document_review_definitions',{'definitions':{},'blockers':[]}),
        ):self.enterContext(patch(target,return_value=value))
        self.learner_client=self.client_for('learner',self.learner.pk,9801)
        self.manager_client=self.client_for('employer',9901,9901)
        self.admin_client=self.client_for('staff',self.admin.pk,self.admin.pk)
        self._seed_sessions()
        self.report={'status':'preparing_isolated_fixture','database':connection.settings_dict['NAME'],
            'scope':'potentially organization-wide; restricted by test guard only','checks':{},'created':0,'deleted':0}

    def save_report(self):
        FOLDER.mkdir(parents=True,exist_ok=True)
        name='integrated-offline.json' if os.environ.get('CONTROLLED_GRAPH_OFFLINE')=='1' else 'integrated.json'
        if os.environ.get('CONTROLLED_GRAPH_FRESH')=='approved':
            if not hasattr(self,'_fresh_report_name'):
                self._fresh_report_name='integrated-fresh-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')+'.json'
            name=self._fresh_report_name
        (FOLDER/name).write_text(json.dumps(self.report,indent=2,default=str),encoding='utf-8')

    def capture_worker_state(self):
        """Persist sanitized operation state AND independent ORM URL readback."""
        if hasattr(self,'bridge'):self.report['ownedResponseFixtures']=deepcopy(self.bridge.response_fixtures)
        row=MeetingReservation.objects.filter(learner_id=self.learner.pk).order_by('-created_at').first()
        if row is None:return
        from personal_calendar import finalisation
        self.report['reservationState']={'status':row.status,'expiresAt':row.expires_at.isoformat(),
            'holdState':row.hold_state}
        self.report['finalisationDiagnostic']=finalisation.diagnostic(row)
        self.report['invitationDiagnostic']=invitations.diagnostic(row)
        self.report['operationDiagnostics']=[{key:op[key] for key in (
            'identity','stage','error','attempts','nextAttemptAt','finalisedAt','attendeesSyncedAt',
            'lastAttempt','lastFailure') if key in op}
            | {'retired':bool(op.get('retired')),'hasOperationTeamsUrl':bool(op.get('teamsUrl'))}
            for op in row.hold_operations]
        operations={op['occurrenceId']:op for op in row.hold_operations if not op.get('retired')}
        values=[]
        for model in (MonthlyCoachingMeeting,ProgressReview):
            for item in model.objects.filter(calendar_id=row.calendar_id,learner_id=self.learner.pk).values(
                    'id','teams_url','sync_status','booking_status','outlook_event_id'):
                stored=item['teams_url'] or '';operation=operations.get(str(item['id']),{})
                values.append({'occurrenceId':str(item['id']),'type':'MCM' if model==MonthlyCoachingMeeting else 'PR',
                    'syncStatus':item['sync_status'],'bookingStatus':item['booking_status'],
                    'hasOutlookIdentity':bool(item['outlook_event_id']),'hasDatabaseTeamsUrl':bool(stored),
                    'databaseTeamsUrlHash':sha256(stored.encode()).hexdigest() if stored else None,
                    'databaseUrlMatchesOperation':bool(stored) and stored==operation.get('teamsUrl')})
        self.report['persistedMeetings']=values;self.save_report()

    def test_controlled_live(self):
        current=self.build()
        self.academic=current['academic']
        self.assertEqual(current['academic']['status'],'approved')
        self.assertTrue(current['sessionCoverageComplete'])
        self.assertEqual(sorted(v['type'] for v in current['requirements']),['coaching','progress'])
        self.assertFalse(current['academic']['issues'])
        self.report['requirements']=[{'type':v['type'],'dates':v['dates']} for v in current['requirements']]
        self.report['checks']['actualAcademicApproval']=True
        self.report['checks']['budgetFeasibleWithoutRuleChanges']=True
        self.report['status']='isolated_fixture_prepared';self.save_report()
        if os.environ.get('CONTROLLED_GRAPH_EXECUTE')!='approved' and os.environ.get('CONTROLLED_GRAPH_OFFLINE')!='1':return
        from personal_calendar.graph_availability import Provider
        def confirmed(operation):
            for row in MeetingReservation.objects.filter(learner_id=self.learner.pk).only('status','hold_operations'):
                if any(op['identity']==operation for op in row.hold_operations):return row.status
        if os.environ.get('CONTROLLED_GRAPH_OFFLINE')=='1':
            from controlled_graph_fake_http import transport as offline_transport
            transport=offline_transport(confirmed)
        else:transport=graph_connection(confirmed,stop_on_error=True)
        if os.environ.get('CONTROLLED_GRAPH_OFFLINE')!='1':
            ledger=transport.guard.snapshot()
            if os.environ.get('CONTROLLED_GRAPH_FRESH')=='approved':
                require(ledger['runUuid']=='7533cb2b-c0d3-421f-b80a-7bbd1629ac28','Wrong original run.')
                archive=FOLDER/('ledger-before-fresh-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')+'.json')
                require(not archive.exists(),'Never overwrite ledger history.')
                archive.write_bytes(transport.guard.path.read_bytes())
                self.historical_operations=deepcopy(ledger['operations'])
                if os.environ.get('CONTROLLED_GRAPH_MANUAL')=='approved':
                    retry=transport.guard.authorize_corrected_etag_acceptance(
                        'User explicit complete three-participant acceptance, 12 December 2026; '
                        'two new attempts, eleven cumulative after verified ETag correction; one new MCM and one new PR invited; '
                        'retain successful events for manual inspection, original uncertainty preserved')
                elif os.environ.get('CONTROLLED_GRAPH_COMPLETE')=='approved':
                    retry=transport.guard.authorize_completion_retry(
                        'User explicit approval after focused response-identity correction, 12 December 2026; '
                        'three new attempts, seven cumulative, maximum two invited meetings across all runs; '
                        'retain original uncertainty without cleanup certification')
                else:
                    retry=transport.guard.authorize_fresh_retry(
                        'User explicit acceptance of residual uncertainty and fresh run, 12 December 2026; '
                        'three additional attempts, five cumulative, maximum two invited meetings')
                self.retry_uuid=retry['uuid'];self.report['freshRunUuid']=self.retry_uuid
                self.attempt_baseline=retry['startingAttempts']
                self.report['priorUncertaintyAcceptedNotResolved']=True
                self.report['priorLedgerArchive']=archive.name
            else:
                require(not ledger['cleanup'] and not ledger['events'] and ledger['createAttempts']==0,
                    'This run already has writes or cleanup state; reconcile it rather than starting another fixture.')
        bridge=ProductBridge(transport)
        self.bridge=bridge
        self.transport=transport
        self.enterContext(patch('personal_calendar.on_demand.Provider',side_effect=lambda:Provider(ScheduleClient(transport))))
        self.enterContext(patch('personal_calendar.holds.HoldClient',side_effect=lambda **kwargs:bridge))
        # Complete preflight fixture/authority and wire guard exist before writes.
        try:
            from django.db import connections
            with CaptureQueriesContext(connection) as queries,CaptureQueriesContext(connections['enrolment']) as routed:
                self.execute(bridge,transport)
            self.report['sqlQueries']={'default':len(queries),'enrolment':len(routed),'total':len(queries)+len(routed)}
            self.report['status']='awaiting_manual_participant_verification' if os.environ.get('CONTROLLED_GRAPH_MANUAL')=='approved' else 'live_workflow_verified'
        except Exception as exc:
            self.report['status']='stopped';self.report['errorType']=type(exc).__name__
            raise
        finally:
            if 'queries' in locals() and 'routed' in locals():
                self.report['sqlQueries']={'default':len(queries),'enrolment':len(routed),'total':len(queries)+len(routed)}
            try:
                self.capture_worker_state()
                if os.environ.get('CONTROLLED_GRAPH_MANUAL')=='approved':self.preserve_database()
            finally:
                if self.report['status']!='awaiting_manual_participant_verification':self.cleanup(transport)
            self.report['counts']=transport.counts
            self.report['oauthRequests']=transport.client.metrics['tokenRequests']
            ledger_events=transport.guard.snapshot()['events']
            if hasattr(self,'retry_uuid'):
                active_ids={key for key,op in transport.guard.snapshot()['operations'].items() if op.get('retryUuid')==self.retry_uuid}
                ledger_events={key:event for key,event in ledger_events.items() if event['operation'] in active_ids}
            self.report['created']=len(ledger_events)
            self.report['creationAttempts']=transport.guard.snapshot()['createAttempts']
            self.report['guardRunUuid']=transport.guard.snapshot()['runUuid']
            self.report['diagnostics']=transport.diagnostics.name
            if hasattr(self,'retry_uuid'):
                self.report['historicalOperationsUnchanged']=all(transport.guard.snapshot()['operations'][key]==value
                    for key,value in self.historical_operations.items())
                self.report['additionalCreationAttempts']=transport.guard.snapshot()['createAttempts']-self.attempt_baseline
                self.report['cumulativeLimit']=transport.guard.snapshot()['activeRetry']['cumulativeLimit']
            self.save_report()

    def fresh_plan(self,transport):
        from personal_calendar import on_demand
        from personal_calendar.graph_availability import Provider
        current=self.build();actor='controlled-fresh-plan'
        observation=on_demand.fetch(current,'apprenticeship',self.learner.pk,actor,
            provider=Provider(ScheduleClient(transport)))
        require(observation['status']=='ready','Fresh staff availability could not be verified.')
        available=on_demand.restore(observation['token'],current,'apprenticeship',self.learner.pk,actor)
        by_type={r['type']:r for r in current['requirements']}
        def choices(kind):
            return [(day,slot['time']) for day,slots in available[by_type[kind]['id']].items() for slot in slots]
        mcms=sorted((v for v in choices('coaching') if v[0]!='2026-12-28'),
            key=lambda v:(v[0]!='2026-12-29',v))
        prs=sorted(v for v in choices('progress') if not (v[0]=='2026-12-14' and '12:30'<=v[1]<'14:00'))
        require(bool(mcms),'No fresh eligible MCM interval different from the historical attempt.')
        if os.environ.get('CONTROLLED_GRAPH_MANUAL')=='approved':
            require(bool(prs),'No eligible PR interval.')
            mcm,initial=mcms[0],prs[0]
            self.report['selectedIntervals']={'MCM':mcm,'PR':initial}
            self.report['workingHoursAndAvailabilityVerifiedAt']=observation['checkedAt'];self.save_report()
            return {'coaching':{'key':str(int(mcm[0][-2:])),'time':mcm[1],'exceptions':{}},
                'progress':{'key':str(date.fromisoformat(initial[0]).weekday()),'time':initial[1],'exceptions':{}}},None
        pair=next(((a,b) for a in prs for b in prs if a[0]==b[0]
            and datetime.fromisoformat(b[0]+'T'+b[1])-datetime.fromisoformat(a[0]+'T'+a[1])>=timedelta(minutes=50)),None)
        require(pair is not None,'No two distinct available PR intervals in the unchanged window.')
        mcm=mcms[0];initial,replacement=pair
        self.report['selectedIntervals']={'MCM':mcm,'PR':initial,'replacementPR':replacement}
        self.report['workingHoursAndAvailabilityVerifiedAt']=observation['checkedAt'];self.save_report()
        return {'coaching':{'key':str(int(mcm[0][-2:])),'time':mcm[1],'exceptions':{}},
            'progress':{'key':str(date.fromisoformat(initial[0]).weekday()),'time':initial[1],'exceptions':{}}},replacement[1]

    def execute(self,bridge,transport):
        body=self.body()
        # Ordinary existing Marketing recurrence inputs, with no policy edits.
        body['recurring']['coaching'].update(key='28',time='11:00')
        body['recurring']['progress'].update(key='0',time='13:00')
        replacement_time='14:00'
        if hasattr(self,'retry_uuid'):body['recurring'],replacement_time=self.fresh_plan(transport)
        result=self.request(self.learner_client,self.url('meeting-reservation'),body)
        row=MeetingReservation.objects.get(pk=result['reservation']['id']);deadline=row.expires_at
        self.assertEqual(deadline-row.created_at,timedelta(hours=48))
        holds.run(client=bridge,limit=1);row.refresh_from_db()
        self.assertEqual(row.hold_state,'ready')
        self.report['checks']['realTemporaryHolds']=True
        self.save_report()
        original={op['occurrenceId']:op['eventId'] for op in row.hold_operations}
        mcm=list(MonthlyCoachingMeeting.objects.filter(learner_id=self.learner.pk).values())
        url=f'/learner_api/manager-meeting-review/apprenticeship/{self.learner.pk}/'
        self.request(self.manager_client,url,{'action':'confirm',**self.authority(row)})
        row.refresh_from_db();self.assertEqual(row.status,'temporarily_reserved')
        if os.environ.get('CONTROLLED_GRAPH_MANUAL')!='approved':
            proposal={**self.authority(row),'requestId':str(uuid4()),
                'recurring':{'progress':{'key':body['recurring']['progress']['key'],'time':replacement_time,'exceptions':{}}}}
            self.request(self.manager_client,url,{'action':'reschedule',**proposal},202)
            holds.run(client=bridge,limit=3);row.refresh_from_db()
            self.assertEqual(row.status,'temporarily_reserved');self.assertEqual(row.expires_at,deadline)
            self.assertEqual(list(MonthlyCoachingMeeting.objects.filter(learner_id=self.learner.pk).values()),mcm)
        self.assertTrue(manager_review.confirmed(row,9901))
        if os.environ.get('CONTROLLED_GRAPH_MANUAL')!='approved':self.report['checks']['managerReplacementAndUnaffectedMcm']=True
        self.report['checks']['originalDeadlinePreserved']=True
        self.save_report()
        issue=f'/learner_api/training-plan-document/{self.learner.pk}/issue/'
        issued=self.request(self.admin_client,issue,{},201)['document']
        sign=f'/learner_api/training-plan-document/{self.learner.pk}/sign/'
        signature={'signature':'data:image/png;base64,c3ludGhldGlj','name':'Synthetic signer','position':'Manager'}
        self.request(self.learner_client,sign,{**signature,'party':'apprentice'})
        row.refresh_from_db();self.assertEqual(row.status,'temporarily_reserved')
        if os.environ.get('CONTROLLED_GRAPH_MANUAL')=='approved':
            active=transport.guard.snapshot().get('activeRetry')
            self.assertFalse(active['invitationEvents'] if active and active['cumulativeLimit'] in (9,11) else transport.guard.snapshot()['invitationEvents'])
        else:self.assertFalse(transport.guard.snapshot()['invitationEvents'])
        self.report['checks']['oneSignatureRemainsTemporary']=True
        self.request(self.manager_client,sign,{**signature,'party':'employer'})
        row.refresh_from_db();self.assertEqual(row.status,'confirmed_internally')
        self.assertEqual(row.expires_at,deadline)
        self.report['checks']['twoTrustedSignaturesInternallyConfirmed']=True
        # Bounded local synchronous worker calls; never activate a scheduler.
        for _ in range(4):
            holds.run(client=bridge,limit=1);row.refresh_from_db()
            self.capture_worker_state()
            if invitations.diagnostic(row)['state']=='attendees_synced':break
            if invitations.diagnostic(row)['state']=='attention_required':break
        self.assertEqual(invitations.diagnostic(row)['state'],'attendees_synced')
        meetings=invitations.confirmed_meetings(self.learner.pk)
        self.assertEqual(len(meetings),2)
        for item in meetings:self.assertTrue(item['teams_url'].startswith('https://'))
        self.report['checks']['actualTeamsUrlsPersisted']=True
        self.report['checks']['nativeAttendeeSynchronization']=True
        self.report['checks']['emailDeliveryIndependentlyVerified']=False
        self.report['checks']['humanTeamsAttendanceVerified']=False
        self.report['checks']['actualElapsed48HoursVerified']=False
        before=len(bridge.calls);self.assertEqual(holds.run(client=bridge),0)
        self.assertEqual(len(bridge.calls),before)
        self.report['checks']['completedWorkerIdempotent']=True
        self.report['documentId']=issued['id']
        self.report['reservationId']=str(row.pk)
        self.report['deadline']=deadline.isoformat()
        if os.environ.get('CONTROLLED_GRAPH_MANUAL')=='approved':
            self.assertEqual({op['eventId'] for op in row.hold_operations},set(original.values()))
            self.capture_worker_state()
            self.assertTrue(all(v['hasDatabaseTeamsUrl'] and v['databaseUrlMatchesOperation'] for v in self.report['persistedMeetings']))
            from controlled_graph_guard import instant,email_set
            observed=[]
            for op in row.hold_operations:
                event=transport.send(transport.guard.request('verify',op['identity'],op['eventId']))['body']
                kind=transport.guard.snapshot()['operations'][op['identity']]['kind']
                self.assertEqual(event['organizer']['emailAddress']['address'].casefold(),ORGANIZER.casefold())
                self.assertEqual(instant(event['end'])-instant(event['start']),timedelta(minutes=50))
                actual={v['emailAddress']['address'].casefold() for v in event['attendees']}
                self.assertEqual(actual,{LEARNER.casefold()}|({MANAGER.casefold()} if kind=='PR' else set()))
                self.assertEqual(event['onlineMeeting']['joinUrl'],op['teamsUrl'])
                observed.append({'type':kind,'eventId':op['eventId'],'operationId':op['identity'],
                    'start':op['start'],'end':op['end'],'organizer':ORGANIZER,'attendees':sorted(actual),
                    'teamsUrl':op['teamsUrl'],'finalEventIdentityVerified':True})
            self.report['manualMeetings']=observed
            self.save_report()

    def preserve_database(self):
        # Dump before TransactionTestCase flush/runner teardown, on either outcome.
        import subprocess
        cfg=connection.settings_dict
        require(cfg['HOST']=='127.0.0.1' and str(cfg['PORT'])=='55439'
            and cfg['NAME'].startswith('occurrence_suite_'),'Only isolated snapshots allowed.')
        target=FOLDER/('manual-evidence-'+cfg['NAME']+'.dump')
        require(not target.exists(),'Never overwrite database evidence.')
        env=os.environ.copy();env['PGPASSWORD']=cfg.get('PASSWORD','')
        result=subprocess.run([str(Path(__file__).resolve().parents[1]/'private/pgsql/bin/pg_dump.exe'),
            '-h','127.0.0.1','-p','55439','-U',cfg['USER'],'-d',cfg['NAME'],'-Fc','-f',str(target)],
            env=env,capture_output=True)
        require(result.returncode==0,'Isolated evidence dump failed; retain diagnostics and stop.')
        self.report['isolatedDatabaseDump']=target.name
        self.report['databaseDumpSha256']=sha256(target.read_bytes()).hexdigest()
        self.save_report()

    def cleanup(self,transport):
        guard=transport.guard;guard.begin_cleanup();deleted=0;pending=[]
        if hasattr(self,'retry_uuid'):
            for identity,op in guard.snapshot()['operations'].items():
                if op.get('retryUuid')==self.retry_uuid and op['creationState']=='uncertain':
                    try:transport.send(guard.request('discover',identity))
                    except Exception as exc:pending.append({'operation':identity,'errorType':type(exc).__name__})
        for eid,event in guard.snapshot()['events'].items():
            if hasattr(self,'retry_uuid') and guard.snapshot()['operations'][event['operation']].get('retryUuid')!=self.retry_uuid:continue
            if event.get('deleted'):continue
            op=event['operation']
            try:
                result=transport.send(guard.request('verify',op,eid))
                if result['status']==200:
                    result=transport.send(guard.request('delete',op,eid))
                    require(result['status'] in (204,404),'Exact cleanup request did not succeed.')
                    transport.send(guard.request('verify',op,eid))
                require(guard.snapshot()['events'][eid]['deleted'],'Exact event absence not verified.')
                deleted+=1
            except Exception as exc:pending.append({'eventId':eid,'operation':op,'errorType':type(exc).__name__})
        self.report['deleted']=deleted
        self.report['cleanupVerified']=guard.cleanup_verified()
        if hasattr(self,'retry_uuid'):self.report['newRunCleanupVerified']=guard.retry_cleanup_verified()
        self.report['pendingCleanup']=pending
