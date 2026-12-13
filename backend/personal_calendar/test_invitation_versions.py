"""Evidence-bounded version replay; no live transport or invented live response.

The committed fixture is sanitized from the known mismatch context.
Historical literal tokens stay private; all complete response bodies are synthetic.
"""
from copy import deepcopy
from datetime import timedelta
import json
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase,TransactionTestCase,override_settings
from django.db import connection

from . import finalisation,graph_holds,invitations,holds
from .test_occurrences import NOW
from . import test_integration_diagnostics as diagnostic_fixtures


class InvitationVersionTests(SimpleTestCase):
    def fixture(self,kind='progress'):
        evidence=json.loads((Path(__file__).parent/'fixtures/teams_invite_version_evidence.json').read_text())
        retained=next(v for v in evidence['operations'] if v['meetingType']==kind)
        self.assertIsNone(retained['returnedEtag'])
        op={'identity':retained['identity'],'eventId':'synthetic-owned-'+kind,'mailbox':'coach@example.invalid',
            'start':NOW.isoformat(),'end':(NOW+timedelta(minutes=50)).isoformat(),
            'finalSubject':'Synthetic signed '+kind,'finalStamp':'a'*64,'stage':'teams_invite_conflicts',
            'etag':retained['etag'],'attendees':['learner@example.invalid']+(['manager@example.invalid'] if kind=='progress' else []),
            'teamsUrl':'https://teams.microsoft.com/l/meetup-join/synthetic-'+kind,
            'attempts':0,'nextAttemptAt':NOW.isoformat()}
        event={'id':op['eventId'],'subject':op['finalSubject'],'showAs':'busy','attendees':[],
            'organizer':{'emailAddress':{'address':op['mailbox']}},'isOnlineMeeting':True,
            'onlineMeetingProvider':'teamsForBusiness','onlineMeeting':{'joinUrl':op['teamsUrl']},
            'isCancelled':False,'isAllDay':False,'recurrence':None,'type':'singleInstance',
            'start':{'dateTime':op['start'],'timeZone':'UTC'},'end':{'dateTime':op['end'],'timeZone':'UTC'},
            'singleValueExtendedProperties':[{'id':graph_holds.PROPERTY,'value':op['identity']},
                {'id':finalisation.FINAL_PROPERTY,'value':op['finalStamp']}],
            '@odata.etag':'W/"synthetic-new-version"'}
        return op,{'status':200,'body':{'value':[event]}}

    def test_retained_expected_versions_reproduce_old_rejection_and_safe_revalidation(self):
        for kind in ('coaching','progress'):
            with self.subTest(kind=kind):
                op,response=self.fixture(kind);old=op['etag']
                self.assertEqual(finalisation.interval_clear(response['body'],op,verify=invitations.safe_event),
                    (False,'event_identity_review'))
                invitations.apply(op,response,NOW)
                self.assertEqual(op['stage'],'teams_invite')
                self.assertNotEqual(op['etag'],old)
                self.assertEqual(graph_holds.request(op,'teams_invite')['headers']['If-Match'],op['etag'])
                self.assertTrue(op['lastVersionRevalidation']['sameTeamsUrl'])

    def test_unexpected_changes_fail_closed_without_adopting_version(self):
        mutations={
            'owner':lambda e:e['organizer']['emailAddress'].update(address='other@example.invalid'),
            'time':lambda e:e['start'].update(dateTime=(NOW+timedelta(minutes=5)).isoformat()),
            'duration':lambda e:e['end'].update(dateTime=(NOW+timedelta(minutes=60)).isoformat()),
            'subject':lambda e:e.update(subject='External edit'),
            'cancelled':lambda e:e.update(isCancelled=True),
            'free':lambda e:e.update(showAs='free'),
            'recurring':lambda e:e.update(recurrence={'pattern':{}}),
            'type':lambda e:e.update(type='occurrence'),
            'all_day':lambda e:e.update(isAllDay=True),
            'marker':lambda e:e.update(singleValueExtendedProperties=[]),
            'signed_stamp':lambda e:e['singleValueExtendedProperties'][1].update(value='wrong'),
            'teams_url':lambda e:e['onlineMeeting'].update(joinUrl='https://teams.microsoft.com/l/meetup-join/other'),
            'teams_disabled':lambda e:e.update(isOnlineMeeting=False,onlineMeeting=None),
            'provider':lambda e:e.update(onlineMeetingProvider='other'),
            'unexpected_attendee':lambda e:e.update(attendees=[{'emailAddress':{'address':'other@example.invalid'},'type':'required'}]),
            'partial_attendees':lambda e:e.update(attendees=[{'emailAddress':{'address':'learner@example.invalid'},'type':'required'}]),
            'missing_etag':lambda e:e.pop('@odata.etag'),
        }
        for label,change in mutations.items():
            with self.subTest(change=label):
                op,response=self.fixture();old=op['etag'];change(response['body']['value'][0])
                invitations.apply(op,response,NOW)
                self.assertEqual(op['stage'],'failed');self.assertEqual(op['etag'],old)
                self.assertNotIn('lastVersionRevalidation',op)

    def test_external_conflict_paging_and_ambiguous_identity_still_block(self):
        for condition in ('busy','paging','duplicate','missing'):
            with self.subTest(condition=condition):
                op,response=self.fixture();old=op['etag'];body=response['body']
                if condition=='busy':body['value'].append({'id':'unrelated','showAs':'busy',
                    'start':body['value'][0]['start'],'end':body['value'][0]['end']})
                elif condition=='paging':body['@odata.nextLink']='synthetic-incomplete'
                elif condition=='duplicate':body['value']*=2
                else:body['value']=[]
                invitations.apply(op,response,NOW)
                self.assertEqual(op['stage'],'failed');self.assertEqual(op['etag'],old)

    def test_already_applied_attendees_reconcile_without_resending(self):
        op,response=self.fixture()
        event=response['body']['value'][0]
        event['attendees']=[{'emailAddress':{'address':v},'type':'required'} for v in op['attendees']]
        op['invitationUncertain']=True
        invitations.apply(op,response,NOW);self.assertEqual(op['stage'],'teams_verify')
        invitations.apply(op,{'status':200,'body':event},NOW)
        self.assertEqual(op['stage'],'attendees_synced');self.assertFalse(op['invitationUncertain'])

    def test_change_after_revalidation_gets_412_then_exact_read(self):
        op,response=self.fixture();invitations.apply(op,response,NOW)
        self.assertEqual(op['stage'],'teams_invite')
        invitations.apply(op,{'status':412},NOW)
        self.assertEqual(op['stage'],'teams_verify')
        self.assertTrue(op['lastFailure']['retryable'])


@override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True,PERSONAL_CALENDAR_OUTLOOK_HOLDS_ENABLED=True,
    PERSONAL_CALENDAR_MANAGER_REVIEW_ENABLED=True,PERSONAL_CALENDAR_OUTLOOK_FINALISATION_ENABLED=True,
    PERSONAL_CALENDAR_OUTLOOK_INVITATIONS_ENABLED=True,DATABASE_ROUTERS=['learner_api.routers.EnrolmentRouter'])
class VersionWorkflowTests(TransactionTestCase):
    databases={'default','enrolment'}
    # Reuse fixture helpers without inheriting and duplicating their test cases.
    for _name in ('person','context','build','body','reserve','document','authority','proposal','stage',
            'row','ready_to_sign','confirm','sign','finish','setUp','_fixture_teardown','snapshot'):
        locals()[_name]=getattr(diagnostic_fixtures.DiagnosticPersistenceTests,_name)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if connection.settings_dict['HOST']!='127.0.0.1' or not connection.settings_dict['NAME'].startswith('occurrence_suite_'):
            raise RuntimeError('Disposable PostgreSQL required.')
        from learner_api.models import OrganisationContact
        with connection.cursor() as cursor:
            cursor.execute('SELECT to_regclass(%s)',[connection.ops.quote_name(OrganisationContact._meta.db_table)])
            exists=cursor.fetchone()[0]
        if not exists:
            with connection.schema_editor() as editor:editor.create_model(OrganisationContact)

    def test_worker_revalidates_versions_persists_and_sends_each_invite_once(self):
        row=self.ready_to_sign();self.confirm(row);initial=set(self.graph.events)
        original=self.graph.batch;versions={};seen_headers={}
        def asynchronous_update(jobs):
            for op,stage in jobs:
                if stage=='teams_invite_conflicts' and op['identity'] not in versions:
                    event=self.graph.events[op['eventId']]
                    event['@odata.etag']='"synthetic-async-'+op['identity']+'"'
                    versions[op['identity']]=event['@odata.etag']
                if stage=='teams_invite':seen_headers[op['identity']]=graph_holds.request(op,stage)['headers']['If-Match']
            return original(jobs)
        self.graph.batch=asynchronous_update;deadline=row.expires_at
        self.finish();row.refresh_from_db()
        self.assertEqual(invitations.diagnostic(row)['state'],'attendees_synced')
        self.assertEqual(set(self.graph.events),initial);self.assertEqual(row.expires_at,deadline)
        self.assertEqual(seen_headers,versions)
        self.assertTrue(all(v['databaseUrlMatchesOperation'] for v in self.snapshot()['persistedMeetings']))
        counts={eid:sum(v[0]==eid for v in self.graph.invitations) for eid in initial}
        self.assertEqual(set(counts.values()),{1})
        before=len(self.graph.invitations);self.finish();self.assertEqual(len(self.graph.invitations),before)
