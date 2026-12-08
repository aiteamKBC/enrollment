from enrollment_service.settings_test import *

TEST_RUNNER = 'personal_calendar.test_runner.CalendarRunner'
# Legacy SQLite cannot enforce a cross-schema FK to enrolment.Created_users.
# The normalized-storage path is tested separately on isolated real PostgreSQL.
PERSONAL_CALENDAR_OCCURRENCE_STORAGE = False
