"""Reuse read-only work inside one contract request/job; never across requests."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps

_reads = ContextVar('contract_request_reads', default=None)


@contextmanager
def scope():
    if _reads.get() is not None:
        yield
        return
    token = _reads.set({})
    try:
        yield
    finally:
        _reads.reset(token)


def once(function):
    @wraps(function)
    def read(*args, **kwargs):
        cache = _reads.get()
        if cache is None:
            return function(*args, **kwargs)
        key = (function, args, tuple(sorted(kwargs.items())))
        if key not in cache:
            cache[key] = function(*args, **kwargs)
        return cache[key]
    return read


@once
def bound_version(version_id):
    """Immutable template data, shared only within the current request."""
    from enrolment_api.document_templates.models import TemplateVersion
    return TemplateVersion.objects.using('enrolment').get(pk=version_id,
        document_key='contract-of-services')
