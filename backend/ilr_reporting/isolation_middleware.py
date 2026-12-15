"""Synthetic identity for localhost-only Phase 2B browser rehearsal."""
from types import SimpleNamespace


class SyntheticStaffMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.user = SimpleNamespace(
            is_authenticated=True, is_active=True, is_staff=True, is_superuser=True,
            pk='synthetic-ilr-phase2b-admin',
        )
        return self.get_response(request)
