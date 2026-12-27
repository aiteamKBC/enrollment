"""Disposable two-connection final-seat check. Never loads application .env."""
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import threading
import time
import uuid
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    # A background curriculum cache warm is unrelated to the seat race and
    # would open another connection before this disposable schema exists.
    os.environ['CURRICULUM_WARM'] = 'false'
    from django.conf import settings
    from django.db.backends.signals import connection_created
    from programme_suitability.test_runner import refused
    assert all(value['ENGINE'] == 'django.db.backends.sqlite3' and value['NAME'] == ':memory:'
               for value in settings.DATABASES.values())
    socket.create_connection = socket.socket.connect = socket.socket.connect_ex = refused
    root = Path(__file__).resolve().parents[2] / '.cache'
    root.mkdir(exist_ok=True)
    directory = root / f'allocation-concurrency-{uuid.uuid4().hex}'
    assert directory.resolve().is_relative_to(root.resolve())
    os.mkdir(directory)
    try:
        settings.DATABASES['default'] = {
            'ENGINE': 'django.db.backends.sqlite3', 'NAME': str(directory / 'default.sqlite3'),
            'OPTIONS': {'timeout': 2},
        }
        def attach(sender, connection, **_kwargs):
            if connection.alias == 'default':
                connection.connection.execute('ATTACH DATABASE ? AS Coach', [str(directory / 'coach.sqlite3')])
        connection_created.connect(attach, weak=False)
        import django
        django.setup()
        from django.db import connection, connections, OperationalError, transaction
        from django.utils import timezone
        from decimal import Decimal
        from learner_api.models import EnrolmentUser, LearnerProfile
        from programme_suitability.catalog_models import (
            CatalogProgramme, CatalogCohort, CatalogGroup, CatalogKsb, CatalogModule,
            CatalogModuleRevision, CatalogDelivery,
        )
        from programme_suitability.models import Assessment, CohortGroupPool, CohortGroupAllocation, CohortGroupAllocationEvent
        from programme_suitability.configuration import defaults
        from programme_suitability.allocation_service import _assign, submit_onboarding
        # This fixture tests the seat race, not cross-schema foreign keys.
        # Keep every synthetic record in one shared SQLite file so both worker
        # connections see the same allocations without attached-file locks.
        EnrolmentUser._meta.db_table = 'Created_users'
        LearnerProfile._meta.db_table = 'learners'
        connection.features.can_return_columns_from_insert = False
        CatalogGroup._meta.get_field('local_skills_coach').db_constraint = False
        CatalogDelivery._meta.get_field('local_tutor').db_constraint = False
        with connection.schema_editor() as editor:
            for model in (EnrolmentUser, LearnerProfile, CatalogProgramme, CatalogCohort, CatalogGroup,
                          CatalogKsb, CatalogModule, CatalogModuleRevision, CatalogDelivery,
                          Assessment, CohortGroupPool, CohortGroupAllocation, CohortGroupAllocationEvent):
                editor.create_model(model)
        with connection.cursor() as cursor:
            cursor.execute("CREATE TABLE Coach.coach_calendar_event (id INTEGER PRIMARY KEY, learner_id INTEGER NOT NULL, learner_email TEXT NOT NULL DEFAULT '', owner_email TEXT NOT NULL DEFAULT '', status TEXT NOT NULL)")
            cursor.execute("CREATE TABLE learner_coach_assignments (id INTEGER PRIMARY KEY AUTOINCREMENT, learner_id BIGINT NOT NULL UNIQUE, mode VARCHAR(16) NOT NULL, staff_id CHAR(32), group_id CHAR(32), booking_review_required BOOLEAN NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 1, history TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
            cursor.execute("CREATE TABLE coach_directory_configurations (id INTEGER PRIMARY KEY AUTOINCREMENT, directory_id BIGINT NOT NULL UNIQUE, staff_id CHAR(32) NOT NULL UNIQUE, internal_first_session_enabled BOOLEAN NOT NULL DEFAULT 0, updated_at TEXT NOT NULL)")
            cursor.execute("CREATE TABLE external_first_session_bookings (id INTEGER PRIMARY KEY AUTOINCREMENT, learner_id BIGINT NOT NULL UNIQUE, staff_id CHAR(32) NOT NULL, directory_id BIGINT NOT NULL, business_id VARCHAR(255) NOT NULL, service_id VARCHAR(255) NOT NULL, booking_staff_id VARCHAR(255) NOT NULL, appointment_id VARCHAR(255) NOT NULL DEFAULT '', status VARCHAR(24) NOT NULL, start_at TEXT, end_at TEXT, meeting_link VARCHAR(1000) NOT NULL DEFAULT '', last_checked_at TEXT, history TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
        programme = CatalogProgramme.objects.create(
            name='Marketing Executive Level 4', code='PROG-ME-L4', level=4,
            total_cost=Decimal('6000'), epa_cost=Decimal('500'), status='active')
        cohort = CatalogCohort.objects.create(
            programme=programme, name='February 2027', start_date='2027-02-01',
            training_end_date='2028-01-31', epa_unit='months')
        module = CatalogModule.objects.create(programme=programme, name='Shared module', weeks=1)
        revision = CatalogModuleRevision.objects.create(
            module=module, number=1, name=module.name, weeks=1, ksbs=[], weekly_topics=[])
        groups = []
        for number in (1, 2):
            group = CatalogGroup.objects.create(cohort=cohort, name=f'G{number}',
                                                maximum_capacity=1, allocation_priority=number,
                                                allocation_enabled=True, accept_new_learners=True,
                                                occupancy_verified_at=timezone.now(),
                                                occupancy_verification_evidence='Synthetic empty group checked',
                                                occupancy_verified_members=[])
            CatalogDelivery.objects.create(group=group, module=module, module_revision=revision,
                                           start_date='2027-02-01')
            groups.append(group)
        CohortGroupPool.objects.create(
            programme_id=str(programme.pk), cohort_id=str(cohort.pk),
            verified_members={str(group.pk): [] for group in groups},
            verified_at=timezone.now(), verification_evidence='Isolated synthetic roster')
        for learner_id in (99101, 99102):
            EnrolmentUser.all_learners.using('default').create(
                id=learner_id, programme=programme.name, cohort=cohort.name, group='',
                learner_type='apprenticeship', programme_status='Onboarding', onboarding_status='Not started')
            Assessment.objects.create(
                learner_id=learner_id, learner_kind='apprenticeship',
                configuration_version=1, configuration=defaults(), pathway='marketing',
                selected_programme='ME_L4', confirmed_at=timezone.now(), selection_confirmed_at=timezone.now(),
                review={'programmeAssignment': {'status': 'APPLIED', 'cohortId': str(cohort.pk),
                                                'cohortName': cohort.name}})
        with patch('programme_suitability.your_modules.published_layout', return_value=(None, None)):
            for learner_id in (99101, 99102):
                submitted = submit_onboarding(learner_id, today=__import__('datetime').date(2027, 1, 15))
                assert submitted.status == 'awaiting_group', submitted
        submitted_events = CohortGroupAllocationEvent.objects.count()
        barrier = threading.Barrier(2)
        errors = []
        def approve(learner_id):
            try:
                barrier.wait(timeout=5)
                for attempt in range(12):
                    try:
                        with transaction.atomic(using='default'):
                            row = Assessment.objects.using('default').select_for_update().get(learner_id=learner_id)
                            source = EnrolmentUser.all_learners.using('default').select_for_update().get(pk=learner_id)
                            current = CatalogCohort.objects.using('default').get(pk=cohort.pk)
                            _assign(row, source, current, actor='synthetic-assessor', reason='Concurrent approval')
                        return
                    except OperationalError:
                        if attempt == 11:
                            raise
                        time.sleep(0.04)
            except Exception as exc:
                errors.append(repr(exc))
            finally:
                connections.close_all()
        threads = [threading.Thread(target=approve, args=(pk,)) for pk in (99101, 99102)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=15)
        assert not any(thread.is_alive() for thread in threads)
        assert not errors, errors
        placements = list(CohortGroupAllocation.objects.filter(status='assigned').values_list('group_id', 'seat'))
        assert sorted(placements) == sorted((str(group.pk), 1) for group in groups), placements
        assert CohortGroupAllocationEvent.objects.count() == submitted_events + 2
        print(json.dumps({'assigned': len(placements), 'groups': len({group for group, _ in placements})}))
        connections.close_all()
    finally:
        try:
            from django.db import connections
            connections.close_all()
        except Exception:
            pass
        assert directory.resolve().is_relative_to(root.resolve())
        shutil.rmtree(directory)


if __name__ == '__main__':
    main()
