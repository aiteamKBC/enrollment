"""Test-only metadata bridge; actual production services retain their builders.

Translate only the approved test prefix/run marker and privacy projections at
the transport seam. Every wire request still goes through the unchanged guard.
"""
from copy import deepcopy
from unittest.mock import patch

from controlled_graph_guard import ORGANIZER, LEARNER, MANAGER, PREFIX, require


class ScheduleClient:
    def __init__(self,transport):
        self.transport=transport;self.metrics={}

    def schedules(self,mailboxes,start,end):
        require({v.casefold() for v in mailboxes}=={ORGANIZER.casefold()},'Unapproved availability mailbox.')
        result=self.transport.send(self.transport.guard.request('schedule',start=start.isoformat(),end=end.isoformat()))
        require(result['status']==200,'Guarded schedule request failed.')
        return {ORGANIZER.casefold():result['body']['value'][0]}


class ProductBridge:
    def __init__(self,transport):
        from personal_calendar import graph_holds
        self.transport=transport;self.guard=transport.guard
        self.builder=graph_holds.request
        self.writer=graph_holds.HoldClient(client=transport.client,transport=transport.post)
        self.metrics=self.writer.metrics
        self.calls=[]
        self.response_fixtures=[]

    def _kind(self,op):
        from personal_calendar.models import MonthlyCoachingMeeting,ProgressReview
        occurrence=op['occurrenceId']
        if MonthlyCoachingMeeting.objects.filter(pk=occurrence).exists():return 'MCM'
        require(ProgressReview.objects.filter(pk=occurrence).exists(),'Unknown isolated occurrence.')
        return 'PR'

    def canonical(self,op,stage):
        require(op['mailbox'].casefold()==ORGANIZER.casefold(),'Production job resolved an unapproved organizer.')
        actions={'discover':'discover','create':'create','verify':'verify','delete_verify':'verify','delete':'delete',
            'final_discover':'discover','final_verify':'verify','final_create':'recreate','final_promote':'promote',
            'teams_calendar':'calendar','teams_verify':'verify','teams_enable':'teams','teams_invite':'invite',
            'own_availability':'availability','final_conflicts':'availability',
            'teams_conflicts':'availability','teams_invite_conflicts':'availability'}
        require(stage in actions,'Unknown production operation stage.')
        action=actions[stage]
        if action=='calendar':return self.guard.request('calendar')
        if action=='availability':return self.guard.request(action,start=op['start'],end=op['end'])
        kind=self._kind(op)
        self.guard.register(op['identity'],kind,op['start'],op['end'])
        if op.get('finalisation'):
            self.guard.bind_finalisation(op['identity'],op['finalSubject'],op['finalStamp'])
        original=self.builder(op,stage)
        if action=='invite':
            expected={LEARNER.casefold()}|({MANAGER.casefold()} if kind=='PR' else set())
            require(set(op['attendees'])==expected and len(op['attendees'])==len(expected),'Production recipient mismatch.')
        result=self.guard.request(action,op['identity'],op.get('eventId') or None)
        require(original['method']==result['method'],'Test bridge cannot change a production HTTP method.')
        if original.get('headers',{}).get('If-Match'):
            require(original['headers']['If-Match']==result['headers']['If-Match'],'Production/guard ETag mismatch.')
        # Body headers must come from the corrected real application serializer,
        # rather than being supplied incidentally by the test-only builder.
        if 'body' in result:result['headers'].pop('Content-Type',None)
        return result

    @staticmethod
    def product_event(event):
        event=deepcopy(event)
        if isinstance(event.get('subject'),str) and event['subject'].startswith(PREFIX):
            event['subject']=event['subject'][len(PREFIX):]
        return event

    def batch(self,jobs):
        from personal_calendar import graph_holds
        self.calls.append([stage for op,stage in jobs])
        # Scope is one synchronous worker invocation. No concurrent production
        # code exists in this standalone isolated process.
        with patch.object(graph_holds,'request',side_effect=self.canonical):
            responses=self.writer.batch(jobs)
        for (op,stage),response in zip(jobs,responses):
            body=response.get('body')
            if not isinstance(body,dict):continue
            exact_reads={}
            if stage in ('own_availability','final_conflicts','teams_conflicts','teams_invite_conflicts') and response['status']==200:
                values=[];ledger=self.guard.snapshot()
                for event in body['value']:
                    eid=event.get('id')
                    if eid in ledger['events']:
                        identity=ledger['events'][eid]['operation']
                        exact=self.transport.send(self.guard.request('verify',identity,eid))
                        require(exact['status']==200,'Own-event availability identity could not be verified.')
                        exact_reads[eid]=exact
                        event=exact['body']
                    values.append(self.product_event(event))
                body['value']=values
            elif 'value' in body:body['value']=[self.product_event(v) for v in body['value']]
            elif body.get('id'):response['body']=self.product_event(body)
            # Test-owned events only. Preserve the exact versions and selected
            # verification properties BEFORE cleanup overwrites guard proofs.
            # No unrelated events, body/description, token or HTTP credentials.
            from controlled_graph_guard import EVENT_FIELDS,OP_PROPERTY,RUN_PROPERTY,FINAL_PROPERTY
            from personal_calendar.integration_diagnostics import metadata
            candidates=body.get('value',[]) if 'value' in body else [response.get('body',{})]
            ledger=self.guard.snapshot()
            for event in candidates if isinstance(candidates,list) else []:
                if not isinstance(event,dict):continue
                registered=ledger['events'].get(event.get('id'),{})
                if registered.get('operation')!=op['identity']:continue
                selected={key:deepcopy(event[key]) for key in EVENT_FIELDS.split(',')+['@odata.etag'] if key in event}
                if isinstance(selected.get('organizer'),dict):
                    selected['organizer']={'emailAddress':{'address':selected['organizer'].get('emailAddress',{}).get('address')}}
                if isinstance(selected.get('attendees'),list):
                    selected['attendees']=[{'type':v.get('type'),'emailAddress':{'address':v.get('emailAddress',{}).get('address')}}
                        for v in selected['attendees']]
                if isinstance(selected.get('onlineMeeting'),dict):
                    selected['onlineMeeting']={key:value for key,value in selected['onlineMeeting'].items() if key=='joinUrl'}
                selected['singleValueExtendedProperties']=[deepcopy(p) for p in event.get('singleValueExtendedProperties',[])
                    if p.get('id') in (OP_PROPERTY,RUN_PROPERTY,FINAL_PROPERTY)]
                self.response_fixtures.append({'operationId':op['identity'],'stage':stage,'expectedEtag':op.get('etag'),
                    'source':'guarded_exact_GET' if event.get('id') in exact_reads else 'production_batch_response',
                    'parentRequestId':metadata(response)['requestId'],
                    **metadata(exact_reads.get(event.get('id'),response)),'event':selected})
            self.response_fixtures=self.response_fixtures[-100:]
        return responses
