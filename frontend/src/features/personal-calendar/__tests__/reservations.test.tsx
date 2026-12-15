import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {act,fireEvent,render,screen,waitFor} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {useState} from 'react';
import {RebookingPopup,MeetingReservationGate} from '../MeetingReservationGate';
import {CalendarContent} from '../PersonalLearningCalendar';
import type {CalendarData} from '../types';
const api=vi.hoisted(()=>({getCalendar:vi.fn(),getMeetingReservation:vi.fn(),previewRecurring:vi.fn(),reserveMeetings:vi.fn()}));
const identity=vi.hoisted(()=>({account:{role:'learner'}}));
vi.mock('@/hooks/useAuth.helpers',()=>({useAuth:()=>({auth:identity,logout:vi.fn()})}));
vi.mock('@/hooks/useMyLearner',()=>({useMyLearner:()=>({kind:'apprenticeship',id:'8801'})}));
vi.mock('../api',async importOriginal=>({...await importOriginal<typeof import('../api')>(),...api,MEETING_SCHEDULE_CHANGED:'enrolment:meeting-schedule-changed'}));
const data={status:'ready',revision:2,contextKey:'source',academic:{status:'provisional',programmeName:'Synthetic PCP',period:{start:'2027-02-01',end:'2027-03-31'}},
 reservation:{enabled:true,id:'expired-id',status:'expired',version:1,expiresAt:'2026-12-11T10:00:00Z',rebookingRequired:true},
 policy:{meeting_minutes:50,coaching_minutes:50,review_minutes:50},schedulingRules:{category:'project',weekdays:[2,3,4],version:3},
 recurringPreferences:{coaching:{key:'last:4',time:'11:00',exceptions:{}},progress:{key:'4',time:'13:00',exceptions:{}}},
 recurringOptions:{coaching:[{key:'last:4',label:'Friday — Last week of month',disabled:false,times:[{time:'11:00',coverage:1,total:1}]}],progress:[{key:'4',label:'Friday',disabled:false,times:[{time:'13:00',coverage:1,total:1}]}]},
 requirements:[{id:'coaching:2027-02',type:'coaching',title:'February coaching',month:'2027-02',minutes:50,required:true,dates:['2027-02-26'],options:{}},{id:'progress:module:1',type:'progress',title:'Module A — Progress Review 1',minutes:50,required:true,dates:['2027-03-05'],options:{}}],
 preferences:{},pendingRequirementIds:['coaching:2027-02','progress:module:1'],preferencesComplete:false,monthlyDays:[],monthlyDay:null,monthlyTime:'',events:[],issues:[],contingentRequirements:[],sessionCoverageComplete:true,reconciliationRequired:false,scheduleUpdated:false,
 changeSummary:{restoredModules:[],changedDeliveries:[],preserved:[],affected:[],added:[],superseded:[]}} as unknown as CalendarData;
const preferences={'coaching:2027-02':{date:'2027-02-26',time:'11:00',start:'2027-02-26T11:00:00Z',end:'2027-02-26T11:50:00Z'},'progress:module:1':{date:'2027-03-05',time:'13:00',start:'2027-03-05T13:00:00Z',end:'2027-03-05T13:50:00Z'}};
beforeEach(()=>{vi.clearAllMocks();api.getCalendar.mockResolvedValue(structuredClone(data));api.previewRecurring.mockResolvedValue({complete:true,preferences,issues:[],recurring:data.recurringPreferences});});
afterEach(()=>{vi.unstubAllEnvs();vi.useRealTimers();identity.account.role='learner';});

it('does not activate the real gate or fetch reservation data when disabled or for an administrator',()=>{
 vi.stubEnv('VITE_MEETING_RESERVATIONS_ENABLED','false');const first=render(<MemoryRouter><MeetingReservationGate/></MemoryRouter>);
 expect(api.getMeetingReservation).not.toHaveBeenCalled();first.unmount();
 vi.stubEnv('VITE_MEETING_RESERVATIONS_ENABLED','true');identity.account.role='admin';render(<MemoryRouter><MeetingReservationGate/></MemoryRouter>);
 expect(api.getMeetingReservation).not.toHaveBeenCalled();expect(screen.queryByRole('dialog')).toBeNull();
});
it('checks the trusted backend on return without polling or resetting the stored reservation',async()=>{
 vi.useFakeTimers();vi.stubEnv('VITE_MEETING_RESERVATIONS_ENABLED','true');
 api.getMeetingReservation.mockResolvedValueOnce({...data.reservation,status:'temporarily_reserved',rebookingRequired:false}).mockResolvedValue(data.reservation);
 render(<MemoryRouter initialEntries={['/learner/onboarding?step=policies']}><MeetingReservationGate/></MemoryRouter>);
 await act(async()=>{});expect(api.getMeetingReservation).toHaveBeenCalledTimes(1);expect(screen.queryByRole('dialog')).toBeNull();
 await act(async()=>{vi.advanceTimersByTime(49*60*60_000);});expect(api.getMeetingReservation).toHaveBeenCalledTimes(1);
 await act(async()=>{window.dispatchEvent(new Event('focus'));});
 expect(api.getMeetingReservation).toHaveBeenCalledTimes(2);expect(screen.getByRole('dialog')).toBeVisible();
});

it('requires rebooking inside a nondismissible popup without navigating or losing the current page',async()=>{
 const final={...data,preferences,preferencesComplete:true,pendingRequirementIds:[],reservation:{...data.reservation!,id:'new',status:'temporarily_reserved',rebookingRequired:false}};
 api.reserveMeetings.mockResolvedValue({reservation:final.reservation,calendar:final});
 function Harness(){const [value,setValue]=useState<CalendarData>();return <><input aria-label="Existing work" defaultValue="Keep my evidence"/>{value?<><p role="status">Same enrolment location restored</p><CalendarContent data={value} readOnly onSave={async()=>{}}/></>:<RebookingPopup kind="apprenticeship" learnerId="8801" onComplete={setValue}/>}</>;}
 const location=window.location.href;render(<Harness/>);
 await screen.findByText('Your meeting reservation has expired');fireEvent.keyDown(document,{key:'Escape'});
 expect(screen.getByRole('dialog')).toBeVisible();expect(screen.queryByRole('button',{name:/Close/})).toBeNull();
 await waitFor(()=>expect(screen.getByRole('button',{name:'Confirm new meeting schedule'})).toBeEnabled());
 fireEvent.click(screen.getByRole('button',{name:'Confirm new meeting schedule'}));
 await waitFor(()=>expect(screen.getByRole('button',{name:'Confirm reservation (48 hours)'})).toBeEnabled());
 fireEvent.click(screen.getByRole('button',{name:'Confirm reservation (48 hours)'}));
 await screen.findByText('Same enrolment location restored');expect(screen.queryByRole('dialog')).toBeNull();
 expect(window.location.href).toBe(location);expect(screen.getByLabelText('Existing work')).toHaveValue('Keep my evidence');
 expect(api.reserveMeetings).toHaveBeenCalledTimes(1);expect(api.previewRecurring).toHaveBeenCalledWith('apprenticeship','8801',data.recurringPreferences,2,'source',undefined);
});
it('retains the popup and entered choices when the backend refuses the complete schedule',async()=>{
 const complete=vi.fn();api.reserveMeetings.mockRejectedValue(new Error('A selected meeting conflicts with a teaching session.'));
 render(<RebookingPopup kind="apprenticeship" learnerId="8801" onComplete={complete}/>);
 await waitFor(()=>expect(screen.getByRole('button',{name:'Confirm new meeting schedule'})).toBeEnabled());
 fireEvent.click(screen.getByRole('button',{name:'Confirm new meeting schedule'}));
 await waitFor(()=>expect(screen.getByRole('button',{name:'Confirm reservation (48 hours)'})).toBeEnabled());
 fireEvent.click(screen.getByRole('button',{name:'Confirm reservation (48 hours)'}));
 await screen.findByText('A selected meeting conflicts with a teaching session.');
 expect(screen.getByRole('dialog')).toBeVisible();expect(complete).not.toHaveBeenCalled();
 expect(screen.getByLabelText('Preferred recurring weekday pattern')).toHaveValue('last:4');
});
it('keeps recovery access available when the academic schedule cannot be loaded',async()=>{
 api.getCalendar.mockResolvedValue({status:'unavailable',message:'Academic review required.'});
 render(<RebookingPopup kind="apprenticeship" learnerId="8801" onComplete={vi.fn()}/>);
 await screen.findByText('Academic review required.');expect(screen.getByRole('dialog')).toBeVisible();
 expect(screen.getByRole('link',{name:'Get support'})).toHaveAttribute('href','/learner/support');
 expect(screen.queryByRole('button',{name:'Confirm new meeting schedule'})).toBeNull();
});
