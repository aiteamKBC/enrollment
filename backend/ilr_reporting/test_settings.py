"""No database connection or application startup side effects for API contract tests."""
SECRET_KEY = 'synthetic-ilr-contract-tests-only'
INSTALLED_APPS = ['django.contrib.auth', 'django.contrib.contenttypes', 'programme_suitability']
DATABASES = {'default': {'ENGINE': 'django.db.backends.dummy'}}
ROOT_URLCONF = 'ilr_reporting.isolation_urls'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
USE_TZ = True
ILR_TEMPLATE_PERSISTENCE_ENABLED = False
