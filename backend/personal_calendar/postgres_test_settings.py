"""Explicitly isolated loopback PostgreSQL; never imports .env or live settings."""
import os
os.environ['CURRICULUM_WARM'] = '0'
os.environ['ENGLAND_HOLIDAY_AUTO_SYNC'] = '0'
from .test_settings import *

DATABASES = {'default': {'ENGINE':'django.db.backends.postgresql', 'HOST':'127.0.0.1', 'PORT':'55439',
    'NAME':'occurrence_isolated', 'USER':'postgres', 'PASSWORD':'', 'CONN_MAX_AGE':0}}
DATABASES['enrolment'] = {**DATABASES['default'], 'TEST':{'MIRROR':'default'}}
PERSONAL_CALENDAR_OCCURRENCE_STORAGE = True
TEST_RUNNER = 'personal_calendar.postgres_test_runner.OccurrenceRunner'
