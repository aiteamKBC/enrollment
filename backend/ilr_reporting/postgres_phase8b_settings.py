"""Authenticated Phase 8B rehearsal on the identity-checked disposable DB only."""
import os

from .postgres_phase7_settings import *  # noqa: F401,F403

INSTALLED_APPS = [*INSTALLED_APPS, 'django.contrib.sessions', 'curriculum_api']
MIDDLEWARE = [
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
]
DATABASE_ROUTERS = ['learner_api.routers.EnrolmentRouter']
ILR_REFERENCE_ALLOCATION_ENABLED = os.environ.get('ILR_PHASE8B_ALLOCATOR') == '1'
if os.environ.get('ILR_PHASE8B_REPORTING') == '0':
    ILR_TEMPLATE_PERSISTENCE_ENABLED = False
    ILR_LEARNER_PERSISTENCE_ENABLED = False
    ILR_PHASE4B_PERSISTENCE_ENABLED = False
    ILR_PHASE5_QA_ENABLED = False
    ILR_PHASE6_DIAGNOSTIC_XML_ENABLED = False
    ILR_PHASE7_BATCH_ENABLED = False
