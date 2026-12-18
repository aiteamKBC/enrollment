"""Two real SQLite connections contend for one guest-delivery seat.

No dotenv, hosted database or application server is used. PostgreSQL row-lock
semantics still require a PostgreSQL rehearsal before deployment.
"""
import json
import os
from pathlib import Path
import sqlite3
import sys
import threading
import time
import uuid


def main():
    os.environ['DJANGO_SETTINGS_MODULE'] = 'programme_suitability.test_settings'
    sys.argv.append('test')  # Disable app startup cache warming in this fixture.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import django
    django.setup()
    from django.conf import settings
    from django.db import connections, connection, OperationalError
    from django.db.backends.signals import connection_created
    from django.test import RequestFactory
    from types import SimpleNamespace
    from datetime import date
    from programme_suitability.test_runner import SuitabilityRunner
    from programme_suitability.test_approved_plan import ApprovedPlanTests
    from programme_suitability.catalog_models import CatalogDelivery
    from programme_suitability.models import Assessment, SuitabilityRplReport
    from programme_suitability.allocation_service import submit_onboarding
    from programme_suitability.rpl_review import catalogue_baseline
    from programme_suitability.rpl_report import _save_report, ReportInputError
    from programme_suitability.test_rpl_report import base_payload
    from programme_suitability.approved_plan import guest_members
    from learner_api.models import LearnerProfile, EnrolmentUser
    assert all(c['ENGINE'] == 'django.db.backends.sqlite3' and c['NAME'] == ':memory:'
               for c in settings.DATABASES.values())
    SuitabilityRunner(verbosity=0).setup_databases()
    settings.ENROLMENT_PROGRAMME_SOURCE = 'catalogue'
    case = ApprovedPlanTests(); case.setUp()
    home, delivery, selection = case.marketing_alternative()
    group = delivery.group
    group.refresh_from_db()
    group.maximum_capacity = 1; group.save()
    jobs = []
    for identifier in (case.source.pk, case.source.pk + 1):
        if identifier != case.source.pk:
            source = case.make_learner(identifier)
            row = Assessment.objects.create(learner_id=identifier, learner_kind='apprenticeship',
                configuration_version=1, configuration=case.row.configuration, pathway=case.row.pathway,
                selected_programme=case.row.selected_programme, confirmed_at=case.row.confirmed_at,
                selection_confirmed_at=case.row.selection_confirmed_at,
                review={'programmeAssignment': case.row.review['programmeAssignment'],
                    'yourModulesProposal': case.snapshot['proposedPlan'], 'allocationStatus': {'status': 'provisional'}})
            LearnerProfile.objects.create(enrolment_id=identifier, email=f'isolated-{identifier}@example.invalid', programme=case.programme.name,
                programme_id=str(case.programme.pk), cohort=case.cohort.name, cohort_id=str(case.cohort.pk))
            submit_onboarding(identifier, today=date(2027, 1, 15))
        else:
            source, row = case.source, case.row
        case.source, case.row = source, row
        case.snapshot['trainingPlan'] = catalogue_baseline('apprenticeship', identifier)
        payload = base_payload(relevantPriorLearning=True, reductionJustified=True, reductions=[case.reduction()],
            deliverySelections=selection)
        draft = case.save(payload)
        calculation = draft.source_versions['rplAssessment']
        reviewed = {**payload, 'revision': draft.revision,
            'financialReduction': calculation['suggestedDiscount'],
            'financialContext': calculation['contextKey']}
        draft = case.save(reviewed)
        jobs.append((identifier, {**reviewed, 'revision': draft.revision, 'finalise': True}))
    case.doCleanups()
    root = Path(__file__).resolve().parents[2] / '.cache'
    directory = root / ('approved-plan-concurrency-' + uuid.uuid4().hex)
    assert directory.resolve().is_relative_to(root.resolve())
    directory.mkdir()
    for schema in ('main', 'enrolment', 'Learner', 'curriculum', 'login'):
        with sqlite3.connect(directory / (schema + '.sqlite3')) as destination:
            connection.connection.backup(destination, name=schema)
    connections.close_all()
    # Django deliberately ignores close() for in-memory SQLite connections.
    connections['default'].connection.close()
    connections['default'].connection = None
    connections['default'].settings_dict['NAME'] = str(directory / 'main.sqlite3')
    connections['default'].settings_dict['OPTIONS'] = {'timeout': 2}
    def attach(sender, connection, **kwargs):
        if connection.alias == 'default':
            connection.features.can_return_columns_from_insert = False
            for schema in ('enrolment', 'Learner', 'curriculum', 'login'):
                connection.connection.execute(f'ATTACH DATABASE ? AS "{schema}"', [str(directory / (schema + '.sqlite3'))])
    connection_created.connect(attach, weak=False)
    barrier = threading.Barrier(2)
    outcomes, unexpected = [], []
    def worker(identifier, payload):
        barrier.wait()
        for attempt in range(10):
            try:
                source = EnrolmentUser.all_learners.using('default').get(pk=identifier)
                row = Assessment.objects.using('default').get(learner_id=identifier)
                request = RequestFactory().put('/')
                request.login_account = SimpleNamespace(pk=9, id=9, role='admin', display_name='Test Assessor')
                _save_report(request, source, 'apprenticeship', case.context, row, payload)
                outcomes.append('approved'); break
            except OperationalError as exc:
                if 'locked' not in str(exc).lower():
                    unexpected.append(type(exc).__name__ + ': ' + str(exc)); break
                time.sleep(.05 * (attempt + 1))
            except ReportInputError as exc:
                outcomes.append('full' if 'full' in str(exc) else str(exc)); break
            except Exception as exc:
                unexpected.append(type(exc).__name__ + ': ' + str(exc)); break
        connections.close_all()
    threads = [threading.Thread(target=worker, args=job) for job in jobs]
    for thread in threads: thread.start()
    for thread in threads: thread.join(30)
    assert not any(t.is_alive() for t in threads), 'Concurrency fixture timed out'
    assert not unexpected, unexpected
    assert sorted(outcomes) == ['approved', 'approved'], outcomes
    assert SuitabilityRplReport.objects.filter(status='finalised').count() == 2
    assert guest_members(group.pk) == {}
    learners = list(EnrolmentUser.all_learners.exclude(learning_plan__isnull=True))
    assert len(learners) == 2
    assert all(learner.planned_hours == '236.26' for learner in learners)
    print(json.dumps({'outcomes': sorted(outcomes), 'finalisedReports': 2, 'guestSeats': 0,
                      'officialPlans': 2, 'assignedHours': '236.26 each',
                      'database': 'isolated file-backed SQLite', 'fixtureDirectory': str(directory)}))


if __name__ == '__main__':
    main()
