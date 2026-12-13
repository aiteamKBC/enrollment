"""Explicit current-Manager authority, independent of staff portal preview access."""
import json
from functools import wraps
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from django.db import DatabaseError
from login.sessions import authenticate_request
from . import manager_review as manager


def manager_only(view):
    @wraps(view)
    def wrapped(request,*args,**kwargs):
        if not manager.enabled():return JsonResponse({'enabled':False,'required':False,'review':None},status=200 if request.method=='GET' else 409)
        try:
            account=authenticate_request(request)
            if not manager.account_valid(account):return JsonResponse({'error':'Not found.'},status=404)
            return view(request,*args,**kwargs)
        except PermissionError:return JsonResponse({'error':'Not found.'},status=404)
        except (ValueError,KeyError,TypeError) as exc:return JsonResponse({'error':str(exc) or 'Reload the schedule.'},status=409)
        except DatabaseError:return JsonResponse({'error':'Schedule review storage is unavailable. Please retry.'},status=503)
    return wrapped


@never_cache
@require_http_methods(['GET'])
@manager_only
def manager_queue(request):
    return JsonResponse(manager.queue(request.login_account))


@never_cache
@csrf_protect
@require_http_methods(['GET','POST'])
@manager_only
def manager_schedule(request,kind,learner_id):
    account=request.login_account
    if request.method=='GET':return JsonResponse(manager.review(kind,learner_id,account))
    body=json.loads(request.body)
    if not isinstance(body,dict):raise ValueError('Provide a schedule review object.')
    action=body.get('action')
    if action=='confirm':return JsonResponse(manager.confirm(kind,learner_id,account,body))
    if action=='reschedule':return JsonResponse(manager.reschedule(kind,learner_id,account,body),status=202)
    if action=='availability':
        from . import service,on_demand
        manager.learner_for(account,kind,learner_id)
        data=service.build(kind,learner_id);manager.validate(manager.current(kind,learner_id),data)
        return JsonResponse(on_demand.fetch(manager.pr_context(data),kind,learner_id,str(account.pk)))
    if action=='preview':
        plan,availability=manager.preview(kind,learner_id,account,body.get('recurring'))
        return JsonResponse({'plan':plan,'availability':availability})
    raise ValueError('Choose Confirm Schedule or Reschedule.')


class ManagerReviewMiddleware:
    """Server-side mutation gate. Reads, authentication and support stay usable."""
    def __init__(self,get_response):self.get_response=get_response
    def __call__(self,request):return self.get_response(request)
    def process_view(self,request,view_func,view_args,view_kwargs):
        if not manager.enabled() or request.method in ('GET','HEAD','OPTIONS'):return None
        path=request.path_info
        if path.startswith(('/login_api/','/learner_api/manager-meeting-review/','/learner_api/support/')):return None
        account=getattr(request,'login_account',None)
        if not manager.account_valid(account):return None
        try:
            learner_id=view_kwargs.get('learner_id',view_kwargs.get('pk'))
            if learner_id is not None:
                try:value=manager.review(view_kwargs.get('kind','apprenticeship'),int(learner_id),account)
                except PermissionError:return JsonResponse({'error':'Not found.'},status=404)
                required=value.get('required',False)
            else:required=manager.queue(account).get('review') is not None
            if required:return JsonResponse({'error':'Confirm or reschedule the current Progress Review schedule first.',
                'code':'manager_schedule_review_required'},status=409)
        except (ValueError,DatabaseError):return JsonResponse({'error':'The required schedule review could not be checked.'},status=503)
        return None
