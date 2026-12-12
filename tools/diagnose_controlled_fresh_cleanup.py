"""Read only the fresh run's exact operation markers after an identity failure."""
import json
from datetime import datetime,timezone
from controlled_live_probe import connection,FOLDER
from controlled_graph_live_transport import network_boundary
from controlled_graph_guard import SafetyViolation,require


def main():
    with network_boundary():
        transport=connection(stop_on_error=True);guard=transport.guard;data=guard.snapshot()
        retry=data['activeRetry']['uuid'];require(data['cleanup'],'Only cleanup diagnostics allowed.')
        report={'freshRunUuid':retry,'status':'read_only_identity_diagnosis','operations':{}}
        for identity,op in data['operations'].items():
            if op.get('retryUuid')!=retry:continue
            try:transport.send(guard.request('discover',identity))
            except SafetyViolation:pass
            current=guard.snapshot()['operations'][identity]
            report['operations'][identity]={'kind':current['kind'],'start':current['start'],'end':current['end'],
                'validationFailures':current.get('validationFailures',[])}
        report['counts']=transport.counts;report['diagnostics']=transport.diagnostics.name
        report['oauthRequests']=transport.client.metrics['tokenRequests']
        path=FOLDER/('fresh-identity-diagnosis-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')+'.json')
        path.write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report,indent=2))


if __name__=='__main__':main()
