"""Reconcile this approved run only; no creates, promotion or invitations."""
import json
from controlled_live_probe import connection,FOLDER
from controlled_graph_live_transport import network_boundary
from controlled_graph_guard import BASE,require


def main():
    with network_boundary():
        transport=connection();guard=transport.guard;guard.begin_cleanup()
        identities=list(guard.snapshot()['operations'])
        require(len(identities)<=4,'Unexpected run size.')
        requests=[{'id':str(i),**guard.request('discover',identity)} for i,identity in enumerate(identities)]
        result=transport.send({'method':'POST','url':BASE+'/$batch','body':{'requests':requests}})
        require(result['status']==200,'Exact run reconciliation failed.')
        matches={identities[int(v['id'])]:len(v.get('body',{}).get('value',[])) for v in result['body']['responses'] if v['status']==200}
        require(len(matches)==len(identities),'Some exact discovery reads failed.')
        for eid,event in guard.snapshot()['events'].items():
            if event.get('deleted'):continue
            identity=event['operation']
            response=transport.send(guard.request('verify',identity,eid))
            if response['status']==200:
                response=transport.send(guard.request('delete',identity,eid))
                require(response['status'] in (204,404),'Exact cleanup failed.')
                transport.send(guard.request('verify',identity,eid))
            require(guard.snapshot()['events'][eid]['deleted'],'Exact absence not verified.')
        report={'guardRunUuid':guard.snapshot()['runUuid'],'matches':matches,'knownEvents':len(guard.snapshot()['events']),
            'counts':transport.counts,'oauthRequests':transport.client.metrics['tokenRequests'],
            'cleanupVerified':guard.cleanup_verified(),'creationAttempts':guard.snapshot()['createAttempts'],
            'note':'No budget refund or uncertainty reset. Empty discovery alone never proves lost-POST absence.'}
        (FOLDER/'reconciliation.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        print(json.dumps(report,indent=2))


if __name__=='__main__':main()
