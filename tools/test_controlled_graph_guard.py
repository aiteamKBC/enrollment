"""Offline adversarial transport tests; every socket connection is forbidden."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
import json
import unittest

from controlled_graph_guard import (Guard,OfflineWire,SafetyViolation,ORGANIZER,
    LEARNER,MANAGER,PREFIX,BASE,ROOT,OP_PROPERTY,RUN_PROPERTY,FINAL_PROPERTY)


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('No live network in guard tests')))
        self.enterContext(patch('socket.socket.connect_ex',side_effect=AssertionError('No live network in guard tests')))
        folder=self.enterContext(TemporaryDirectory())
        self.path=Path(folder)/'ledger.json';self.clock=datetime(2030,1,1,tzinfo=timezone.utc)
        self.states={};self.wire=OfflineWire()
        self.guard=Guard(self.path,wire=self.wire,confirmation_reader=self.states.get,now=lambda:self.clock)

    def operation(self,kind='MCM',offset=0):
        start=self.clock+timedelta(days=5,hours=offset)
        return self.guard.register(str(uuid4()),kind,start.isoformat(),(start+timedelta(minutes=50)).isoformat())

    def event(self,op,event_id=None):
        body=deepcopy(self.guard.request('create',op)['body'])
        body.update(id=event_id or 'synthetic-'+op,organizer={'emailAddress':{'address':ORGANIZER}},
            isCancelled=False,isAllDay=False,recurrence=None,type='singleInstance',onlineMeeting=None)
        body['@odata.etag']='"initial-etag"'
        return body

    def send(self,request,status=200,body=None):
        self.wire.responses.append({'status':status,'body':deepcopy(body or {})})
        return self.guard.send(request)

    def create(self,kind='MCM',offset=0):
        op=self.operation(kind,offset);event=self.event(op)
        self.send(self.guard.request('create',op),201,event)
        return op,event

    def verify(self,op,event):
        self.send(self.guard.request('verify',op,event['id']),200,event)

    def promote(self,op,event):
        self.states[op]='confirmed_internally'
        self.guard.bind_finalisation(op,'Synthetic '+self.guard.snapshot()['operations'][op]['kind'],'a'*64)
        self.verify(op,event)
        request=self.guard.request('promote',op,event['id']);self.send(request)
        event.update(deepcopy(request['body']));event['@odata.etag']='"final-etag"'

    def teams(self,op,event):
        self.promote(op,event);self.verify(op,event)
        request=self.guard.request('teams',op,event['id']);self.send(request)
        event.update(deepcopy(request['body']));event['onlineMeeting']={'joinUrl':'https://teams.microsoft.com/l/meetup-join/'+op}
        event['@odata.etag']='"teams-etag"'

    def invite(self,op,event):
        self.teams(op,event);self.verify(op,event)
        request=self.guard.request('invite',op,event['id']);self.send(request)
        event.update(deepcopy(request['body']));event['@odata.etag']='"invited-etag"'

    def blocked(self,request):
        calls=len(self.wire.calls);before=self.guard.snapshot()
        with self.assertRaises(SafetyViolation):self.guard.send(request)
        self.assertEqual(len(self.wire.calls),calls)
        self.assertEqual(self.guard.snapshot(),before)

    def batch(self,*requests):
        return {'method':'POST','url':BASE+'/$batch','body':{'requests':[
            {**deepcopy(r),'id':str(index)} for index,r in enumerate(requests)]}}

    def test_approved_temporary_hold_has_prefix_exact_markers_and_empty_attendees(self):
        op,event=self.create()
        record=self.guard.snapshot()
        self.assertEqual(record['createAttempts'],1)
        self.assertEqual(record['events'][event['id']]['operation'],op)
        self.assertTrue(event['subject'].startswith(PREFIX));self.assertEqual(event['attendees'],[])
        self.assertFalse(event['isOnlineMeeting']);self.assertIsNone(record['events'][event['id']]['proof'])

    def test_unapproved_mailboxes_in_direct_and_batch_requests_are_rejected(self):
        request=self.guard.request('calendar')
        for address in ('Gamal.Ahmed@kentbusinesscollege.com','Ahmed.Hisham@kentbusinesscollege.com','unapproved@example.invalid'):
            with self.subTest(address=address):
                bad=deepcopy(request);bad['url']=bad['url'].replace(ROOT,'/users/'+address)
                self.blocked(bad);self.blocked(self.batch(request,bad))

    def test_path_host_and_encoding_escapes_rejected_before_dispatch(self):
        urls=['https://evil.invalid'+ROOT+'/calendar','http://graph.microsoft.com/v1.0'+ROOT+'/calendar',
            'https://graph.microsoft.com@evil.invalid/v1.0'+ROOT+'/calendar',
            BASE.replace('.com','.com:443')+ROOT+'/calendar','//graph.microsoft.com'+ROOT+'/calendar',
            '/me/calendar','/groups/approved/calendar',ROOT+'/../other/events',
            ROOT.replace('%40','%2540')+'/calendar',ROOT+'/calendar#fragment',ROOT+'/calendar\\events']
        for url in urls:
            with self.subTest(url=url):self.blocked({'method':'GET','url':url,'headers':{'Prefer':'IdType="ImmutableId"'}})

    def test_no_mail_contacts_settings_directory_or_online_meetings_api(self):
        for suffix in ('/messages','/sendMail','/contacts','/mailboxSettings','/onlineMeetings','/calendars','/events'):
            with self.subTest(suffix=suffix):
                self.blocked({'method':'GET','url':ROOT+suffix,'headers':{'Prefer':'IdType="ImmutableId"'}})

    def test_getschedule_cannot_read_learner_manager_or_multiple_mailboxes(self):
        request=self.guard.request('schedule',start=(self.clock+timedelta(days=1)).isoformat(),end=(self.clock+timedelta(days=2)).isoformat())
        for addresses in ([LEARNER],[MANAGER],[ORGANIZER.casefold(),LEARNER]):
            with self.subTest(addresses=addresses):
                bad=deepcopy(request);bad['body']['schedules']=addresses;self.blocked(bad)

    def test_availability_projection_bounds_duplicate_queries_and_private_fields(self):
        request=self.guard.request('availability',start=(self.clock+timedelta(days=1)).isoformat(),end=(self.clock+timedelta(days=2)).isoformat())
        for suffix in ('&$expand=attendees','&$select=subject','&$top=9999'):
            bad=deepcopy(request);bad['url']+=suffix;self.blocked(bad)
        for days in (0,32):
            self.blocked(self.guard.request('availability',start=(self.clock+timedelta(days=1)).isoformat(),end=(self.clock+timedelta(days=1+days)).isoformat()))

    def test_unknown_methods_headers_bodies_and_fields_rejected(self):
        request=self.guard.request('calendar')
        for changes in ({'method':'PUT'},{'body':{}},{'headers':{'Prefer':'IdType="ImmutableId"','Authorization':'Bearer synthetic'}},{'dependsOn':['0']},{'extra':'value'}):
            bad=deepcopy(request);bad.update(changes);self.blocked(bad)

    def test_one_unsafe_subrequest_blocks_all_safe_siblings_atomically(self):
        op=self.operation();good=self.guard.request('create',op)
        bad=deepcopy(good);bad['body']['attendees']=[{'type':'required','emailAddress':{'address':LEARNER}}]
        self.blocked(self.batch(good,bad))
        self.assertEqual(self.guard.snapshot()['createAttempts'],0)

    def test_batch_shape_nested_batches_ids_absolute_urls_and_size_rejected(self):
        request=self.guard.request('calendar')
        for candidate in (self.batch(),self.batch(*([request]*21)),self.batch(self.batch(request))):self.blocked(candidate)
        bad=self.batch(request,request);bad['body']['requests'][1]['id']='0';self.blocked(bad)
        bad=self.batch(request);bad['body']['requests'][0]['url']=BASE+request['url'];self.blocked(bad)

    def test_creation_requires_exact_run_operation_prefix_interval_busy_and_no_teams(self):
        op=self.operation();request=self.guard.request('create',op)
        changes=[{'subject':'Ordinary event'},{'showAs':'free'},{'isOnlineMeeting':True},{'transactionId':str(uuid4())},
            {'body':{'content':'private data'}},{'singleValueExtendedProperties':[]},
            {'start':{'dateTime':(self.clock+timedelta(days=10)).isoformat(),'timeZone':'UTC'}}]
        for change in changes:
            with self.subTest(change=list(change)):
                bad=deepcopy(request);bad['body'].update(change);self.blocked(bad)

    def test_operation_identity_cannot_be_rebound_or_overregistered(self):
        op=self.operation();original=self.guard.snapshot()['operations'][op]
        with self.assertRaises(SafetyViolation):self.guard.register(op,'PR',original['start'],original['end'])
        for i in range(3):self.operation(offset=i+1)
        with self.assertRaises(SafetyViolation):self.operation(offset=5)

    def test_four_creation_budget_survives_restart_and_deleted_events_do_not_refund(self):
        created=[self.create(offset=index) for index in range(4)]
        identity,event=created[0]
        self.verify(identity,event)
        self.send(self.guard.request('delete',identity,event['id']),204)
        self.send(self.guard.request('verify',identity,event['id']),404,{'error':{'code':'ErrorItemNotFound'}})
        restarted=Guard(self.path,wire=self.wire,now=lambda:self.clock)
        self.assertEqual(restarted.snapshot()['createAttempts'],4)
        # No new operation or reused POST is allowed after the budget is spent.
        self.blocked(self.guard.request('create',identity))

    def test_changed_verification_invalidates_previous_cleanup_proof(self):
        op,event=self.create();self.verify(op,event)
        stale=self.guard.request('delete',op,event['id'])
        changed=deepcopy(event);changed['subject']='Existing unrelated event'
        with self.assertRaises(SafetyViolation):
            self.send(self.guard.request('verify',op,event['id']),200,changed)
        self.blocked(stale)

    def test_failed_read_invalidates_previous_cleanup_proof(self):
        op,event=self.create();self.verify(op,event)
        stale=self.guard.request('delete',op,event['id'])
        self.send(self.guard.request('verify',op,event['id']),503)
        self.blocked(stale)

    def test_discovery_cannot_adopt_events_without_dispatched_creation(self):
        op=self.operation();event=self.event(op)
        with self.assertRaises(SafetyViolation):
            self.send(self.guard.request('discover',op),body={'value':[event]})
        self.assertFalse(self.guard.snapshot()['events'])

    def test_aggregate_duplicate_creation_batch_does_not_spend_budget(self):
        op=self.operation();request=self.guard.request('create',op)
        self.blocked(self.batch(request,request))

    def test_missing_or_incorrect_batch_body_content_type_blocks_whole_batch(self):
        op=self.operation();request=self.guard.request('create',op)
        for value in (None,'text/plain'):
            with self.subTest(content_type=value):
                bad=deepcopy(request)
                if value is None:bad['headers'].pop('Content-Type')
                else:bad['headers']['Content-Type']=value
                self.blocked(self.batch(self.guard.request('calendar'),bad))
        self.assertEqual(self.guard.snapshot()['createAttempts'],0)

    def test_verified_missing_event_recreation_keeps_operation_and_spends_budget(self):
        op,event=self.create();self.promote(op,event)
        self.send(self.guard.request('verify',op,event['id']),404,{'error':{'code':'ErrorItemNotFound'}})
        request=self.guard.request('recreate',op)
        replacement=deepcopy(event);replacement.update(request['body']);replacement['id']='replacement'
        self.send(request,201,replacement)
        data=self.guard.snapshot()
        self.assertEqual(data['createAttempts'],2)
        self.assertTrue(data['events'][event['id']]['deleted'])
        self.assertEqual(data['events']['replacement']['operation'],op)
        self.assertEqual(replacement['attendees'],[])
        self.blocked(request)

    def test_valid_two_event_batch_keeps_separate_identities_and_budget(self):
        ops=[self.operation('MCM'),self.operation('PR',1)]
        events=[self.event(op) for op in ops]
        request=self.batch(*(self.guard.request('create',op) for op in ops))
        self.send(request,body={'responses':[
            {'id':str(i),'status':201,'body':event} for i,event in enumerate(events)]})
        self.assertEqual(len(self.wire.calls),1)
        self.assertEqual(self.guard.snapshot()['createAttempts'],2)
        self.assertEqual(len(self.guard.snapshot()['events']),2)

    def test_lost_post_blocks_replay_and_empty_discovery_does_not_erase_uncertainty(self):
        op=self.operation();request=self.guard.request('create',op)
        self.wire.responses.append(TimeoutError('synthetic interrupted POST'))
        with self.assertRaises(TimeoutError):self.guard.send(request)
        restarted=Guard(self.path,wire=self.wire,now=lambda:self.clock)
        self.assertEqual(restarted.snapshot()['operations'][op]['creationState'],'uncertain')
        self.blocked(request)
        self.send(self.guard.request('discover',op),body={'value':[]})
        self.assertEqual(self.guard.snapshot()['operations'][op]['creationState'],'uncertain')
        self.blocked(request);self.assertFalse(self.guard.cleanup_verified())

    def test_explicit_absence_requires_independent_complete_coverage_and_keeps_attempt(self):
        op=self.operation();request=self.guard.request('create',op)
        self.wire.responses.append(TimeoutError('synthetic lost POST'))
        with self.assertRaises(TimeoutError):self.guard.send(request)
        self.guard.begin_cleanup()
        self.send(self.guard.request('discover',op),body={'value':[]})
        with self.assertRaises(SafetyViolation):self.guard.reconcile_absent(op)
        self.send(self.guard.request('coverage',op),body={'value':[]})
        self.guard.reconcile_absent(op)
        data=self.guard.snapshot()
        self.assertEqual(data['createAttempts'],1)
        self.assertEqual(data['operations'][op]['creationState'],'reconciled_absent')
        self.assertEqual(data['operations'][op]['history'][0]['previousState'],'uncertain')
        self.assertTrue(self.guard.cleanup_verified());self.blocked(request)

    def test_overlap_or_partial_coverage_cannot_clear_uncertainty(self):
        op=self.operation();self.wire.responses.append(TimeoutError('synthetic lost POST'))
        with self.assertRaises(TimeoutError):self.guard.send(self.guard.request('create',op))
        self.guard.begin_cleanup();self.send(self.guard.request('discover',op),body={'value':[]})
        event=self.event(op)
        self.send(self.guard.request('coverage',op),body={'value':[event]})
        with self.assertRaises(SafetyViolation):self.guard.reconcile_absent(op)
        with self.assertRaises(SafetyViolation):self.send(self.guard.request('coverage',op),body={'value':[],'@odata.nextLink':'https://example.invalid'})
        self.assertFalse(self.guard.cleanup_verified())

    def test_discovery_reconciles_only_exact_run_and_operation(self):
        op=self.operation();event=self.event(op)
        self.wire.responses.append(TimeoutError('synthetic lost creation'))
        with self.assertRaises(TimeoutError):self.guard.send(self.guard.request('create',op))
        self.send(self.guard.request('discover',op),body={'value':[event]})
        self.assertIn(event['id'],self.guard.snapshot()['events'])
        bad=self.guard.request('discover',op);bad['url']=bad['url'].replace(self.guard.snapshot()['runUuid'],str(uuid4()))
        self.blocked(bad)

    def test_ambiguous_or_foreign_discovery_never_adopts_or_deletes(self):
        op=self.operation();event=self.event(op)
        self.wire.responses.append({'status':200,'body':{'value':[event,event]}})
        with self.assertRaises(SafetyViolation):self.guard.send(self.guard.request('discover',op))
        self.assertFalse(self.guard.snapshot()['events']);self.assertTrue(self.guard.snapshot()['halted'])

    def test_preexisting_unknown_event_ids_cannot_be_read_modified_or_deleted(self):
        for method in ('GET','PATCH','DELETE'):
            with self.subTest(method=method):
                self.blocked({'method':method,'url':ROOT+'/events/pre-existing','headers':{'Prefer':'IdType="ImmutableId"'}})

    def test_fresh_identity_etag_proof_is_required_for_every_mutation(self):
        op,event=self.create();self.states[op]='confirmed_internally';self.guard.bind_finalisation(op,'Synthetic MCM','a'*64)
        self.blocked(self.guard.request('promote',op,event['id']))
        self.verify(op,event);request=self.guard.request('promote',op,event['id'])
        bad=deepcopy(request);bad['headers']['If-Match']='"wrong"';self.blocked(bad)
        self.clock+=timedelta(seconds=61);self.blocked(request)

    def test_proof_is_single_use_and_is_not_reusable_after_restart(self):
        op,event=self.create();self.promote(op,event)
        self.blocked(self.guard.request('teams',op,event['id']))
        self.verify(op,event)
        restarted=Guard(self.path,wire=self.wire,confirmation_reader=self.states.get,now=lambda:self.clock)
        calls=len(self.wire.calls)
        with self.assertRaises(SafetyViolation):restarted.send(restarted.request('teams',op,event['id']))
        self.assertEqual(len(self.wire.calls),calls)

    def test_run_operation_owner_title_interval_attendee_changes_block_cleanup(self):
        for field in ('run','operation','owner','subject','start','attendees','id','etag','cancelled'):
            with self.subTest(field=field):
                # Independent ledgers so a halted negative case never masks the
                # next identity check.
                path=self.path.with_name(field+'.json')
                guard=Guard(path,wire=OfflineWire(),now=lambda:self.clock)
                op=guard.register(str(uuid4()),'MCM',(self.clock+timedelta(days=1)).isoformat(),(self.clock+timedelta(days=1,minutes=50)).isoformat())
                event=deepcopy(guard.request('create',op)['body']);event.update(id='new',organizer={'emailAddress':{'address':ORGANIZER}},isCancelled=False,isAllDay=False,recurrence=None,type='singleInstance',onlineMeeting=None)
                event['@odata.etag']='"etag"'
                guard.wire.responses.append({'status':201,'body':deepcopy(event)});guard.send(guard.request('create',op))
                if field=='run':event['singleValueExtendedProperties'][1]['value']=str(uuid4())
                if field=='operation':event['singleValueExtendedProperties'][0]['value']=str(uuid4())
                if field=='owner':event['organizer']['emailAddress']['address']=LEARNER
                if field=='subject':event['subject']=PREFIX+'Re-purposed'
                if field=='start':event['start']['dateTime']=(self.clock+timedelta(days=2)).isoformat()
                if field=='attendees':event['attendees']=[{'type':'required','emailAddress':{'address':MANAGER}}]
                if field=='id':event['id']='different'
                if field=='etag':event.pop('@odata.etag')
                if field=='cancelled':event['isCancelled']=True
                guard.wire.responses.append({'status':200,'body':event})
                with self.assertRaises(SafetyViolation):guard.send(guard.request('verify',op,'new'))
                calls=len(guard.wire.calls)
                with self.assertRaises(SafetyViolation):guard.send(guard.request('delete',op,'new'))
                self.assertEqual(len(guard.wire.calls),calls)

    def test_confirmation_gate_does_not_create_a_new_signature_authority(self):
        op,event=self.create()
        with self.assertRaises(SafetyViolation):self.guard.bind_finalisation(op,'Synthetic MCM','a'*64)
        self.states[op]='temporarily_reserved'
        with self.assertRaises(SafetyViolation):self.guard.bind_finalisation(op,'Synthetic MCM','a'*64)
        self.states[op]='confirmed_internally';self.guard.bind_finalisation(op,'Synthetic MCM','a'*64)
        self.states[op]='expired';self.verify(op,event)
        self.blocked(self.guard.request('promote',op,event['id']))

    def test_exact_mcm_and_pr_attendees_only_after_verified_teams(self):
        for kind in ('MCM','PR'):
            with self.subTest(kind=kind):
                op,event=self.create(kind);self.promote(op,event);self.verify(op,event)
                self.blocked(self.guard.request('invite',op,event['id']))
                self.send(self.guard.request('teams',op,event['id']))
                event.update(isOnlineMeeting=True,onlineMeetingProvider='teamsForBusiness',onlineMeeting={'joinUrl':'https://teams.microsoft.com/l/meetup-join/'+op})
                self.verify(op,event);request=self.guard.request('invite',op,event['id'])
                expected={LEARNER.casefold()}|({MANAGER.casefold()} if kind=='PR' else set())
                self.assertEqual({v['emailAddress']['address'] for v in request['body']['attendees']},expected)
                for address in (ORGANIZER,'unapproved@example.invalid'):
                    bad=deepcopy(request);bad['body']['attendees'].append({'type':'required','emailAddress':{'address':address}});self.blocked(bad)
                self.send(request)

    def test_wrong_required_sets_optional_duplicates_and_empty_invites_rejected(self):
        op,event=self.create('PR');self.teams(op,event);self.verify(op,event)
        request=self.guard.request('invite',op,event['id'])
        wrong=[[],request['body']['attendees'][:1],request['body']['attendees']*2,
            [{'type':'optional','emailAddress':{'address':LEARNER}},{'type':'required','emailAddress':{'address':MANAGER}}]]
        for attendees in wrong:
            bad=deepcopy(request);bad['body']['attendees']=attendees;self.blocked(bad)

    def test_second_final_event_of_same_type_is_blocked_after_first_even_if_deleted(self):
        first,event=self.create();self.invite(first,event)
        second,other=self.create(offset=1);self.teams(second,other);self.verify(second,other)
        self.blocked(self.guard.request('invite',second,other['id']))
        self.assertEqual(len(self.guard.snapshot()['invitationEvents']),1)

    def test_aggregate_invitation_batch_rejected_before_any_sibling_sent(self):
        requests=[]
        for offset in (0,1):
            op,event=self.create(offset=offset);self.teams(op,event);self.verify(op,event)
            requests.append(self.guard.request('invite',op,event['id']))
        self.blocked(self.batch(*requests));self.assertFalse(self.guard.snapshot()['invitationEvents'])

    def test_maximum_one_mcm_and_one_pr_final_invited_event(self):
        for kind in ('MCM','PR'):
            op,event=self.create(kind);self.invite(op,event)
        self.assertEqual(set(self.guard.snapshot()['invitationEvents']),{'MCM','PR'})

    def test_invited_event_cleanup_requires_explicit_decommission_and_exact_get_404(self):
        op,event=self.create();self.invite(op,event);self.verify(op,event)
        self.blocked(self.guard.request('delete',op,event['id']))
        self.guard.begin_cleanup();self.verify(op,event)
        self.send(self.guard.request('delete',op,event['id']),204)
        self.assertFalse(self.guard.cleanup_verified())
        self.send(self.guard.request('verify',op,event['id']),404,{'error':{'code':'ErrorItemNotFound'}})
        self.assertTrue(self.guard.cleanup_verified())
        self.assertEqual(self.guard.snapshot()['createAttempts'],1)

    def test_temporary_cleanup_and_original_event_history_remain_in_ledger(self):
        op,event=self.create();self.verify(op,event)
        self.send(self.guard.request('delete',op,event['id']),204)
        self.send(self.guard.request('verify',op,event['id']),404,{'error':{'code':'ErrorItemNotFound'}})
        self.assertIn(event['id'],self.guard.snapshot()['events'])
        self.assertFalse(self.guard.cleanup_verified())
        self.guard.begin_cleanup();self.assertTrue(self.guard.cleanup_verified())

    def test_decommission_blocks_new_creations_and_updates(self):
        op,event=self.create();self.promote(op,event);self.verify(op,event)
        self.guard.begin_cleanup()
        self.blocked(self.guard.request('teams',op,event['id']))
        with self.assertRaises(SafetyViolation):self.operation()

    def test_no_blind_attendee_resend_after_uncertain_outcome(self):
        op,event=self.create();self.teams(op,event);self.verify(op,event)
        request=self.guard.request('invite',op,event['id'])
        self.wire.responses.append(TimeoutError('Synthetic lost attendee response'))
        with self.assertRaises(TimeoutError):self.guard.send(request)
        self.blocked(request)
        event.update(request['body']);self.verify(op,event)
        self.blocked(self.guard.request('invite',op,event['id']))

    def test_missing_duplicate_response_pagination_and_redirect_never_followed(self):
        for body in ({'responses':[]},{'responses':[{'id':'0','status':200},{'id':'0','status':200}]}):
            self.wire.responses.append({'status':200,'body':body})
            with self.assertRaises(SafetyViolation):self.guard.send(self.batch(self.guard.request('calendar')))
        for result in ({'status':302,'headers':{'Location':'https://evil.invalid'}},
                       {'status':200,'body':{'@odata.nextLink':'https://evil.invalid'}}):
            before=len(self.wire.calls);self.wire.responses.append(result)
            with self.assertRaises(SafetyViolation):self.guard.send(self.guard.request('calendar'))
            self.assertEqual(len(self.wire.calls),before+1)

    def test_partial_bad_create_response_keeps_good_identity_for_cleanup(self):
        first,second=self.operation(),self.operation(offset=1)
        good=self.event(first);bad=self.event(second);bad['subject']='wrong'
        self.wire.responses.append({'status':200,'body':{'responses':[
            {'id':'0','status':201,'body':good},{'id':'1','status':201,'body':bad}]}})
        with self.assertRaises(SafetyViolation):self.guard.send(self.batch(self.guard.request('create',first),self.guard.request('create',second)))
        data=self.guard.snapshot();self.assertIn(good['id'],data['events']);self.assertEqual(data['createAttempts'],2)
        self.assertEqual(data['operations'][second]['creationState'],'uncertain')

    def test_availability_and_schedule_responses_do_not_expose_private_content(self):
        request=self.guard.request('availability',start=(self.clock+timedelta(days=1)).isoformat(),end=(self.clock+timedelta(days=2)).isoformat())
        result=self.send(request,body={'value':[{'id':'unrelated','subject':'PRIVATE','attendees':['PRIVATE'],'showAs':'busy'}]})
        self.assertNotIn('PRIVATE',json.dumps(result))
        request=self.guard.request('schedule',start=(self.clock+timedelta(days=1)).isoformat(),end=(self.clock+timedelta(days=2)).isoformat())
        result=self.send(request,body={'value':[{'scheduleId':ORGANIZER,'availabilityView':'0','workingHours':{},
            'scheduleItems':[{'status':'busy','subject':'PRIVATE','location':'PRIVATE'}]}]})
        self.assertNotIn('PRIVATE',json.dumps(result))

    def test_live_dispatch_denied_until_administrative_evidence_exists(self):
        calls=[]
        live=Guard(self.path,wire=lambda *a,**k:calls.append((a,k)),live=True,now=lambda:self.clock)
        with self.assertRaisesRegex(SafetyViolation,'Administrative'):live.send(live.request('calendar'))
        self.assertEqual(calls,[])
        self.assertEqual(live.snapshot()['dispatches'],0)

    def test_no_default_network_or_implicit_offline_to_live_promotion(self):
        guard=Guard(self.path)
        with self.assertRaises(SafetyViolation):guard.send(guard.request('calendar'))
        guard=Guard(self.path,wire=self.wire,live=True)
        with self.assertRaises(SafetyViolation):guard.send(guard.request('calendar'))

    def test_post_adapter_maps_batch_response_and_blocks_redirect_override(self):
        self.wire.responses.append({'status':200,'body':{'responses':[{'id':'0','status':200,'body':{}}]}})
        reply=self.guard.post(BASE+'/$batch',json=self.batch(self.guard.request('calendar'))['body'],
            headers={'Authorization':'Bearer SYNTHETIC'},timeout=(3,10),allow_redirects=False)
        self.assertEqual(reply.status_code,200);self.assertEqual(reply.json()['responses'][0]['status'],200)
        self.assertNotIn('SYNTHETIC',self.path.read_text())
        with self.assertRaises(SafetyViolation):self.guard.post(BASE+'/$batch',json={},allow_redirects=True)

    def test_guards_share_durable_budget_but_never_share_mutation_proof(self):
        op,event=self.create();self.verify(op,event)
        other=Guard(self.path,wire=self.wire,now=lambda:self.clock)
        calls=len(self.wire.calls)
        with self.assertRaises(SafetyViolation):other.send(other.request('delete',op,event['id']))
        self.assertEqual(len(self.wire.calls),calls);self.assertEqual(other.snapshot()['createAttempts'],1)


if __name__=='__main__':unittest.main(verbosity=2)
