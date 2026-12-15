import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LearningCalendarGrid } from '../LearningCalendarGrid';
import { SupportPreferences } from '../SupportPreferences';
import { PersonalLearningCalendar, CalendarContent } from '../PersonalLearningCalendar';
import type { CalendarData, CalendarEvent } from '../types';
import { calendarDays, parseDate, ukDate, ukTime } from '../dates';

const api = vi.hoisted(() => ({ getCalendar: vi.fn(), peekCalendar: vi.fn(), savePreferences: vi.fn(), reconcileCalendar: vi.fn(), syncSessions: vi.fn(), acknowledgeCalendarUpdate: vi.fn(), previewRecurring: vi.fn() }));
vi.mock('../api', async importOriginal => ({...await importOriginal<typeof import('../api')>(),...api,MEETING_SCHEDULE_CHANGED:'enrolment:meeting-schedule-changed'}));
const event: CalendarEvent = { id: 'actual-occurrence', title: 'Real module session', type: 'teaching', status: 'provisional',
  start: '2027-02-20T09:00:00Z', end: '2027-02-20T11:00:00Z', cohortName: 'Home cohort', groupName: 'G1', organiser: { email: 'tutor@example.invalid' } };

function data(): CalendarData {
  return { status: 'ready', revision: 0, contextKey: 'ctx-1', academic: { status: 'provisional', programmeId: 'p1', period: { start: '2027-02-01', end: '2027-03-31' } },
    events: [event], requirements: ['02', '03'].map(month => ({ id: `coaching:2027-${month}`, type: 'coaching', title: `Monthly Coaching Meeting ${month}`,
      month: `2027-${month}`, dates: [`2027-${month}-25`], minutes: 50, required: true,
      options: { [`2027-${month}-25`]: [{ time: month === '02' ? '09:00' : '10:00', verified: false, compatibleWithOriginal: month === '02' }] } })),
    schedulingRules: { version: 2, programmeId: 'ME_L4', category: 'marketing', weekdays: [0,1,2,3,4,5,6] },
    recurringPreferences: {}, recurringOptions: { coaching: [{ key: '25', label: 'Day 25', disabled: false, reason: '', times: [{ time: '09:00', coverage: 1, total: 2 }] }, { key: '31', label: 'Day 31', disabled: true, reason: 'Short month', times: [] }], progress: [{ key: '1', label: 'Tuesday', disabled: false, reason: '', times: [{ time: '13:00', coverage: 4, total: 4 }] }] },
    preferences: {}, contingentRequirements: [], monthlyDay: null, monthlyTime: '',
    monthlyDays: [{ day: 25, disabled: false, status: 'unverified', months: 2, commonTimes: [], times: [{ time: '09:00', coverage: 1, compatibleWithBoth: false }] },
      { day: 31, disabled: true, status: 'unavailable', months: 2, commonTimes: [], times: [] }],
    pendingRequirementIds: ['coaching:2027-02', 'coaching:2027-03'], preferencesComplete: false, reconciliationRequired: false,
    scheduleUpdated: false, issues: [], sessionCoverageComplete: true,
    changeSummary: { restoredModules: [], changedDeliveries: [], preserved: [], affected: [], added: [], superseded: [] } };
}
beforeEach(() => {
  vi.clearAllMocks();
  api.peekCalendar.mockReturnValue(undefined);
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); this.dispatchEvent(new Event('close')); };
});

it('shows a retained calendar but waits for the current read before reconciliation', async () => {
  const previous = { ...data(), reconciliationRequired: true };
  api.peekCalendar.mockReturnValue(previous);
  let resolveCurrent!: (value: CalendarData) => void;
  api.getCalendar.mockReturnValue(new Promise<CalendarData>(resolve => { resolveCurrent = resolve; }));
  render(<PersonalLearningCalendar kind="apprenticeship" learnerId="5" />);
  expect(screen.getByText('Real module session')).toBeInTheDocument();
  expect(api.reconcileCalendar).not.toHaveBeenCalled();
  await act(async () => resolveCurrent(data()));
  expect(api.reconcileCalendar).not.toHaveBeenCalled();
});

it('hides the prior learner calendar during a rapid learner switch', async () => {
  let resolveNext!: (value: CalendarData) => void;
  const next = new Promise<CalendarData>(resolve => { resolveNext = resolve; });
  api.getCalendar.mockImplementation((_kind: string, id: string) => id === '5' ? Promise.resolve(data()) : next);
  const { rerender } = render(<PersonalLearningCalendar kind="apprenticeship" learnerId="5" />);
  expect(await screen.findByText('Real module session')).toBeInTheDocument();
  rerender(<PersonalLearningCalendar kind="apprenticeship" learnerId="6" />);
  expect(screen.queryByText('Real module session')).not.toBeInTheDocument();
  expect(screen.getByRole('status', { name: 'Loading calendar' })).toBeInTheDocument();
  const replacement = data();
  replacement.events = [{ ...event, id: 'other', title: 'Other learner session' }];
  await act(async () => resolveNext(replacement));
  expect(await screen.findByText('Other learner session')).toBeInTheDocument();
  expect(api.getCalendar).toHaveBeenCalledTimes(2);
});

it('uses the saved learner calendar event directly and ignores another learner without refetching',async()=>{
  api.getCalendar.mockResolvedValue(data());
  render(<PersonalLearningCalendar kind="apprenticeship" learnerId="5"/>);
  await screen.findByText('Real module session');
  const saved={...data(),revision:2,events:[{...event,title:'New persisted session'}]};
  fireEvent(window,new CustomEvent('enrolment:meeting-schedule-changed',{
    detail:{kind:'apprenticeship',learnerId:'5',calendar:saved}}));
  await screen.findByText('New persisted session');expect(api.getCalendar).toHaveBeenCalledTimes(1);
  fireEvent(window,new CustomEvent('enrolment:meeting-schedule-changed',{
    detail:{kind:'apprenticeship',learnerId:'6',calendar:data()}}));
  expect(api.getCalendar).toHaveBeenCalledTimes(1);expect(screen.queryByText('Real module session')).toBeNull();
});

describe('UK date grid', () => {
  it('uses the actual module coaching period without changing the official cohort period', () => {
    const value = data();
    value.academic.period = { start: '2027-01-15', end: '2028-01-31' };
    value.coachingPeriod = { start: '2027-02-01', end: '2028-01-31' };
    value.requirements = Array.from({ length: 12 }, (_, index) => {
      const month = new Date(Date.UTC(2027, index + 1, 1)).toISOString().slice(0, 7);
      return { id: `coaching:${month}`, title: 'Monthly coaching', type: 'coaching', month, dates: [`${month}-25`],
        minutes: 50, required: true, options: { [`${month}-25`]: [{ time: '13:00', verified: false, compatibleWithOriginal: true }] } };
    });
    value.monthlyDays = value.monthlyDays.map(day => ({ ...day, months: 12 }));
    render(<CalendarContent data={value} onSave={vi.fn()} />);
    const months = within(screen.getByLabelText('Calendar month and year'));
    expect(months.queryByRole('option', { name: 'January 2027' })).not.toBeInTheDocument();
    expect(months.getByRole('option', { name: 'February 2027' })).toBeInTheDocument();
    expect(months.getByRole('option', { name: 'January 2028' })).toBeInTheDocument();
    expect(screen.getByText(/12 applicable future months/)).toBeInTheDocument();
    fireEvent.click(screen.getByText('Preview all monthly preferences'));
    expect(screen.queryByText('Coaching month: 2027-01')).not.toBeInTheDocument();
    expect(screen.getByText('Coaching month: 2027-02')).toBeInTheDocument();
    expect(value.academic.period.start).toBe('2027-01-15');
  });
  it('displays date-only sessions without inventing midnight or verified appointment times', () => {
    render(<LearningCalendarGrid events={[{ ...event, start: null, end: null, date: '2027-02-20', timeVerified: false }]}
      period={{ start: '2027-02-01', end: '2027-02-28' }} />);
    fireEvent.click(screen.getByRole('button', { name: /Real module session, Time unavailable/ }));
    const details = within(screen.getByRole('dialog'));
    expect(details.getByText(/no verified appointment times/)).toBeInTheDocument();
    expect(details.getByText(/Sat, 20 Feb 2027/)).toBeInTheDocument();
    expect(screen.queryByText('00:00–00:00')).not.toBeInTheDocument();
  });
  it('starts Monday, retains seven columns, handles GMT/BST', () => {
    expect(calendarDays(parseDate('2027-02-20'), 'month')[0].getUTCDay()).toBe(1);
    expect(calendarDays(parseDate('2027-02-20'), 'week')).toHaveLength(7);
    expect(ukTime('2027-06-20T09:00:00Z')).toBe('10:00');
    expect(ukTime('2027-01-20T09:00:00Z')).toBe('09:00');
    expect(ukDate('2027-06-20T23:30:00Z')).toBe('2027-06-21');
  });
  it('navigates bounds, changes view, filters events and opens details', () => {
    render(<LearningCalendarGrid events={[event]} period={{ start: '2027-02-01', end: '2027-03-31' }} />);
    expect(screen.getAllByRole('columnheader')).toHaveLength(7);
    expect(screen.getByRole('button', { name: 'Previous calendar period' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: /Real module session/ }));
    expect(within(screen.getByRole('dialog')).getByText('tutor@example.invalid')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Close event details' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Teaching sessions' }));
    expect(screen.queryByRole('button', { name: /Real module session/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Next calendar period' }));
    expect(screen.getByRole('button', { name: 'Next calendar period' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Week' }));
    expect(screen.getAllByRole('gridcell')).toHaveLength(7);
  });
  it('keeps multiple events on a day', () => {
    render(<LearningCalendarGrid events={[event, { ...event, id: 'other', title: 'Other session' }]} period={{ start: '2027-02-01', end: '2027-02-28' }} />);
    expect(screen.getByRole('button', { name: /Real module session/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Other session/ })).toBeInTheDocument();
  });
});

it('requires backend preview and an explicit exceptional time before saving', async () => {
  const onSave = vi.fn().mockResolvedValue(undefined);
  const issue = { id: 'coaching:2027-03', title: 'Monthly Coaching Meeting 03', reason: 'Known teaching conflict', alternativeTimes: ['10:00'] };
  const onPreview = vi.fn().mockResolvedValueOnce({ complete: false, preferences: {}, issues: [issue], recurring: {}, status: 'provisional_unverified' })
    .mockResolvedValueOnce({ complete: true, preferences: {}, issues: [], recurring: {}, status: 'provisional_unverified' });
  render(<SupportPreferences data={data()} readOnly={false} busy={false} error="" onSave={onSave} onPreview={onPreview} />);
  expect(screen.getByRole('option', { name: /Day 31/ })).toBeDisabled();
  fireEvent.change(screen.getByLabelText('Preferred recurring day'), { target: { value: '25' } });
  fireEvent.change(screen.getByLabelText('Preferred MCM time (UK)'), { target: { value: '09:00' } });
  expect(screen.getByRole('button', { name: 'Save meeting preferences' })).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: 'Calculate recurring schedule' }));
  expect(await screen.findByText('Known teaching conflict')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Save meeting preferences' })).toBeDisabled();
  fireEvent.change(screen.getByLabelText(/approve an alternative time/), { target: { value: '10:00' } });
  fireEvent.click(screen.getByRole('button', { name: 'Calculate recurring schedule' }));
  await waitFor(() => expect(screen.getByRole('button', { name: 'Save meeting preferences' })).toBeEnabled());
  fireEvent.click(screen.getByRole('button', { name: 'Save meeting preferences' }));
  await waitFor(() => expect(onSave).toHaveBeenCalled());
  expect(onSave.mock.calls[0][0].recurring.coaching).toEqual({ key: '25', time: '09:00', exceptions: { 'coaching:2027-03': '10:00' } });
  expect(screen.getByText(/no calendar slots, bookings, invitations or Teams links/)).toBeInTheDocument();
});

it('retains a dirty draft on a newer academic context and requires reload before save', () => {
  const current = data(); const props = { readOnly: false, busy: false, error: '', onSave: vi.fn() };
  const { rerender } = render(<SupportPreferences data={current} {...props} />);
  fireEvent.change(screen.getByLabelText('Preferred recurring day'), { target: { value: '25' } });
  rerender(<SupportPreferences data={{ ...current, contextKey: 'new-decision' }} {...props} />);
  expect(screen.getByText(/Your draft is retained/)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Save meeting preferences' })).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: 'Reload latest schedule' }));
  expect(screen.getByLabelText('Preferred recurring day')).toHaveValue('');
});

it('does not infer a recurrence from individual historical preferences', () => {
 const current=data(); current.preferences={'coaching:2027-02':{date:'2027-02-25',time:'09:00'}};
 render(<SupportPreferences data={current} readOnly={false} busy={false} error="" onSave={vi.fn()} />);
 expect(screen.getByLabelText('Preferred recurring day')).toHaveValue('');
 expect(screen.getByText(/no day or time has been inferred/)).toBeInTheDocument();
});

it('safe setup state and submitted-learner calendar use no academic write endpoints', async () => {
  api.getCalendar.mockResolvedValue({ status: 'setup_required', message: 'Storage awaiting approval.' });
  const { rerender } = render(<PersonalLearningCalendar kind="apprenticeship" learnerId="5" />);
  expect(await screen.findByText('Storage awaiting approval.')).toBeInTheDocument();
  api.getCalendar.mockResolvedValue(data());
  rerender(<PersonalLearningCalendar kind="apprenticeship" learnerId="5" refreshKey="new" />);
  expect(await screen.findByText('Proposed schedule awaiting the academic decision')).toBeInTheDocument();
  expect(api.savePreferences).not.toHaveBeenCalled(); expect(api.syncSessions).not.toHaveBeenCalled();
});

it('staff sees approved state without automatically saving or reconciling', async () => {
  const value = data(); value.academic.status = 'approved'; value.reconciliationRequired = true;
  api.getCalendar.mockResolvedValue(value);
  render(<PersonalLearningCalendar kind="apprenticeship" learnerId="5" readOnly staff />);
  expect(await screen.findByText('Approved learning schedule')).toBeInTheDocument();
  expect(api.reconcileCalendar).not.toHaveBeenCalled(); expect(screen.queryByRole('button', { name: 'Save meeting preferences' })).not.toBeInTheDocument();
});

function fourReviewData(): CalendarData {
  const value = data();
  const reviews = ['Planning 1', 'Planning 2', 'MarTech 1', 'MarTech 2'].map((name, index) => {
    const date = ['2027-03-01', '2027-05-01', '2027-07-01', '2027-09-01'][index];
    return { id: `progress:module:${index}`, title: name, type: 'progress' as const, dates: [date], minutes: 50,
      required: true, windowStart: date, windowEnd: date.slice(0, 8) + '14', equivalencePending: index >= 2,
      options: { [date]: [{ time: '13:00', verified: false, compatibleWithOriginal: true }] } };
  });
  value.requirements.push(...reviews);
  value.preferences = Object.fromEntries(reviews.slice(2).map(row => [row.id, { date: row.dates[0], time: '13:00', status: 'unverified_preference' }]));
  value.pendingRequirementIds = [...value.pendingRequirementIds, ...reviews.slice(0, 2).map(row => row.id)];
  value.scheduleUpdated = true;
  value.scheduleNotification = { id: 'persisted-update', acknowledged: false, academicStatus: 'provisional', teachingChanged: true,
    changedModules: [{ moduleId: 'technology', name: 'Marketing Technology', kind: 'changed' }],
    additionalReviews: reviews.slice(0, 2).map(row => ({ id: row.id, title: row.title })), rescheduling: [] };
  return value;
}

it('shows all four reviews by default, including saved alternative reviews pending equivalence', () => {
  const current = fourReviewData();
  render(<SupportPreferences data={current} readOnly={false} busy={false} error="" onSave={vi.fn()} />);
  expect(screen.getByText('4 provisional Progress Reviews · Showing 4 of 4')).toBeInTheDocument();
  expect(screen.getByText('MarTech 1', { selector: 'strong' })).toBeInTheDocument();
  expect(screen.getAllByText(/academic equivalence pending assessor review/)).toHaveLength(2);
  expect(screen.getAllByText('Saved preference retained.')).toHaveLength(2);
  expect(screen.getByLabelText('Show outstanding preferences only')).not.toBeChecked();
  fireEvent.click(screen.getByLabelText('Show outstanding preferences only'));
  expect(screen.getByText('4 provisional Progress Reviews · Showing 2 of 4')).toBeInTheDocument();
  expect(screen.queryByText('MarTech 1', { selector: 'strong' })).not.toBeInTheDocument();
});

it('uses one review weekday/time without individual selectors and preserves saved evidence', async () => {
 const current=fourReviewData(); const save=vi.fn().mockResolvedValue(undefined);
 const onPreview=vi.fn().mockResolvedValue({complete:true,preferences:{},issues:[],recurring:{},status:'provisional_unverified'});
 render(<SupportPreferences data={current} readOnly={false} busy={false} error="" onSave={save} onPreview={onPreview} />);
 expect(screen.queryByLabelText('Date for Planning 1')).not.toBeInTheDocument();
 expect(screen.getByText(/Required attendees: Learner, Skills Coach and Manager/)).toBeInTheDocument();
 fireEvent.change(screen.getByLabelText('Preferred review weekday'),{target:{value:'1'}});
 fireEvent.change(screen.getByLabelText('Preferred review time (UK)'),{target:{value:'13:00'}});
 fireEvent.click(screen.getByRole('button',{name:'Calculate recurring schedule'}));
 await waitFor(()=>expect(screen.getByRole('button',{name:'Save meeting preferences'})).toBeEnabled());
 fireEvent.click(screen.getByRole('button',{name:'Save meeting preferences'}));
 await waitFor(()=>expect(save).toHaveBeenCalled());
 expect(save.mock.calls[0][0].recurring.progress).toEqual({key:'1',time:'13:00',exceptions:{}});
 expect(current.preferences['progress:module:2'].date).toEqual('2027-07-01');
});

it('shows project weekday patterns with the original coaching-month identity', () => {
 const current=data();current.schedulingRules={version:2,category:'project',programmeId:'PCP_L6',weekdays:[2,3,4]};
 current.recurringOptions={coaching:[{key:'next:2',label:'Wednesday - First week of next month',disabled:false,reason:'',times:[]}],progress:[2,3,4].map(day=>({key:String(day),label:['Wednesday','Thursday','Friday'][day-2],disabled:false,reason:'',times:[]}))};
 current.preferences={'coaching:2027-02':{date:'2027-03-03',time:'11:00',end:'2027-03-03T11:50:00Z'}};
 render(<SupportPreferences data={current} readOnly={false} busy={false} error="" onSave={vi.fn()} />);
 expect(screen.getByLabelText('Preferred recurring weekday pattern')).toBeInTheDocument();
 expect(screen.getByText(/Wednesday, Thursday, Friday in the final seven days/)).toBeInTheDocument();
 expect(within(screen.getByLabelText('Preferred review weekday')).queryByRole('option',{name:/Tuesday/})).not.toBeInTheDocument();
 expect(within(screen.getByLabelText('Preferred review weekday')).getByRole('option',{name:/Friday/})).toBeInTheDocument();
 expect(within(screen.getByLabelText('Preferred review weekday')).getAllByRole('option')).toHaveLength(4);
 fireEvent.click(screen.getByText('Preview all monthly preferences'));
 expect(screen.getByText('Coaching month: 2027-02')).toBeInTheDocument();
 expect(screen.getByText(/Wed, 3 Mar 2027/)).toBeInTheDocument();
});

it('retains a retired Tuesday preference for review and allows an explicit Friday replacement', () => {
 const current=data();current.schedulingRules={version:4,category:'project',programmeId:'APM_L4',weekdays:[2,3,4]};
 current.recurringPreferences={coaching:{key:'last:1',time:'11:00',exceptions:{}}};
 current.recurringOptions={coaching:[{key:'last:4',label:'Friday - Last week of month',disabled:false,reason:'',times:[{time:'11:00',coverage:1,total:1}]}],progress:[]};
 current.preferences={'coaching:2027-02':{date:'2027-02-23',time:'11:00',status:'needs_rescheduling'}};
 render(<SupportPreferences data={current} readOnly={false} busy={false} error="" onSave={vi.fn()} onPreview={vi.fn()} />);
 const selector=screen.getByLabelText('Preferred recurring weekday pattern');
 expect(selector).toHaveValue('last:1');
 expect(within(selector).getByRole('option',{name:'Previous preference - review required'})).toBeDisabled();
 fireEvent.change(selector,{target:{value:'last:4'}});
 expect(selector).toHaveValue('last:4');
 expect(screen.getByRole('button',{name:'Calculate recurring schedule'})).toBeEnabled();
 expect(current.preferences['coaching:2027-02'].date).toBe('2027-02-23');
});

it('shows the responsible Tutor and flags a protected ownership change without replacing the saved name', () => {
 const current=data();current.schedulingRules={version:4,category:'project',programmeId:'PCP_L6',weekdays:[2,3,4]};
 current.preferences={'coaching:2027-02':{date:'2027-02-26',time:'11:00',ownership:{version:1,status:'resolved',staffUuid:'stable-staff-uuid',role:'tutor',name:'Original Tutor'}}};
 current.ownershipIssues=[{requirementId:'coaching:2027-02',code:'ownership_commitment_review',message:'Existing commitment requires ownership review.',protected:true}];
 render(<SupportPreferences data={current} readOnly busy={false} error="" onSave={vi.fn()} />);
 fireEvent.click(screen.getByText('Preview all monthly preferences'));
 expect(screen.getByText(/Responsible Tutor: Original Tutor. Calendar availability is unverified/)).toBeInTheDocument();
 expect(screen.getByText('Existing commitment requires ownership review.')).toBeInTheDocument();
 expect(screen.getByText(/Required attendees: Learner and Tutor/)).toBeInTheDocument();
});

it('keeps unresolved ownership as an unverified draft and prevents reservation confirmation', async () => {
 const current=data();current.recurringPreferences={coaching:{key:'25',time:'09:00',exceptions:{}}};
 const preview={preferences:{'coaching:2027-02':{date:'2027-02-25',time:'09:00',ownership:{version:1,status:'unresolved' as const,staffUuid:null,message:'No eligible local Tutor assignment.'}}},complete:true,ownershipReady:false,issues:[],status:'provisional_unverified',recurring:current.recurringPreferences};
 const save=vi.fn();render(<SupportPreferences data={current} readOnly={false} busy={false} error="" onSave={save} onPreview={vi.fn().mockResolvedValue(preview)} reservationMode />);
 fireEvent.click(screen.getByRole('button',{name:'Calculate recurring schedule'}));
 await screen.findByText(/Responsible staff unresolved: No eligible local Tutor assignment/);
 expect(screen.getByRole('button',{name:'Save meeting preferences'})).toBeDisabled();
 expect(save).not.toHaveBeenCalled();
});

it('shows the central fifty-minute duration while preserving an older confirmed meeting duration', () => {
 const current=fourReviewData();
 current.policy={meeting_minutes:50,coaching_minutes:50,review_minutes:50};
 current.preferences['coaching:2027-02']={date:'2027-02-25',time:'11:00',start:'2027-02-25T11:00:00Z',end:'2027-02-25T11:50:00Z'};
 current.preferences['progress:module:2']={date:'2027-07-01',time:'13:00',start:'2027-07-01T12:00:00Z',end:'2027-07-01T13:00:00Z',status:'confirmed',externalEventId:'existing-event'};
 render(<SupportPreferences data={current} readOnly={false} busy={false} error="" onSave={vi.fn()} />);
 expect(screen.getByText(/applicable future months.*provisional duration 50 minutes/)).toBeInTheDocument();
 fireEvent.click(screen.getByText('Preview all monthly preferences'));
 expect(screen.getByText(/11:00-11:50 UK - 50 minutes/)).toBeInTheDocument();
 expect(screen.getByText(/13:00-14:00 UK - 60 minutes/)).toBeInTheDocument();
 expect(screen.getByText('Existing confirmed meeting - unchanged.')).toBeInTheDocument();
});

it('renders persisted occurrence timestamps without regenerating events from a recurring specification', () => {
 const current=data();
 current.occurrenceStorage='normalized';
 current.recurringPreferences={coaching:{key:'31',time:'09:00',exceptions:{}}};
 current.events=[{id:'coaching:2027-02',occurrenceId:'persisted-mcm-id',title:'Persisted February coaching',type:'coaching',
   start:'2027-02-25T11:00:00Z',end:'2027-02-25T11:50:00Z',status:'unverified_preference',month:'2027-02',booked:false}];
 current.occurrences=[{id:'persisted-mcm-id',type:'coaching',learnerId:5,requirementId:'coaching:2027-02',status:'unverified_preference',required:true,
   date:'2027-02-25',start:'2027-02-25T11:00:00Z',end:'2027-02-25T11:50:00Z',durationMinutes:50}];
 render(<CalendarContent data={current} onSave={vi.fn()} />);
 fireEvent.click(screen.getByRole('button',{name:/Persisted February coaching, 11:00/}));
 expect(within(screen.getByRole('dialog')).getByText(/11:00.*11:50/)).toBeInTheDocument();
 expect(screen.queryByRole('button',{name:/Persisted February coaching, 09:00/})).not.toBeInTheDocument();
});

it('keeps a persistent named update, focuses affected preferences, and explicitly acknowledges it', async () => {
  const current = fourReviewData();
  api.getCalendar.mockResolvedValue(current);
  api.acknowledgeCalendarUpdate.mockResolvedValue({ ...current, revision: 2, scheduleUpdated: false,
    scheduleNotification: { ...current.scheduleNotification, acknowledged: true } });
  render(<PersonalLearningCalendar kind="apprenticeship" learnerId="5" />);
  expect(await screen.findByText('Your learning schedule has been updated')).toBeInTheDocument();
  expect(screen.getByText('Marketing Technology: delivery changed')).toBeInTheDocument();
  expect(screen.getByText(/Additional reviews: 2/)).toBeInTheDocument();
  expect(screen.queryByText(/approved Suitability/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Review updated schedule' }));
  await waitFor(() => expect(screen.getByLabelText('Preferred recurring day')).toHaveFocus());
  expect(screen.getByText('Your learning schedule has been updated')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Mark update reviewed' }));
  await waitFor(() => expect(api.acknowledgeCalendarUpdate).toHaveBeenCalledWith('apprenticeship', '5', current));
  await waitFor(() => expect(screen.queryByText('Your learning schedule has been updated')).not.toBeInTheDocument());
  expect(api.savePreferences).not.toHaveBeenCalled();
});
