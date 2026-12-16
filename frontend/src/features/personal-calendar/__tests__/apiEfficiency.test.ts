import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {clearAllCachedResources} from '@/api/cachedRequest';
import {getCalendar,getMeetingReservation,getMeetingAvailability,reserveMeetings,MEETING_SCHEDULE_CHANGED,savedMeetingCalendar} from '../api';
import type {CalendarData} from '../types';
import {notifyStaffAssignmentChanged,notifyStaffDirectoryChanged} from '@/api/staffDirectoryEvents';

vi.mock('@/features/programme-suitability/api',()=>({prefetchAssessmentSecurity:async()=>({csrfToken:'synthetic'}),invalidateWizardLearningReads:vi.fn()}));
const fetcher=vi.fn();
beforeEach(()=>{clearAllCachedResources();vi.stubGlobal('fetch',fetcher);fetcher.mockReset();});
afterEach(()=>{vi.unstubAllGlobals();vi.useRealTimers();});
const reply=(data:unknown)=>new Response(JSON.stringify(data),{status:200,headers:{'Content-Type':'application/json'}});

it('shares fresh availability only in this learner interaction and never polls',async()=>{
 vi.useFakeTimers();const value={expiresAt:new Date(Date.now()+60_000).toISOString(),token:'synthetic'};
 fetcher.mockImplementation(async()=>reply(value));
 await Promise.all([getMeetingAvailability('apprenticeship','12','ctx'),getMeetingAvailability('apprenticeship','12','ctx')]);
 await getMeetingAvailability('apprenticeship','12','ctx');expect(fetcher).toHaveBeenCalledTimes(1);
 await getMeetingAvailability('apprenticeship','13','ctx');expect(fetcher).toHaveBeenCalledTimes(2);
 await vi.advanceTimersByTimeAsync(120_000);expect(fetcher).toHaveBeenCalledTimes(2);
 fetcher.mockImplementation(async()=>reply({...value,expiresAt:new Date(Date.now()+60_000).toISOString()}));
 await getMeetingAvailability('apprenticeship','12','ctx');expect(fetcher).toHaveBeenCalledTimes(3);
});

it('invalidates fresh availability immediately after staff assignments or account eligibility change',async()=>{
 fetcher.mockImplementation(async()=>reply({expiresAt:new Date(Date.now()+60_000).toISOString(),token:'synthetic'}));
 await getMeetingAvailability('apprenticeship','12','ctx');
 await getMeetingAvailability('apprenticeship','12','ctx');expect(fetcher).toHaveBeenCalledTimes(1);
 notifyStaffAssignmentChanged();await getMeetingAvailability('apprenticeship','12','ctx');expect(fetcher).toHaveBeenCalledTimes(2);
 notifyStaffDirectoryChanged();await getMeetingAvailability('apprenticeship','12','ctx');expect(fetcher).toHaveBeenCalledTimes(3);
});

it('deduplicates simultaneous learner-scoped reads without sharing different learners',async()=>{
 let release!:(value:Response)=>void;
 fetcher.mockImplementationOnce(()=>new Promise<Response>(resolve=>{release=resolve;}));
 const a=getCalendar('apprenticeship','12');const b=getCalendar('apprenticeship','12');
 expect(fetcher).toHaveBeenCalledTimes(1);
 release(reply({status:'ready'}));await Promise.all([a,b]);
 await getCalendar('apprenticeship','12');expect(fetcher).toHaveBeenCalledTimes(1);
 fetcher.mockResolvedValue(reply({status:'ready'}));await getCalendar('apprenticeship','13');
 expect(fetcher).toHaveBeenCalledTimes(2);expect(fetcher.mock.calls[0][0]).toContain('projection=recurring');
});

it('one consumer abort does not cancel another consumer of the same in-flight request',async()=>{
 let release!:(value:Response)=>void;
 fetcher.mockImplementationOnce(()=>new Promise<Response>(resolve=>{release=resolve;}));
 const controller=new AbortController();
 const a=getCalendar('apprenticeship','12',controller.signal);const b=getCalendar('apprenticeship','12');
 const rejected=expect(a).rejects.toMatchObject({name:'AbortError'});controller.abort();await rejected;
 release(reply({status:'ready'}));expect((await b).status).toBe('ready');expect(fetcher).toHaveBeenCalledTimes(1);
});

it('shares reservation status reads but never polls or retains a stale expiry snapshot',async()=>{
 vi.useFakeTimers();fetcher.mockImplementation(async()=>reply({enabled:false,status:'draft'}));
 await Promise.all([getMeetingReservation('apprenticeship','12'),getMeetingReservation('apprenticeship','12')]);
 expect(fetcher).toHaveBeenCalledTimes(1);await vi.advanceTimersByTimeAsync(120_000);
 expect(fetcher).toHaveBeenCalledTimes(1);await getMeetingReservation('apprenticeship','12');
 expect(fetcher).toHaveBeenCalledTimes(2);
});

it('publishes the full saved response so mounted consumers need no follow-up calendar or status request',async()=>{
 const calendar={status:'ready',revision:3,contextKey:'verified',reservation:{enabled:true,status:'temporarily_reserved'}} as CalendarData;
 fetcher.mockResolvedValue(reply({calendar,reservation:calendar.reservation}));
 let received:CalendarData|undefined;
 const changed=(event:Event)=>{received=savedMeetingCalendar(event,'apprenticeship','12');
   expect(savedMeetingCalendar(event,'apprenticeship','13')).toBeUndefined();};
 window.addEventListener(MEETING_SCHEDULE_CHANGED,changed);
 try{
  await reserveMeetings('apprenticeship','12',{},calendar,'synthetic-request');
  expect(received).toEqual(calendar);expect(fetcher).toHaveBeenCalledTimes(1);
  expect(fetcher.mock.calls[0][1].method).toBe('POST');
 }finally{window.removeEventListener(MEETING_SCHEDULE_CHANGED,changed);}
});
