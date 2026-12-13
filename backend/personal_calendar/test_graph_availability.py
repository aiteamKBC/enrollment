from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, date, timedelta, timezone
from threading import Barrier, Lock
import math
import time
from unittest.mock import Mock
from uuid import uuid4

from django.test import SimpleTestCase

from . import graph_availability as graph

UTC = timezone.utc
START = datetime(2027, 3, 1, tzinfo=UTC)


def config():
    return {'tenant':str(uuid4()),'client':'synthetic','secret':str(uuid4()),'scope':'https://graph.microsoft.com/.default','base':'https://graph.microsoft.com/v1.0'}


def row(box, start, end, items=(), zone='GMT Standard Time'):
    return {'scheduleId':box, 'availabilityView':'0'*math.ceil((end-start).total_seconds()/300),
        'workingHours':{'daysOfWeek':['monday','tuesday','wednesday','thursday','friday'],
            'startTime':'09:00:00','endTime':'17:00:00','timeZone':{'name':zone}}, 'scheduleItems':list(items)}


def response(body, status=200, headers=None):
    return Mock(status_code=status, headers=headers or {}, json=Mock(return_value=body))


class Transport:
    def __init__(self, delay=0):
        self.calls=[]; self.lock=Lock(); self.delay=delay

    def __call__(self, url, **kwargs):
        with self.lock:
            self.calls.append((url,kwargs))
        time.sleep(self.delay)
        if url.endswith('/token'):
            return response({'access_token':'SYNTHETIC-NOT-A-TOKEN','expires_in':3600})
        value=kwargs['json']
        start=graph.instant(value['startTime']);end=graph.instant(value['endTime'])
        return response({'value':[row(box,start,end) for box in value['schedules']]})


class GraphAvailabilityTests(SimpleTestCase):
    def test_exact_fifty_minute_free_busy_and_working_elsewhere_blocks(self):
        end=START+timedelta(days=1)
        item={'status':'workingElsewhere','start':{'dateTime':'2027-03-01T10:50:00','timeZone':'UTC'},
              'end':{'dateTime':'2027-03-01T11:05:00','timeZone':'UTC'},'subject':'NEVER-PERSIST'}
        observation=graph.parse(row('a@example.invalid',START,end,[item]),START,end)
        self.assertTrue(observation.free(START.replace(hour=10),START.replace(hour=10,minute=50)))
        self.assertFalse(observation.free(START.replace(hour=10,minute=30),START.replace(hour=11,minute=20)))
        self.assertFalse(observation.free(START.replace(hour=16,minute=30),START.replace(hour=17,minute=20)))
        self.assertNotIn('NEVER-PERSIST',repr(observation))

    def test_windows_middle_east_is_beirut_with_dst_not_fixed_bias(self):
        self.assertEqual(graph.zone('Middle East Standard Time').key,'Asia/Beirut')
        winter=datetime(2027,1,4,7,tzinfo=UTC);summer=datetime(2027,7,5,6,tzinfo=UTC)
        for start in (winter,summer):
            begin=start.replace(hour=0);end=begin+timedelta(days=1)
            observed=graph.parse(row('a',begin,end,zone='Middle East Standard Time'),begin,end)
            self.assertTrue(observed.free(start,start+timedelta(minutes=50)))
            self.assertFalse(observed.free(start-timedelta(minutes=30),start+timedelta(minutes=20)))
        with self.assertRaises(graph.Unavailable):graph.zone('Unknown Windows Time')

    def test_london_dst_hours_and_missing_custom_hours_fail_closed(self):
        start=datetime(2027,6,7,tzinfo=UTC);end=start+timedelta(days=1)
        value=row('a',start,end)
        observation=graph.parse(value,start,end)
        self.assertTrue(observation.free(start.replace(hour=8),start.replace(hour=8,minute=50)))
        self.assertFalse(observation.free(start.replace(hour=7,minute=30),start.replace(hour=8,minute=20)))
        for missing in ('workingHours','scheduleItems','availabilityView'):
            broken=deepcopy(value);broken.pop(missing)
            with self.assertRaises(graph.Unavailable):graph.parse(broken,start,end)
        value['workingHours']['timeZone']['@odata.type']='#microsoft.graph.customTimeZone'
        with self.assertRaises(graph.Unavailable):graph.parse(value,start,end)

    def test_incomplete_grid_unknown_or_tentative_never_free(self):
        end=START+timedelta(days=1)
        for status in ('tentative','unknown','busy','oof'):
            item={'status':status,'start':{'dateTime':'2027-03-01T10:00:00','timeZone':'UTC'},'end':{'dateTime':'2027-03-01T10:50:00','timeZone':'UTC'}}
            observed=graph.parse(row('a',START,end,[item]),START,end)
            self.assertFalse(observed.free(START.replace(hour=10),START.replace(hour=10,minute=50)))
        for grid in ('', '0'*287+'9', '0'*120+'2'+'0'*167):
            value=row('a',START,end);value['availabilityView']=grid
            with self.assertRaises(graph.Unavailable):graph.parse(value,START,end)

    def test_batches_twenty_mailboxes_complete_long_horizon_and_reuses_token(self):
        transport=Transport();client=graph.Client(config(),transport)
        dates=[date(2027,m,5) for m in range(1,13)]+[date(2028,m,5) for m in range(1,13)]
        provider=graph.Provider(client).load({f'{i}@example.invalid':dates for i in range(21)})
        self.assertEqual(client.metrics['scheduleRequests'],48)
        self.assertEqual(client.metrics['tokenRequests'],1)
        self.assertEqual(len(provider.observations),21)
        for url,kwargs in transport.calls:
            if url.endswith('/getSchedule'):
                self.assertLessEqual(len(kwargs['json']['schedules']),20)
                self.assertLess(graph.instant(kwargs['json']['endTime'])-graph.instant(kwargs['json']['startTime']),timedelta(days=62))

    def test_concurrent_identical_requests_singleflight_not_completed_cache(self):
        transport=Transport(delay=.03);client=graph.Client(config(),transport);barrier=Barrier(6)
        def execute(_):
            barrier.wait();return client.schedules(['a@example.invalid'],START,START+timedelta(days=2))
        with ThreadPoolExecutor(max_workers=6) as pool:values=list(pool.map(execute,range(6)))
        self.assertEqual(len(values),6);self.assertEqual(client.metrics['scheduleRequests'],1)
        self.assertEqual(client.metrics['tokenRequests'],1)
        client.schedules(['a@example.invalid'],START,START+timedelta(days=2))
        self.assertEqual(client.metrics['scheduleRequests'],2)
        self.assertEqual(client.metrics['tokenRequests'],1)

    def test_token_expiry_refresh_and_parallel_reuse(self):
        transport=Transport();client=graph.Client(config(),transport)
        token=client.token();self.assertEqual(client.token(),token)
        with graph._token_lock:graph._tokens[client.key]=(token,0)
        with ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(lambda _:client.token(),range(4)))
        self.assertEqual(client.metrics['tokenRequests'],2)

    def test_revoked_token_retries_authentication_once_without_logging_response(self):
        transport=Transport();rejections=[True]
        def call(url,**kwargs):
            if url.endswith('/getSchedule') and rejections:
                rejections.pop();return response({'error':{'message':'private response'}},401)
            return transport(url,**kwargs)
        client=graph.Client(config(),call)
        self.assertIn('a@example.invalid',client.schedules(['a@example.invalid'],START,START+timedelta(days=1)))
        self.assertEqual(client.metrics['tokenRequests'],2)
        self.assertEqual(client.metrics['scheduleRequests'],2)

    def test_retry_after_timeout_and_partial_mailbox_errors(self):
        transport=Transport();sleep=Mock();attempts=[response({},429,{'Retry-After':'1'})]
        def call(url,**kwargs):return attempts.pop() if attempts else transport(url,**kwargs)
        client=graph.Client(config(),call,sleep)
        client.token();sleep.assert_called_once_with(1)
        limited=graph.Client(config(),lambda *a,**k:response({},429,{'Retry-After':'90'}),sleep)
        with self.assertRaises(graph.Unavailable):limited.token()
        def partial(boxes,start,end):return {boxes[0]:{'error':{'responseCode':'ErrorAccessDenied'}}}
        provider=graph.Provider(Mock(schedules=partial)).load({'a':{date(2027,3,1)},'b':{date(2027,3,1)}})
        self.assertEqual(set(provider.failures),{'a','b'})
        self.assertFalse(provider.available('a',START.replace(hour=10),START.replace(hour=11)))

    def test_excess_entries_bounded_subdivision(self):
        calls=[]
        def schedules(boxes,start,end):
            calls.append((start,end))
            if end-start>timedelta(days=4):return {box:{'error':{'responseCode':'5006'}} for box in boxes}
            return {box:row(box,start,end) for box in boxes}
        provider=graph.Provider(Mock(schedules=schedules)).load({'a':{date(2027,3,1),date(2027,3,15)}})
        self.assertFalse(provider.failures);self.assertGreater(len(calls),1);self.assertLess(len(calls),20)

    def test_sanitizes_private_fields_before_singleflight_result(self):
        transport=Transport()
        def call(url,**kwargs):
            result=transport(url,**kwargs)
            if not url.endswith('/token'):
                value=result.json();value['value'][0]['scheduleItems']=[{'status':'busy','subject':'PRIVATE','location':'PRIVATE','start':{},'end':{}}]
            return result
        client=graph.Client(config(),call)
        result=client.schedules(['a@example.invalid'],START,START+timedelta(days=1))
        self.assertNotIn('PRIVATE',repr(result));self.assertNotIn('subject',repr(result))

    def test_http_500_excessive_entries_subdivides_instead_of_repeating_the_large_request(self):
        transport=Transport()
        def call(url,**kwargs):
            if url.endswith('/getSchedule'):
                body=kwargs['json'];start=graph.instant(body['startTime']);end=graph.instant(body['endTime'])
                if end-start>timedelta(days=4):return response({'error':{'code':'5006'}},500)
            return transport(url,**kwargs)
        client=graph.Client(config(),call)
        provider=graph.Provider(client).load({'a@example.invalid':{date(2027,3,1),date(2027,3,15)}})
        self.assertFalse(provider.failures);self.assertEqual(client.metrics['retryRequests'],0)
        self.assertGreater(len(provider.observations['a@example.invalid']),1)
