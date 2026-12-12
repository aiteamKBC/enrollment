"""Bounded diagnostic metadata only; never retain Graph messages or event bodies."""
import re
from hashlib import sha256
from uuid import UUID


def code(value):
    return value if isinstance(value,str) and re.fullmatch(r'[A-Za-z][A-Za-z0-9_.-]{0,79}',value) else None


def request_id(value):
    if not isinstance(value,str) or len(value)!=36:return None
    try:return str(UUID(value))
    except ValueError:return None


def metadata(response, *, outer_headers=None):
    body=response.get('body');error=body.get('error') if isinstance(body,dict) else None
    error=error if isinstance(error,dict) else {}
    inner=error.get('innerError') or error.get('innererror') or {}
    inner=inner if isinstance(inner,dict) else {}
    fallback=response.get('graphDiagnostics') or {}
    fallback=fallback if isinstance(fallback,dict) else {}
    def identifier(name,key):
        for source in (response.get('headers'),inner,outer_headers):
            if isinstance(source,dict):
                values={str(k).casefold():v for k,v in source.items()}
                found=request_id(values.get(name))
                if found:return found
        return request_id(fallback.get(key))
    status=response.get('status')
    return {'httpStatus':status if type(status) is int and 100<=status<=599 else None,
        'graphErrorCode':code(error.get('code')) or code(fallback.get('graphErrorCode')),
        'requestId':identifier('request-id','requestId'),
        'clientRequestId':identifier('client-request-id','clientRequestId')}


def record_failure(op,stage,response,now,reason,retryable,*,effective_status=None):
    detail={}
    body=response.get('body')
    if isinstance(body,dict) and isinstance(body.get('value'),list):
        values=body['value'];own=[v for v in values if isinstance(v,dict) and v.get('id')==op.get('eventId')]
        observed=own[0].get('@odata.etag') if len(own)==1 else None
        expected=op.get('etag')
        detail={'coverageComplete':not bool(body.get('@odata.nextLink')),'matchingEventCount':len(own),
            'etagMatches':observed==expected if isinstance(observed,str) and observed and isinstance(expected,str) and expected else None,
            'expectedEtagHash':sha256(expected.encode()).hexdigest() if isinstance(expected,str) and 0<len(expected)<=512 else None,
            'observedEtagHash':sha256(observed.encode()).hexdigest() if isinstance(observed,str) and 0<len(observed)<=512 else None}
    op['lastFailure']={'at':now.isoformat(),'stage':code(stage),**metadata(response),
        'reason':code(reason),'effectiveStatus':effective_status,
        'retryable':bool(retryable),'terminal':op.get('stage')=='failed',
        'nextAttemptAt':op.get('nextAttemptAt'),'validationContext':detail}


def record_attempt(op,stage,response,now):
    failure=op.get('lastFailure') or {}
    op['lastAttempt']={'at':now.isoformat(),'stage':code(stage),**metadata(response),
        'resultingStage':code(op.get('stage')),'hasOperationTeamsUrl':bool(op.get('teamsUrl')),
        'error':code(op.get('error')),
        'retryable':bool(failure.get('retryable')) if failure.get('at')==now.isoformat() else False}
