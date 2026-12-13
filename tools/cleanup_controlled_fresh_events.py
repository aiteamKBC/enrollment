"""Cleanup only the new authorized run; never retry acceptance/event creation."""
import json
from datetime import datetime,timezone
from controlled_live_probe import connection,FOLDER
from controlled_graph_live_transport import network_boundary
from controlled_graph_guard import require


def main():
    with network_boundary():
        transport=connection(stop_on_error=True);guard=transport.guard;data=guard.snapshot()
        retry=data['activeRetry']['uuid'];require(data['cleanup'] and data.get('halted'),'Expected stopped fresh run.')
        report={'freshRunUuid':retry,'status':'cleanup_only','createdServerAcknowledgements':2,'operations':{}}
        for identity,op in data['operations'].items():
            if op.get('retryUuid')!=retry:continue
            result=transport.send(guard.request('discover',identity))
            require(result['status']==200,'Exact fresh discovery did not succeed.')
            values=result['body']['value'];require(len(values)==1,'Expected exactly one fresh owned event.')
            eid=values[0]['id']
            # Discovery has passed full run/operation/owner/subject/interval and
            # attendee checks; obtain a fresh exact-ID ETag before DELETE too.
            transport.send(guard.request('verify',identity,eid))
            response=transport.send(guard.request('delete',identity,eid))
            require(response['status'] in (204,404),'Exact DELETE was not acknowledged.')
            response=transport.send(guard.request('verify',identity,eid))
            require(response['status']==404 and guard.snapshot()['events'][eid]['deleted'],'Exact deletion not verified.')
            report['operations'][identity]={'eventId':eid,'kind':op['kind'],'start':op['start'],'end':op['end'],'deletedVerified':True}
        report['newRunCleanupVerified']=guard.retry_cleanup_verified()
        report['historicalCleanupVerified']=guard.cleanup_verified()
        report['creationAttempts']=guard.snapshot()['createAttempts']
        report['counts']=transport.counts;report['oauthRequests']=transport.client.metrics['tokenRequests']
        report['diagnostics']=transport.diagnostics.name
        path=FOLDER/('fresh-cleanup-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')+'.json')
        path.write_text(json.dumps(report,indent=2),encoding='utf-8')
        print(json.dumps({k:v for k,v in report.items() if k!='operations'},indent=2))


if __name__=='__main__':main()
