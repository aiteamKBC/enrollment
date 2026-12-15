"""Real PostgreSQL occurrence persistence; synthetic staff and Graph transport."""
from datetime import date,timedelta
from unittest import skipUnless
from django.conf import settings
from django.test import TransactionTestCase
from . import test_ownership as fixtures, test_on_demand as demand_fixtures
from . import service,on_demand,occurrences
from .models import LearningCalendar
from .graph_availability import Provider,Client
from .test_graph_availability import config,Transport

@skipUnless(getattr(settings,'PERSONAL_CALENDAR_OCCURRENCE_STORAGE',False),'Isolated PostgreSQL required')
class ReviewPreferencePersistenceTests(TransactionTestCase):
 databases={'default','enrolment'}
 setUp=fixtures.OwnershipTests.setUp
 person=fixtures.OwnershipTests.person
 context=fixtures.OwnershipTests.context
 build=fixtures.OwnershipTests.build
 _fixture_teardown=demand_fixtures.OnDemandTests._fixture_teardown

 def observation(self,current):
  value=on_demand.fetch(current,'apprenticeship',self.learner.pk,'synthetic',provider=Provider(Client(config(),Transport())))
  self.assertEqual(value['status'],'ready')
  return on_demand.restore(value['token'],current,'apprenticeship',self.learner.pk,'synthetic'),value['token']

 def save(self,current,raw,choices=None):
  _,token=self.observation(current)
  return service.save('apprenticeship',self.learner.pk,{'action':'save_recurring','revision':current['revision'],
   'contextKey':current['contextKey'],'recurring':raw,**({'preferences':choices} if choices is not None else {})},
   'synthetic',availability_token=token,availability_actor='synthetic')

 def test_tutor_working_days_only_narrow_the_project_weekday_policy(self):
  first_email,second_email=self.first.email,self.second.email
  class TutorHours(Transport):
   def __call__(self,url,**kwargs):
    response=super().__call__(url,**kwargs)
    if not url.endswith('/token'):
     for row in response.json()['value']:
      row['workingHours']['daysOfWeek']=['wednesday'] if row['scheduleId']==first_email else ['tuesday','thursday']
    return response
  current=self.build()
  observed=on_demand.fetch(current,'apprenticeship',self.learner.pk,'synthetic',provider=Provider(Client(config(),TutorHours())))
  self.assertEqual(observed['status'],'ready')
  available=on_demand.restore(observed['token'],current,'apprenticeship',self.learner.pk,'synthetic')
  overrides={}
  for item in current['requirements']:
   if item['type']!='progress':continue
   delivery=next(d for d in self.deliveries if str(d.pk)==item['deliveryId'])
   permitted=2 if str(delivery.local_tutor_id)==str(self.first.uuid) else 3
   dates=observed['appointmentOptions'][item['id']]
   self.assertTrue(dates);self.assertTrue(all(date.fromisoformat(day).weekday()==permitted for day in dates))
   if permitted==3:
    # Tuesday is a working day for this Tutor but remains forbidden by PCP PR rules.
    self.assertTrue(all(date.fromisoformat(day).weekday()!=1 for day in dates))
    overrides[item['id']]={'date':next(day for day in item['dates'] if int(day[-2:])<=7 and date.fromisoformat(day).weekday()==3)}
  raw={'progress':{'key':'week:1:2','time':'13:00'}}
  self.assertFalse(service.preview(current,raw,available=available)['complete'])
  raw['progress']['exceptions']=overrides
  self.assertTrue(service.preview(current,raw,available=available)['complete'])

 def test_all_programmes_save_restore_week_and_individual_overrides_with_stable_uuid_fk_and_owner(self):
  for index,code in enumerate(('ME_L4','MM_L6','APM_L4','PCP_L6')):
   self.context(code,5101+index)
   current=self.build();project=code in ('APM_L4','PCP_L6')
   raw={'coaching':{'key':'last:4' if project else 'weekday:3:2027-02-25','time':'11:00'},
        'progress':{'key':'week:1:2','time':'13:00'}}
   saved=self.save(current,raw)
   calendar=LearningCalendar.objects.get(learner_id=self.learner.pk)
   old={r.requirement_id:(r.pk,r.start_at,r.end_at) for r in occurrences.rows(calendar)}
   current=self.build();target=next(r for r in current['requirements'] if r['type']=='progress')
   raw['progress']['exceptions']={target['id']:{'date':'2027-03-11','time':'14:00'}}
   available,_=self.observation(current)
   choices={key:{field:pref[field] for field in ('date','time')} for key,pref in current['preferences'].items() if key!=target['id']}
   plan=service.preview(current,raw,available=available,selections=choices)
   self.assertTrue(plan['complete']);self.assertTrue(plan['ownershipReady'])
   saved=self.save(current,raw,choices)
   restored=self.build()
   self.assertEqual(restored['recurringPreferences']['progress']['key'],'week:1:2')
   self.assertEqual(restored['recurringPreferences']['progress']['exceptions'],raw['progress']['exceptions'])
   for row in occurrences.rows(calendar):
    self.assertEqual(row.pk,old[row.requirement_id][0]);self.assertEqual(row.learner_id,self.learner.pk)
    self.assertEqual(row.end_at-row.start_at,timedelta(minutes=50))
    if row.requirement_id==target['id']:
     self.assertEqual(row.actual_date.isoformat(),'2027-03-11')
    else:self.assertEqual((row.start_at,row.end_at),old[row.requirement_id][1:])
    owner=row.metadata['ownership']
    if project and row.preference_key=='progress':
     delivery=next(d for d in self.deliveries if str(d.pk)==str(row.requirement_snapshot['deliveryId']))
     self.assertEqual(owner['staffUuid'],str(delivery.local_tutor_id))
     self.assertEqual(owner['deliveryId'],str(delivery.pk))
    if not project:self.assertEqual(owner['staffUuid'],str(self.coach.uuid))
   # Explicit global week change clears only PR overrides and keeps MCM rows.
   raw['progress']={'key':'week:2:2','time':'13:00'}
   current=self.build();after=self.save(current,raw)
   self.assertTrue(all(int(pref['date'][-2:])>=8 for key,pref in after['preferences'].items() if key.startswith('progress:')))
   for row in occurrences.rows(calendar):
    if row.preference_key=='coaching':self.assertEqual((row.start_at,row.end_at),old[row.requirement_id][1:])
