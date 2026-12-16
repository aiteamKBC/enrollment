"""No database connection or application startup side effects for API contract tests."""
SECRET_KEY = 'synthetic-ilr-contract-tests-only'
INSTALLED_APPS = ['django.contrib.auth', 'django.contrib.contenttypes',
                  'programme_suitability', 'learner_api', 'login', 'enrolment_api',
                  'read_models', 'coach_api']
DATABASES = {alias: {'ENGINE': 'django.db.backends.dummy'} for alias in ('default', 'enrolment')}
ROOT_URLCONF = 'ilr_reporting.isolation_urls'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
USE_TZ = True
