"""Read-first reconciliation for the conditional five-attempt retry approval.

No event creation or invitation path. Exact cleanup only if discovery finds
an owned run event. Previous evidence is retained, never overwritten.
"""
from datetime import datetime,timezone
from hashlib import sha256
import json
import shutil

from controlled_live_probe import connection,FOLDER
from controlled_graph_guard import BASE,require
from controlled_graph_live_transport import network_boundary

OPERATIONS={'c08c3212-bf92-5677-a3e7-409f470a838d','f23daef0-ec49-5c56-9489-b6e7767184e9'}


def main():
    before=(FOLDER/'ledger.json').read_bytes()
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')
    archive=FOLDER/('ledger-before-retry-'+stamp+'.json')
    require(not archive.exists(),'Refusing to overwrite history.')
    archive.write_bytes(before)
    report={'status':'reconciling','previousLedgerSha256':sha256(before).hexdigest(),
        'archive':archive.name,'observations':{},'newCreationAttempts':0}
    path=FOLDER/('retry-reconciliation-'+stamp+'.json')
    transport=None
    try:
        with network_boundary():
            transport=connection();guard=transport.guard
            data=guard.snapshot()
            require(data['runUuid']=='7533cb2b-c0d3-421f-b80a-7bbd1629ac28'
                and set(data['operations'])==OPERATIONS and data['createAttempts']==2,'Original run identity/attempt count mismatch.')
            guard.begin_cleanup()
            requests=[]
            for identity in sorted(OPERATIONS):
                for action in ('discover','coverage'):
                    requests.append({'id':str(len(requests)),**guard.request(action,identity)})
            result=transport.send({'method':'POST','url':BASE+'/$batch','body':{'requests':requests}})
            require(result['status']==200,'Reconciliation HTTP envelope failed.')
            require(all(v['status']==200 for v in result['body']['responses']),'Reconciliation subrequest failed.')
            for identity in sorted(OPERATIONS):
                op=guard.snapshot()['operations'][identity]
                report['observations'][identity]={'discovery':op.get('discoveryProof'),'coverage':op.get('coverageProof')}
            # Only discovered, identity-verified run events can enter cleanup.
            for eid,event in guard.snapshot()['events'].items():
                if event.get('deleted'):continue
                identity=event['operation']
                response=transport.send(guard.request('verify',identity,eid))
                require(response['status'] in (200,404),'Exact event verification failed.')
                if response['status']==200:
                    response=transport.send(guard.request('delete',identity,eid))
                    require(response['status'] in (204,404),'Exact cleanup failed.')
                    transport.send(guard.request('verify',identity,eid))
                require(guard.snapshot()['events'][eid]['deleted'],'Exact event absence not verified.')
            for identity in sorted(OPERATIONS):
                if guard.snapshot()['operations'][identity]['creationState']=='uncertain':guard.reconcile_absent(identity)
            require(guard.cleanup_verified(),'Previous uncertainty has not been safely resolved.')
            report['status']='previous_attempts_reconciled';report['cleanupVerified']=True
    except Exception as exc:
        report['status']='stopped_before_retry_writes';report['errorType']=type(exc).__name__
        raise
    finally:
        if transport:
            report['counts']=transport.counts;report['diagnostics']=transport.diagnostics.name
            report['oauthRequests']=transport.client.metrics['tokenRequests']
            report['creationAttempts']=transport.guard.snapshot()['createAttempts']
            report['cleanupVerified']=transport.guard.cleanup_verified()
        path.write_text(json.dumps(report,indent=2),encoding='utf-8')
        print(json.dumps(report,indent=2))


if __name__=='__main__':main()
