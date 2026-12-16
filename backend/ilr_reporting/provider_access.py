"""Administrator access for ILR reporting, independent of rollout assignments."""
import functools

from django.http import JsonResponse



def is_reporting_admin(request):
    account = getattr(request, 'login_account', None)
    if (account is not None and getattr(account, 'is_active', False)
            and getattr(account, 'role', None) == 'admin'):
        return True
    user = getattr(request, 'user', None)
    return bool(user is not None and getattr(user, 'is_authenticated', False)
                and getattr(user, 'is_active', False)
                and getattr(user, 'is_superuser', False))


def is_bootstrap_admin(request):
    """Keep the existing provider-approval API's administrator gate."""
    return is_reporting_admin(request)


def ilr_administrator_required(view):
    """Require an administrator on every ILR reporting administration route."""
    @functools.wraps(view)
    def wrapped(request, *args, **kwargs):
        if not is_reporting_admin(request):
            return JsonResponse({'error': 'ILR administrator permission required'}, status=403)
        return view(request, *args, **kwargs)
    return wrapped
