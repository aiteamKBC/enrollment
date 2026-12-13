"""Step 18: local PostgreSQL and mocked v1.0 Calendar batches only."""
from copy import deepcopy
from datetime import timedelta
from collections import Counter
import json

from django.db import connection,connections
from django.test import TransactionTestCase,SimpleTestCase,override_settings
from django.test.utils import CaptureQueriesContext
from unittest.mock import patch

from learner_api.models import OrganisationContact
from . import test_finalisation as fixture,holds,invitations,finalisation,graph_holds
from .models import MeetingReservation,MonthlyCoachingMeeting,ProgressReview
from .test_occurrences import NOW


class TeamsGraph(fixture.FinalGraph):
    def __init__(self):
        super().__init__();self.supported=True;self.join_pending=False
        self.crash_invite=False;self.crash_enable=False;self.invitations=[]

    def batch(self,jobs):
        assert not any(connections[a].in_atomic_block for a in ('default','enrolment'))
        if not any(stage.startswith('teams_') for _,stage in jobs):return super().batch(jobs)
        self.calls.append([(op['identity'],stage) for op,stage in jobs]);results=[]
        for op,stage in jobs:
            if not stage.startswith('teams_'):
                before=len(self.calls);result=super().batch([(op,stage)])[0];del self.calls[before:]
                results.append(result);continue
            if self.fail.get(stage):results.append(self.fail[stage].pop(0));continue
            event=self.events.get(op['eventId'])
            if event:event['organizer']={'emailAddress':{'address':op['mailbox']}}
            if stage=='teams_calendar':
                result={'status':200,'body':{'allowedOnlineMeetingProviders':['teamsForBusiness'] if self.supported else []}}
            elif stage=='teams_verify':
                result={'status':200,'body':deepcopy(event)} if event else {'status':404,'body':{'error':{'code':'ErrorItemNotFound'}}}
            elif stage in ('teams_conflicts','teams_invite_conflicts'):
                # The existing exact-interval fake includes unrelated conflicts.
                before=len(self.calls);result=super().batch([(op,'final_conflicts')])[0];del self.calls[before:]
            elif stage=='teams_enable':
                event.update(graph_holds.request(op,stage)['body']);event['@odata.etag']='"teams-etag"'
                event['onlineMeeting']={} if self.join_pending else {'joinUrl':'https://teams.microsoft.com/l/meetup-join/'+op['identity']}
                # This synthetic embedded blob must survive attendee PATCHes.
                event['body']={'content':'Synthetic Outlook Teams meeting blob'}
                if self.crash_enable:self.crash_enable=False;raise RuntimeError('Synthetic crash after Teams PATCH')
                result={'status':200,'body':deepcopy(event)}
            elif stage=='teams_invite':
                if event['@odata.etag']!=op['etag']:result={'status':412}
                else:
                    self.invitations.append((op['eventId'],deepcopy(op['attendees'])))
                    event.update(graph_holds.request(op,stage)['body']);event['@odata.etag']='"attendee-etag"'
                    if self.crash_invite:self.crash_invite=False;raise RuntimeError('Synthetic crash after attendee PATCH')
                    result={'status':200,'body':deepcopy(event)}
            else:raise AssertionError(stage)
            results.append(result)
        return results


class BatchHarness:
    """Use the real JSON batch builder/token cache against a fake HTTP endpoint."""
    def __init__(self, graph):
        from .test_graph_availability import Transport,config,response
        from .graph_availability import Client
        self.graph=graph;self.response=response;self.jobs=[]
        self.client=Client(config(),Transport())
        self.writer=graph_holds.HoldClient(client=self.client,transport=self.transport)

    def transport(self,url,**kwargs):
        requests=kwargs['json']['requests'];selected=[]
        def serialized(job):
            result=graph_holds.request(*job)
            if 'body' in result:
                result['headers']={**result.get('headers',{}),'Content-Type':'application/json'}
            return result
        for request in requests:
            expected={key:value for key,value in request.items() if key!='id'}
            selected.append(next(job for job in self.jobs if serialized(job)==expected))
        results=self.graph.batch(selected)
        return self.response({'responses':[{'id':request['id'],**result} for request,result in zip(requests,results)]})

    def batch(self,jobs):
        self.jobs=jobs
        return self.writer.batch(jobs)


@override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True,PERSONAL_CALENDAR_OUTLOOK_HOLDS_ENABLED=True,
    PERSONAL_CALENDAR_MANAGER_REVIEW_ENABLED=True,PERSONAL_CALENDAR_OUTLOOK_FINALISATION_ENABLED=True,
    PERSONAL_CALENDAR_OUTLOOK_INVITATIONS_ENABLED=True,DATABASE_ROUTERS=['learner_api.routers.EnrolmentRouter'])
class InvitationTests(TransactionTestCase):
    databases={'default','enrolment'}
    person=fixture.FinalisationTests.person
    context=fixture.FinalisationTests.context
    build=fixture.FinalisationTests.build
    body=fixture.FinalisationTests.body
    reserve=fixture.FinalisationTests.reserve
    document=fixture.FinalisationTests.document
    authority=fixture.FinalisationTests.authority
    proposal=fixture.FinalisationTests.proposal
    stage=fixture.FinalisationTests.stage
    row=fixture.FinalisationTests.row
    ready_to_sign=fixture.FinalisationTests.ready_to_sign
    confirm=fixture.FinalisationTests.confirm
    _fixture_teardown=fixture.FinalisationTests._fixture_teardown

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict['HOST']!='127.0.0.1' or not connection.settings_dict['NAME'].startswith('occurrence_suite_'):
            raise RuntimeError('Disposable PostgreSQL required.')
        with connection.cursor() as cursor:
            cursor.execute('SELECT to_regclass(%s)',[connection.ops.quote_name(OrganisationContact._meta.db_table)])
            exists=cursor.fetchone()[0]
        if not exists:
            with connection.schema_editor() as editor:editor.create_model(OrganisationContact)

    def setUp(self):
        fixture.FinalisationTests.setUp(self);self.graph=TeamsGraph()
        OrganisationContact.objects.update_or_create(pk=9901,defaults={'contact_name':'Synthetic Manager','contact_email':'manager@example.invalid'})
        self.learner.email='learner@example.invalid';self.learner.save(update_fields=['email'])

    def sign(self,party):
        from login.models import LoginAccount
        from django.test import RequestFactory
        from types import SimpleNamespace
        from learner_api.training_plan_document import sign_training_plan
        role='learner' if party=='apprentice' else 'employer'
        identity=9801 if role=='learner' else 9901
        account,_=LoginAccount.objects.get_or_create(pk=identity,defaults={'subject_id':self.learner.pk,
            'subject_type':'learner','role':'learner','is_active':True,'email':self.learner.email})
        request=RequestFactory().post('/',json.dumps({'party':party,'signature':'data:image/png;base64,c3ludGhldGlj',
            'name':'Synthetic signer','position':'Manager'}),content_type='application/json')
        request._dont_enforce_csrf_checks=True;request.user=SimpleNamespace(is_authenticated=False)
        request.login_account=account
        with patch('learner_api.training_plan_document.advance_learner',return_value=None),\
             patch('enrolment_api.document_templates.service.archive_render'),\
             patch('enrolment_api.document_templates.service.with_template',side_effect=lambda k,d,p:p):
            return sign_training_plan(request,pk=self.learner.pk)

    def finish(self,client=None):
        holds.run(client=client or self.graph,limit=4)

    def test_complete_confirmation_native_invites_persist_actual_url_and_targeted_reads(self):
        row=self.ready_to_sign();deadline=row.expires_at;ids=set(self.graph.events)
        self.assertFalse(self.graph.invitations)
        self.confirm(row)
        with override_settings(PERSONAL_CALENDAR_OUTLOOK_WRITES_ENABLED=True):
            harness=BatchHarness(self.graph)
            with CaptureQueriesContext(connection) as queries:self.finish(harness)
        row.refresh_from_db();self.assertEqual(row.status,'confirmed_internally');self.assertEqual(row.expires_at,deadline)
        self.assertEqual(invitations.diagnostic(row)['state'],'attendees_synced')
        self.assertEqual(set(self.graph.events),ids);self.assertEqual(len(self.graph.invitations),16)
        for op in row.hold_operations:
            if op.get('retired'):continue
            event=self.graph.events[op['eventId']]
            expected={'learner@example.invalid'}|({'manager@example.invalid'} if op['meetingType']=='progress' else set())
            self.assertEqual(invitations.attendees(event),expected);self.assertNotIn(op['mailbox'],expected)
            self.assertEqual(event['body']['content'],'Synthetic Outlook Teams meeting blob')
            self.assertTrue(event['isOnlineMeeting']);self.assertEqual(event['onlineMeetingProvider'],'teamsForBusiness')
        with CaptureQueriesContext(connection) as reads:
            values=invitations.confirmed_meetings(self.learner.pk)
        self.assertEqual(len(reads),2);self.assertEqual(len(values),16)
        stages=Counter(stage for batch in self.graph.calls[3:] for _,stage in batch)
        self.assertEqual(stages['teams_calendar'],2)
        self.assertEqual(stages['teams_enable'],16);self.assertEqual(stages['teams_invite'],16)
        self.assertEqual(invitations.confirmed_meetings(999999),[])
        for value in values:
            self.assertEqual(value['teams_url'],self.graph.events[value['outlook_event_id']]['onlineMeeting']['joinUrl'])
            self.assertEqual(value['end_at']-value['start_at'],timedelta(minutes=50))
            self.assertEqual(value['sync_status'],'attendees_synced');self.assertTrue(value['staffUuid'])
        for query in reads:
            self.assertIn('WHERE',query['sql']);self.assertIn('learner_id',query['sql'])
            self.assertNotIn('hold_operations',query['sql']);self.assertNotIn('SELECT *',query['sql'])
        print('STEP18_COMPLETE',json.dumps({'sqlQueries':len(queries),'graph':harness.writer.metrics,
            'tokenRequests':harness.client.metrics['tokenRequests'],'readQueries':len(reads),'rows':len(values),'stages':stages}))
        before=len(self.graph.calls);self.assertEqual(self.sign('employer').status_code,200)
        self.assertEqual(holds.run(client=self.graph),0);self.assertEqual(len(self.graph.calls),before)

    def test_manager_confirm_reschedule_issuance_one_signature_never_enable_teams(self):
        row=self.row();self.stage(row);self.finish();row.refresh_from_db()
        self.assertEqual(row.status,'temporarily_reserved');self.assertFalse(self.graph.invitations)
        self.document();self.assertEqual(self.sign('apprentice').status_code,200)
        self.assertFalse(any(stage.startswith('teams_') for batch in self.graph.calls for _,stage in batch))
        self.assertEqual(self.sign('employer').status_code,200);self.finish();row.refresh_from_db()
        for item in ProgressReview.objects.filter(learner_id=self.learner.pk):
            op=next(o for o in row.hold_operations if o['occurrenceId']==str(item.pk) and not o.get('retired'))
            self.assertEqual(op['start'],item.start_at.isoformat());self.assertEqual(op['stage'],'attendees_synced')

    def test_missing_emails_and_unsupported_teams_preserve_signed_confirmation(self):
        self.learner.email='';self.learner.save(update_fields=['email'])
        row=self.ready_to_sign();self.confirm(row);self.finish();row.refresh_from_db()
        self.assertEqual(row.status,'confirmed_internally');self.assertEqual(invitations.diagnostic(row)['state'],'attention_required')
        self.assertFalse(self.graph.invitations)
        self.assertFalse(any(stage.startswith('teams_') for batch in self.graph.calls for _,stage in batch))

    def test_unsupported_calendar_no_teams_patch_or_invitations(self):
        row=self.ready_to_sign();self.confirm(row);self.graph.supported=False;self.finish();row.refresh_from_db()
        self.assertEqual(row.status,'confirmed_internally');self.assertFalse(self.graph.invitations)
        self.assertTrue(all(o['error']=='teams_unsupported_review' for o in row.hold_operations))
        self.assertTrue(all(o.sync_status=='attention_required' for o in MonthlyCoachingMeeting.objects.all()))

    def test_calendar_permission_rejection_preserves_confirmation_and_other_operations(self):
        row=self.ready_to_sign();self.confirm(row)
        self.graph.fail['teams_calendar']=[{'status':403}]
        self.finish();row.refresh_from_db()
        self.assertEqual(row.status,'confirmed_internally');self.assertEqual(len(self.graph.invitations),15)
        self.assertEqual(invitations.diagnostic(row)['failed'],1)

    def test_missing_or_invalid_join_url_exhausts_safely_without_invites(self):
        row=self.ready_to_sign();self.confirm(row);self.graph.join_pending=True;self.finish()
        row.refresh_from_db();instant=row.hold_next_attempt_at
        for _ in range(holds.MAX_ATTEMPTS):
            if not instant:break
            with patch('django.utils.timezone.now',return_value=instant):self.finish()
            row.refresh_from_db();instant=row.hold_next_attempt_at
        self.assertEqual(row.status,'confirmed_internally');self.assertFalse(self.graph.invitations)
        self.assertEqual(invitations.diagnostic(row)['state'],'attention_required')
        self.assertEqual(invitations.join_url({'onlineMeeting':{'joinUrl':'javascript:unsafe'}}),'')
        self.assertEqual(invitations.join_url({'onlineMeeting':['malformed']}),'')

    def test_delayed_join_url_read_retry_then_invite_only_when_ready(self):
        row=self.ready_to_sign();self.confirm(row);self.graph.join_pending=True;self.finish();row.refresh_from_db()
        self.assertFalse(self.graph.invitations);self.assertTrue(all(not r.teams_url for r in MonthlyCoachingMeeting.objects.all()))
        for op in row.hold_operations:self.graph.events[op['eventId']]['onlineMeeting']={'joinUrl':'https://teams.microsoft.com/l/meetup-join/'+op['identity']}
        with patch('django.utils.timezone.now',return_value=NOW+timedelta(seconds=61)):self.finish()
        row.refresh_from_db();self.assertEqual(invitations.diagnostic(row)['state'],'attendees_synced')
        self.assertEqual(len(self.graph.invitations),16)

    def test_uncertain_attendee_patch_restart_reconciles_without_resending(self):
        row=self.ready_to_sign();self.confirm(row);self.graph.crash_invite=True
        with self.assertRaisesRegex(RuntimeError,'attendee PATCH'):self.finish()
        with patch('django.utils.timezone.now',return_value=NOW+holds.LEASE+timedelta(seconds=1)):self.finish()
        row.refresh_from_db();self.assertEqual(invitations.diagnostic(row)['state'],'attendees_synced')
        self.assertEqual(len(self.graph.invitations),16)
        self.assertEqual(len({value[0] for value in self.graph.invitations}),16)

    def test_uncertain_teams_patch_restart_preserves_same_online_meeting(self):
        row=self.ready_to_sign();self.confirm(row);self.graph.crash_enable=True
        with self.assertRaisesRegex(RuntimeError,'Teams PATCH'):self.finish()
        with patch('django.utils.timezone.now',return_value=NOW+holds.LEASE+timedelta(seconds=1)):self.finish()
        row.refresh_from_db();self.assertEqual(invitations.diagnostic(row)['state'],'attendees_synced')
        first=row.hold_operations[0]['identity']
        self.assertEqual(sum(i==first and s=='teams_enable' for batch in self.graph.calls for i,s in batch),1)

    def test_partial_throttle_retries_outstanding_attendees_only(self):
        row=self.ready_to_sign();self.confirm(row);self.graph.fail['teams_invite']=[{'status':429,'headers':{'Retry-After':'120'}}]
        self.finish();row.refresh_from_db();self.assertEqual(invitations.diagnostic(row)['attendeesSynced'],15)
        before=len(self.graph.invitations)
        with patch('django.utils.timezone.now',return_value=NOW+timedelta(seconds=121)):self.finish()
        row.refresh_from_db();self.assertEqual(len(self.graph.invitations)-before,1)
        self.assertEqual(invitations.diagnostic(row)['state'],'attendees_synced')

    def test_external_conflict_after_finalisation_never_invited(self):
        row=self.ready_to_sign();self.confirm(row)
        holds.run(client=self.graph,limit=1);row.refresh_from_db()  # final events, before Teams
        op=row.hold_operations[0]
        self.graph.external=[{'id':'external','showAs':'busy','start':{'dateTime':op['start'],'timeZone':'UTC'},'end':{'dateTime':op['end'],'timeZone':'UTC'}}]
        self.finish();row.refresh_from_db();self.assertEqual(row.status,'confirmed_internally')
        self.assertEqual(row.hold_operations[0]['stage'],'failed');self.assertEqual(row.hold_operations[0]['error'],'external_conflict_review')
        self.assertNotIn(op['eventId'],{v[0] for v in self.graph.invitations})

    def test_missing_manager_address_blocks_only_prs_and_never_guesses(self):
        OrganisationContact.objects.filter(pk=9901).update(contact_email='')
        row=self.ready_to_sign();self.confirm(row);self.finish();row.refresh_from_db()
        self.assertEqual(len(self.graph.invitations),12)
        self.assertTrue(all(o['stage']=='failed' for o in row.hold_operations if o['meetingType']=='progress'))
        self.assertTrue(all(o['stage']=='attendees_synced' for o in row.hold_operations if o['meetingType']=='coaching'))

    def test_organizer_is_never_an_attendee_and_mcm_excludes_manager(self):
        row=self.ready_to_sign()
        op=deepcopy(row.hold_operations[0]);invitations.prepare(op,{'type':'progress'},('learner@example.invalid',op['mailbox']))
        self.assertEqual(op['attendees'],['learner@example.invalid'])
        invitations.prepare(op,{'type':'coaching'},('learner@example.invalid','manager@example.invalid'))
        self.assertEqual(op['attendees'],['learner@example.invalid'])

    def test_disabled_flag_no_retrospective_invitations_and_expiry_protection(self):
        row=self.ready_to_sign()
        with override_settings(PERSONAL_CALENDAR_OUTLOOK_INVITATIONS_ENABLED=False):self.confirm(row)
        self.finish();row.refresh_from_db();self.assertEqual(finalisation.diagnostic(row)['state'],'finalised')
        self.assertFalse(self.graph.invitations);self.assertFalse(any(o.get('teamsRequested') for o in row.hold_operations))
        before=deepcopy(self.graph.events)
        with patch('django.utils.timezone.now',return_value=row.expires_at+timedelta(days=1)):
            reservations=__import__('personal_calendar.reservations',fromlist=['current']);reservations.current('apprenticeship',self.learner.pk);self.finish()
        self.assertEqual(self.graph.events,before)

    def test_ambiguous_empty_outcome_and_foreign_attendees_fail_safely(self):
        row=self.ready_to_sign();self.confirm(row);self.finish();row.refresh_from_db()
        op=deepcopy(row.hold_operations[0]);event=deepcopy(self.graph.events[op['eventId']])
        event['attendees']=[];op.update(stage='teams_verify',invitationUncertain=True,attempts=0)
        invitations.apply(op,{'status':200,'body':event},NOW)
        self.assertEqual(op['stage'],'teams_invite_conflicts');self.assertFalse(op['invitationUncertain'])
        event['attendees']=[{'type':'required','emailAddress':{'address':'unrelated@example.invalid'}}]
        op['stage']='teams_verify'
        invitations.apply(op,{'status':200,'body':event},NOW)
        self.assertEqual(op['stage'],'failed')

    def test_empty_worker_zero_graph_and_disabled_transport_gate(self):
        with override_settings(PERSONAL_CALENDAR_OUTLOOK_WRITES_ENABLED=True),\
             CaptureQueriesContext(connection) as queries,patch('personal_calendar.holds.HoldClient',side_effect=AssertionError('Empty Graph')):
            self.assertEqual(holds.run(),0)
        print('STEP18_EMPTY',json.dumps({'sqlQueries':len(queries),'graphOperations':0}))
        with override_settings(PERSONAL_CALENDAR_OUTLOOK_WRITES_ENABLED=True):
            harness=BatchHarness(self.graph)
            with override_settings(PERSONAL_CALENDAR_OUTLOOK_INVITATIONS_ENABLED=False),self.assertRaisesRegex(RuntimeError,'invitations are disabled'):
                harness.batch([({'mailbox':'synthetic@example.invalid'},'teams_calendar')])
            self.assertEqual(harness.writer.metrics['operations'],0)

    def test_deleted_hold_recreated_before_teams_without_duplicate_invites(self):
        row=self.ready_to_sign();old=row.hold_operations[0]['eventId']
        del self.graph.events[old];self.confirm(row);self.finish();row.refresh_from_db()
        self.assertEqual(invitations.diagnostic(row)['state'],'attendees_synced')
        self.assertEqual(len(self.graph.events),16);self.assertEqual(len(self.graph.invitations),16)
        self.assertEqual(row.hold_operations[0]['eventHistory'][0]['eventId'],old)

    def test_all_programmes_keep_resolved_owners_dates_and_recurring_rules(self):
        from login.models import LoginAccount
        for index,code in enumerate(('ME_L4','MM_L6','APM_L4','PCP_L6')):
            with self.subTest(programme=code):
                with override_settings(DATABASE_ROUTERS=[]):
                    self.coach=self.person(76000+index*3,'Admin','coach')
                    self.first=self.person(76001+index*3,'Tutor','tutor')
                    self.second=self.person(76002+index*3,'Tutor','tutor')
                    self.context(code,5300+index)
                self.learner.line_manager_contact_id=9901;self.learner.email=f'learner-{index}@example.invalid'
                self.learner.group=self.group.name;self.learner.save(update_fields=['line_manager_contact_id','email','group'])
                LoginAccount.objects.filter(pk=9801).update(subject_id=self.learner.pk,email=self.learner.email)
                self.graph=TeamsGraph();row=self.ready_to_sign()
                original={o['occurrenceId']:(o['staffUuid'],o['mailbox'],o['start'],o['end']) for o in row.hold_operations}
                self.confirm(row);self.finish();row.refresh_from_db()
                self.assertEqual(invitations.diagnostic(row)['state'],'attendees_synced')
                self.assertEqual(original,{o['occurrenceId']:(o['staffUuid'],o['mailbox'],o['start'],o['end']) for o in row.hold_operations})
                self.assertEqual(self.build()['status'],'ready')


from . import test_integrated_acceptance as integrated


@override_settings(PERSONAL_CALENDAR_OUTLOOK_FINALISATION_ENABLED=True,PERSONAL_CALENDAR_OUTLOOK_INVITATIONS_ENABLED=True)
class IntegratedTeamsTests(integrated.ApprovedWorkflowTests):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with connection.cursor() as cursor:
            cursor.execute('SELECT to_regclass(%s)',[connection.ops.quote_name(OrganisationContact._meta.db_table)])
            exists=cursor.fetchone()[0]
        if not exists:
            with connection.schema_editor() as editor:editor.create_model(OrganisationContact)

    def setUp(self):
        super().setUp();self.graph=TeamsGraph()
        self.learner.email='integrated-learner@example.invalid';self.learner.save(update_fields=['email'])
        OrganisationContact.objects.update_or_create(pk=9901,defaults={'contact_email':'manager@example.invalid'})

    def test_approved_plan_reservation_manager_issue_reissue_and_two_signatures(self):
        super().test_approved_plan_reservation_manager_issue_reissue_and_two_signatures()
        row=MeetingReservation.objects.get(learner_id=self.learner.pk)
        holds.run(client=self.graph,limit=4);row.refresh_from_db()
        self.assertEqual(invitations.diagnostic(row)['state'],'attendees_synced')
        self.assertEqual(len(invitations.confirmed_meetings(self.learner.pk)),len(row.occurrence_ids))
