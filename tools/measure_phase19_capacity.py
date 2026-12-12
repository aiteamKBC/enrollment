"""Synthetic acceptance capacity measurements on disposable loopback PostgreSQL.

Reuses existing isolated fixtures and mocked Graph. No dotenv/live access. Academic
resolution and teaching input use existing synthetic fixtures, so timings are NOT
full real-portal/Neon/Outlook latency. All subsequent ORM/ownership/hold logic runs.
"""
from pathlib import Path
from copy import deepcopy
from uuid import uuid4,uuid5
import json
import os
import socket
import sys
import time
import tracemalloc
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
os.environ['DJANGO_SETTINGS_MODULE']='personal_calendar.postgres_test_settings'
os.environ['CURRICULUM_WARM']='0'
os.environ['ENGLAND_HOLIDAY_AUTO_SYNC']='0'
original_connect=socket.socket.connect
def local_only(sock,address):
    if not isinstance(address,tuple) or address[0] not in ('127.0.0.1','::1') or address[1]!=55439:
        raise AssertionError('Only dedicated isolated PostgreSQL networking is allowed.')
    return original_connect(sock,address)
socket.socket.connect=local_only

import django
django.setup()
from django.core.management import call_command
from django.db import connections,connection
from django.test import TransactionTestCase,override_settings
from django.test.utils import CaptureQueriesContext
from personal_calendar import test_manager_review as fixture,manager_review as manager,holds
from personal_calendar.models import MeetingReservation


@override_settings(PERSONAL_CALENDAR_RESERVATIONS_ENABLED=True,
    PERSONAL_CALENDAR_OUTLOOK_HOLDS_ENABLED=True,PERSONAL_CALENDAR_MANAGER_REVIEW_ENABLED=True,
    DATABASE_ROUTERS=['learner_api.routers.EnrolmentRouter'])
class CapacityTests(TransactionTestCase):
    databases={'default','enrolment'}
    def setUp(self):
        # Direct fixture object assignment is single-connection setup. The
        # measured application operations use the actual production router.
        with override_settings(DATABASE_ROUTERS=[]):fixture.ManagerTests.setUp(self)
    person=fixture.ManagerTests.person
    context=fixture.ManagerTests.context
    build=fixture.ManagerTests.build
    body=fixture.ManagerTests.body
    reserve=fixture.ManagerTests.reserve
    _fixture_teardown=fixture.ManagerTests._fixture_teardown
    authority=fixture.ManagerTests.authority

    def measure(self,operation):
        tracemalloc.start();began=time.perf_counter()
        try:
            with CaptureQueriesContext(connections['default']) as primary,CaptureQueriesContext(connections['enrolment']) as routed:
                value=operation()
            _,peak=tracemalloc.get_traced_memory()
            return value,{'milliseconds':round((time.perf_counter()-began)*1000,2),
                'sqlQueries':len(primary)+len(routed),'defaultQueries':len(primary),'enrolmentQueries':len(routed),
                'peakTracedKiB':round(peak/1024,1)}
        finally:tracemalloc.stop()

    def test_capacity(self):
        contexts={};rows=[];queues=[];workers=[]
        self.enterContext(patch('personal_calendar.academic.resolve',side_effect=lambda kind,learner_id,**kwargs:deepcopy(contexts[learner_id])))
        for index in range(100):
            if index:
                # Distinct eligible tutors prevent synthetic cross-learner slot
                # collisions. Same Manager, real per-learner catalogue records.
                with override_settings(DATABASE_ROUTERS=[]):
                    self.first=self.person(82000+index*2,'Tutor','tutor')
                    self.second=self.person(82001+index*2,'Tutor','tutor')
                    self.context('PCP_L6',5500+index)
            self.learner.line_manager_contact_id=9901;self.learner.save(update_fields=['line_manager_contact_id'])
            contexts[self.learner.pk]=deepcopy(self.academic)
            row=MeetingReservation.objects.get(pk=self.reserve()['id']);rows.append(row)
            if len(rows) not in (1,25,100):continue
            pending=len([r for r in rows if r.hold_state=='pending'])
            before=len(self.graph.calls)
            processed,metric=self.measure(lambda:holds.run(client=self.graph,limit=100))
            self.assertEqual(processed,pending)
            metric.update(reservations=pending,holdEvents=pending*16,
                graphBatchRequests=len(self.graph.calls)-before,
                graphSuboperations=sum(len(batch) for batch in self.graph.calls[before:]))
            workers.append(metric)
            for current in rows:
                current.refresh_from_db()
                if not manager.confirmed(current,9901):
                    manager.confirm('apprenticeship',current.learner_id,self.account,self.authority(current))
                self.assertEqual(current.status,'temporarily_reserved')
            before=len(self.graph.calls)
            value,metric=self.measure(lambda:manager.queue(self.account))
            self.assertIsNone(value['review'])
            self.assertEqual(len(self.graph.calls),before)
            metric.update(assignedLearners=len(rows),graphRequests=0,case='all schedules already approved')
            queues.append(metric)

        row=rows[0];row.refresh_from_db();original_ops=deepcopy(row.hold_operations)
        original_metadata=deepcopy(row.manager_review);history=[]
        for versions in (0,25,100):
            row.hold_operations=deepcopy(original_ops);row.manager_review=deepcopy(original_metadata)
            row.manager_review['history']=[];row.manager_review['requests']={}
            for version in range(versions):
                request=str(uuid4())
                row.manager_review['history'].append({'version':version+1,'scheduleRevision':row.schedule_revision_id,
                    'scheduleHash':row.schedule_hash,'confirmation':original_metadata['confirmation'],'requestId':request,
                    'trainingPlanId':None,'documentRevisionId':None})
                row.manager_review['requests'][request]={'input':'synthetic','result':{'state':'rescheduled','version':version+2,'requestId':request}}
                for original in original_ops[-4:]:
                    op={**original,'identity':str(uuid5(row.pk,request+original['occurrenceId'])),
                        'eventId':'synthetic-retired-'+request+original['occurrenceId'],
                        'stage':'deleted','cleanup':True,'retired':True,'replacement':request}
                    row.hold_operations.append(op)
            row.save(update_fields=['hold_operations','manager_review'])
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_column_size(hold_operations),pg_column_size(manager_review) FROM curriculum.personal_calendar_meeting_reservations WHERE id=%s',[row.pk])
                stored=cursor.fetchone()
            value,metric=self.measure(lambda:manager.review('apprenticeship',row.learner_id,self.account))
            self.assertFalse(value['required'])
            metric.update(replacements=versions,operationCount=len(row.hold_operations),
                serializedJsonBytes=len(json.dumps([row.hold_operations,row.manager_review]).encode()),
                storedHoldBytes=stored[0],storedManagerBytes=stored[1])
            history.append(metric)
        before=len(self.graph.calls)
        processed,empty=self.measure(lambda:holds.run(client=self.graph,limit=20))
        self.assertEqual(processed,0);self.assertEqual(len(self.graph.calls),before)
        result={'scope':'synthetic local PostgreSQL + actual router + mocked Graph; academic/teaching fixtures',
            'productionConnections':0,'realGraphRequests':0,'managerQueues':queues,'workerCreation':workers,
            'historyGrowth':history,'emptyWorker':{**empty,'graphRequests':0},
            'memoryMetric':'Python allocations during instrumented request including SQL capture, not whole-process RSS',
            'liveHostCostAndSLA':'not measured; inputs/approval required'}
        (ROOT/'private/phase19-capacity.json').write_text(json.dumps(result,indent=2))
        print('PHASE19_CAPACITY',json.dumps(result))


if __name__=='__main__':
    call_command('test','__main__.CapacityTests',verbosity=1,interactive=False)
