"""After explicit human confirmation only: clean up exact retained manual-test IDs."""
import argparse
from datetime import datetime,timezone
from hashlib import sha256
import json
from controlled_live_probe import FOLDER,connection,production_disabled
from controlled_graph_guard import require,Guard
from controlled_graph_live_transport import network_boundary


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--report',required=True)
    parser.add_argument('--run-uuid',required=True)
    parser.add_argument('--execute-after-manual-confirmation',action='store_true')
    args=parser.parse_args();production_disabled()
    source=(FOLDER/args.report).resolve()
    require(source.parent==FOLDER.resolve(),'Report must be inside the acceptance evidence directory.')
    report=json.loads(source.read_text())
    require(report['status']=='awaiting_manual_participant_verification' and report['freshRunUuid']==args.run_uuid,
        'Only the explicitly retained successful run may be cleaned.')
    dump=FOLDER/report['isolatedDatabaseDump']
    require(dump.resolve().parent==FOLDER.resolve() and sha256(dump.read_bytes()).hexdigest()==report['databaseDumpSha256'],
        'Preserved isolated database evidence is required.')
    expected={v['eventId']:v['operationId'] for v in report['manualMeetings']}
    guard=Guard(FOLDER/'ledger.json');data=guard.snapshot()
    require(data['activeRetry']['uuid']==args.run_uuid and data['createAttempts']==report['creationAttempts'] and data['activeRetry']['cumulativeLimit'] in (9,11),'Unexpected active run/budget.')
    actual={eid:v['operation'] for eid,v in data['events'].items()
        if data['operations'][v['operation']].get('retryUuid')==args.run_uuid}
    require(expected==actual and len(actual)==2,'Exact two retained event identities must match.')
    if not args.execute_after_manual_confirmation:
        print(json.dumps({'mode':'plan_only_zero_Graph','runUuid':args.run_uuid,'exactEventIds':list(actual)},indent=2));return
    result={'runUuid':args.run_uuid,'events':[]}
    with network_boundary():
        transport=connection(stop_on_error=True);guard=transport.guard;guard.begin_cleanup()
        try:
            for eid,op in actual.items():
                if not guard.snapshot()['events'][eid].get('deleted'):
                    verified=transport.send(guard.request('verify',op,eid))
                    if verified['status']==200:
                        removed=transport.send(guard.request('delete',op,eid))
                        require(removed['status'] in (204,404),'Exact delete not acknowledged.')
                        transport.send(guard.request('verify',op,eid))
                require(guard.snapshot()['events'][eid].get('deleted'),'Exact absence not verified.')
                result['events'].append({'eventId':eid,'absenceVerified':True})
            result['newRunCleanupVerified']=guard.retry_cleanup_verified()
            result['historicalUncertaintyResolved']=False
        finally:
            result['diagnostics']=transport.diagnostics.name
            path=FOLDER/('manual-cleanup-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')+'.json')
            path.write_text(json.dumps(result,indent=2));print(json.dumps(result,indent=2))

if __name__=='__main__':main()
