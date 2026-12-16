import {cleanup,render,screen,fireEvent} from '@testing-library/react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {reserveMeetings,verifyReservationOutcome} from '../api';
import {CalendarContent} from '../PersonalLearningCalendar';
import {reservationPhase} from '../reservationState';
import type {CalendarData,MeetingReservation} from '../types';
import {clearAllCachedResources} from '@/api/cachedRequest';
vi.mock('@/features/programme-suitability/api',()=>({invalidateWizardLearningReads:vi.fn(),prefetchAssessmentSecurity:vi.fn(async()=>({csrfToken:'synthetic'}))}));
const fetcher=vi.fn();
const reservation:MeetingReservation={enabled:true,id:'synthetic-lease',requestId:'synthetic-request',createdAt:'2026-12-14T15:50:03Z',status:'temporarily_reserved',version:1,
 expiresAt:'2026-12-16T15:50:03Z',rebookingRequired:false,outlookHolds:{state:'pending',currentReady:false,cleanupPending:false,nextAttemptAt:null,operations:18,verified:0,failed:0}};
function calendar():CalendarData{
 return {status:'ready',revision:1,contextKey:'ctx',academic:{status:'provisional'},reservation,
  events:[],requirements:[...Array.from({length:12},(_,n)=>({id:'coaching:'+n,type:'coaching',title:'MCM',month:'2027-02',dates:['2027-02-24'],minutes:50,required:true,options:{}})),
   ...Array.from({length:6},(_,n)=>({id:'progress:'+n,type:'progress',title:'Review',dates:['2027-03-09'],minutes:50,required:true,options:{}}))],
  recurringPreferences:{},recurringOptions:{coaching:[],progress:[]},preferences:{},monthlyDay:null,monthlyTime:'',monthlyDays:[],contingentRequirements:[],issues:[],
  pendingRequirementIds:[],preferencesComplete:true,reconciliationRequired:false,scheduleUpdated:false,changeSummary:{preserved:[],affected:[],added:[],superseded:[]},
  sessionCoverageComplete:true,schedulingRules:{category:'marketing'}} as CalendarData;
}
const reply=(value:unknown,status=200)=>new Response(JSON.stringify(value),{status,headers:{'Content-Type':'application/json'}});
beforeEach(()=>{clearAllCachedResources();fetcher.mockReset();vi.stubGlobal('fetch',fetcher);});
afterEach(()=>{cleanup();vi.unstubAllGlobals();vi.useRealTimers();});

it('renders pending storage and the exact deadline without success, failure, availability retry or another Reserve button',()=>{
 render(<CalendarContent data={calendar()} onSave={vi.fn()} onPreview={vi.fn()} availability={{ready:false,loading:false,error:'stale availability error',issues:[],retry:vi.fn(),interact:vi.fn()}}/>);
 expect(screen.getByText(/Outlook holds pending verification/)).toBeInTheDocument();
 expect(screen.getByText(/12 Monthly Coaching Meetings · 6 Progress Reviews/)).toBeInTheDocument();
 expect(screen.getByText(/Original reservation deadline/)).toHaveTextContent('16 Dec 2026, 15:50:03');
 expect(screen.queryByText(/complete schedule has been temporarily reserved/)).not.toBeInTheDocument();
 expect(screen.queryByText(/Meeting times are currently unavailable/)).not.toBeInTheDocument();
 expect(screen.queryByRole('button',{name:/Reserve complete/})).not.toBeInTheDocument();
 expect(screen.getByLabelText('Preferred MCM time (UK)')).toBeDisabled();
 fireEvent.click(screen.getByText('Review monthly meeting dates'));
 expect(screen.getAllByText(/Saved internally — hold verification pending/)).toHaveLength(18);
 expect(screen.queryByText('Not checked yet')).not.toBeInTheDocument();
});
it('shows verified success once and keeps a genuine separate wizard/update failure visible without contradicting the reservation',()=>{
 const data=calendar();data.reservation={...reservation,outlookHolds:{...reservation.outlookHolds!,state:'ready',currentReady:true,verified:18}};
 render(<CalendarContent data={data} error="Wizard progress could not be saved" onSave={vi.fn()} onPreview={vi.fn()}/>);
 expect(screen.getAllByText('Your complete meeting schedule is temporarily reserved.')).toHaveLength(1);
 expect(screen.getByRole('alert')).toHaveTextContent('Another page update failed');
 expect(screen.queryByText(/Your schedule could not be saved/)).not.toBeInTheDocument();
});
it.each([
 ['pending',reservation],['reserved',{...reservation,outlookHolds:{...reservation.outlookHolds!,currentReady:true}}],
 ['attention',{...reservation,outlookHolds:{...reservation.outlookHolds!,state:'attention_required',failed:1}}],
 ['expired',{...reservation,status:'expired'}],['confirmed',{...reservation,status:'confirmed_internally'}],
])('uses the persisted %s state', (expected,value)=>expect(reservationPhase(value)).toBe(expected));

it('reconciles a lost response after commit with one status GET and one calendar GET, without a second write',async()=>{
 const data=calendar();fetcher.mockRejectedValueOnce(new TypeError('Connection reset')).mockResolvedValueOnce(reply(reservation)).mockResolvedValueOnce(reply(data));
 const verifying=vi.fn();const result=await reserveMeetings('apprenticeship','1631',{},data,'synthetic-request',undefined,verifying);
 expect(result.calendar.reservation?.id).toBe(reservation.id);expect(verifying).toHaveBeenCalledTimes(1);
 expect(fetcher.mock.calls.map(call=>call[1]?.method??'GET')).toEqual(['POST','GET','GET']);
 expect(result.reservation.expiresAt).toBe(reservation.expiresAt);
});
it('recovers a committed 202 response even if the response calendar could not be generated',async()=>{
 fetcher.mockResolvedValueOnce(reply({reservation,calendar:null,code:'reservation_saved_calendar_unavailable'},202)).mockResolvedValueOnce(reply(calendar()));
 const result=await reserveMeetings('apprenticeship','1631',{},calendar(),'synthetic-request');
 expect(result.reservation.id).toBe(reservation.id);expect(fetcher).toHaveBeenCalledTimes(2);
});
it('checks the stored outcome after a real request deadline without retrying the write',async()=>{
 vi.useFakeTimers();
 fetcher.mockImplementationOnce((_url,init)=>new Promise((_resolve,reject)=>init.signal.addEventListener('abort',()=>reject(new DOMException('Timed out','AbortError')))))
  .mockResolvedValueOnce(reply(reservation)).mockResolvedValueOnce(reply(calendar()));
 const result=reserveMeetings('apprenticeship','1631',{},calendar(),'synthetic-request');
 await vi.advanceTimersByTimeAsync(120_001);
 expect((await result).reservation.id).toBe(reservation.id);
 expect(fetcher.mock.calls.filter(call=>call[1]?.method==='POST')).toHaveLength(1);
});
it('never adopts a stale or unrelated reservation response as this submission',async()=>{
 fetcher.mockResolvedValueOnce(reply({...reservation,requestId:'another-request'}));
 await expect(verifyReservationOutcome('apprenticeship','1631','synthetic-request')).rejects.toMatchObject({code:'reservation_outcome_unverified',reservation:undefined});
 expect(fetcher).toHaveBeenCalledTimes(1);
});
it('keeps an unknown outcome blocked and offers a read-only check without another submit',async()=>{
 fetcher.mockRejectedValueOnce(new Error('Network lost')).mockResolvedValueOnce(reply({enabled:true,id:null,status:'draft'}));
 await expect(reserveMeetings('apprenticeship','1631',{},calendar(),'synthetic-request')).rejects.toMatchObject({code:'reservation_outcome_unverified'});
 const data=calendar();data.reservation=undefined;
 render(<CalendarContent data={data} error="The reservation outcome could not be verified." outcomeUnverified onVerifyOutcome={vi.fn()} onSave={vi.fn()} onPreview={vi.fn()}/>);
 expect(screen.getByRole('button',{name:'Check reservation status'})).toBeEnabled();
 expect(screen.queryByRole('button',{name:/Reserve complete/})).not.toBeInTheDocument();
});
it('preserves explicit partial failures and never looks up or retries a rejected draft',async()=>{
 fetcher.mockResolvedValueOnce(reply({code:'schedule_needs_changes',error:'Change one appointment',preview:{complete:false}},409));
 await expect(reserveMeetings('apprenticeship','1631',{},calendar(),'synthetic-request')).rejects.toMatchObject({code:'schedule_needs_changes',preview:{complete:false}});
 expect(fetcher).toHaveBeenCalledTimes(1);
});
