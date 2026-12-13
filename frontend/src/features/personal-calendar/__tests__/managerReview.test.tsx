import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest';
import {cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import {ManagerSchedulePopup,type ManagerScheduleReview} from '../ManagerScheduleGate';
import type {CalendarData} from '../types';

vi.mock('@/features/programme-suitability/api',()=>({prefetchAssessmentSecurity:async()=>({csrfToken:'synthetic'})}));
const data={status:'ready',revision:1,contextKey:'context',requirements:[],contingentRequirements:[],preferences:{},pendingRequirementIds:[],
 academic:{status:'provisional'},changeSummary:{affected:[]},recurringOptions:{coaching:[],progress:[]},recurringPreferences:{},
 monthlyDay:null,monthlyTime:'',snapshot:{}} as unknown as CalendarData;
const review:ManagerScheduleReview={enabled:true,required:true,learnerId:7,kind:'apprenticeship',learnerName:'Synthetic learner',programme:'PCP',
 reservationId:'reservation',version:1,fingerprint:'hash',expiresAt:'2027-03-28T11:00:00Z',status:'temporarily_reserved',issue:'',calendar:data,
 reviews:[{id:'pr',start:'2027-03-29T10:00:00Z',end:'2027-03-29T10:50:00Z',minutes:50,staff:'Assigned Tutor',role:'tutor'}]};
beforeEach(()=>vi.stubGlobal('fetch',vi.fn().mockResolvedValue({ok:true,json:async()=>({state:'confirmed'})})));
afterEach(()=>{cleanup();vi.unstubAllGlobals();});
describe('Manager PR schedule review',()=>{
 it('shows UK dates, exact duration and responsible staff; cannot dismiss with Escape',()=>{
  const completed=vi.fn();render(<ManagerSchedulePopup review={review} onComplete={completed} onRefresh={vi.fn()} onLogout={vi.fn()}/>);
  expect(screen.getByText('Synthetic learner')).toBeInTheDocument();expect(screen.getByText('50 minutes')).toBeInTheDocument();
  expect(screen.getByText(/29 Mar 2027, 11:00/)).toBeInTheDocument();expect(screen.getByText(/Assigned Tutor/)).toBeInTheDocument();
  fireEvent.keyDown(document,{key:'Escape'});expect(completed).not.toHaveBeenCalled();expect(screen.queryByLabelText('Close')).not.toBeInTheDocument();
 });
 it('confirms the exact version without requesting any availability',async()=>{
  const completed=vi.fn();render(<ManagerSchedulePopup review={review} onComplete={completed} onRefresh={vi.fn()} onLogout={vi.fn()}/>);
  fireEvent.click(screen.getByRole('button',{name:'Confirm Schedule'}));await waitFor(()=>expect(completed).toHaveBeenCalledTimes(1));
  expect(fetch).toHaveBeenCalledTimes(1);expect(JSON.parse((vi.mocked(fetch).mock.calls[0][1] as RequestInit).body as string)).toMatchObject({action:'confirm',version:1,reservationId:'reservation',fingerprint:'hash'});
 });
 it('shows durable pending replacement without polling or claiming success',async()=>{
  const completed=vi.fn(),refresh=vi.fn().mockResolvedValue(undefined);
  render(<ManagerSchedulePopup review={{...review,pending:{requestId:'r',state:'creating'}}} onComplete={completed} onRefresh={refresh} onLogout={vi.fn()}/>);
  expect(screen.getByText(/previous schedule remains in place/)).toBeInTheDocument();expect(fetch).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Refresh replacement status'}));await waitFor(()=>expect(refresh).toHaveBeenCalledTimes(1));expect(completed).not.toHaveBeenCalled();
 });
 it('preserves support and logout while the mandatory review is open',()=>{
  const logout=vi.fn();render(<ManagerSchedulePopup review={{...review,issue:'Ownership requires review.'}} onComplete={vi.fn()} onRefresh={vi.fn()} onLogout={logout}/>);
  expect(screen.getByRole('button',{name:'Confirm Schedule'})).toBeDisabled();expect(screen.getByText('Get support')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button',{name:'Log out'}));expect(logout).toHaveBeenCalledOnce();
 });
 it('requests only PR scheduling controls and no extra learner booking choice',async()=>{
  vi.mocked(fetch).mockResolvedValue({ok:true,json:async()=>({recurringOptions:{coaching:[],progress:[]},issues:[]})} as Response);
  render(<ManagerSchedulePopup review={review} onComplete={vi.fn()} onRefresh={vi.fn()} onLogout={vi.fn()}/>);
  fireEvent.click(screen.getByRole('button',{name:'Reschedule'}));await waitFor(()=>expect(screen.getByLabelText('Preferred review weekday')).toBeInTheDocument());
  expect(screen.queryByLabelText('Preferred MCM time (UK)')).not.toBeInTheDocument();
  expect(screen.queryByText('Who books the meetings?')).not.toBeInTheDocument();
 });
});
