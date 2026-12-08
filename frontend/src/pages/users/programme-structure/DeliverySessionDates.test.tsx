import { beforeEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { CurriculumContent } from './CatalogCurriculumContent';
import { SessionDateBadges, deliveryDateLabel, type ComponentSession } from './DeliverySessionDates';
import { ScheduledCurriculumContent } from './ScheduledCurriculumContent';
import type { Delivery, SourceCurriculum } from './catalogApi';

const mocks=vi.hoisted(()=>({request:vi.fn()}));
vi.mock('./catalogApi',()=>({catalogRequest:mocks.request}));
const curriculum: SourceCurriculum={weeks:[{id:'week-2',week:2,content:'Marketing definitions',source_status:'active',planned_otj_hours:'7.00',hours_state:'available',components:[
  {id:'live',type:'live_session',source_status:'active',planned_otj_hours:'2.50',hours_state:'available'},
  ...['quiz','video','podcast','reading','powerpoint'].map(type=>({id:type,type,source_status:'active',planned_otj_hours:'0.50',hours_state:'available' as const})),
]}]};
const session=(extra:Partial<ComponentSession>={}):ComponentSession=>({id:'schedule-row',programme_id:'programme',cohort_id:'cohort',group_id:'group',
  delivery_id:'delivery',curriculum_revision_id:'revision',week_id:'week-2',week_number:2,component_id:'live',source_module_id:'module',source_week_id:'week',source_component_id:'component',
  source_key:'component:one',live_session_id:'',occurrence_id:'',authored_delivery_date:'2027-02-09',delivery_date:'2027-02-09',
  start_at:'2027-02-09T09:00:00Z',end_at:'2027-02-09T11:00:00Z',title:'Session',status:'active',date_basis:'authored',match_basis:'authored_component',...extra});
const delivery={id:'delivery',group_id:'group',revision:1,curriculum:{id:'revision',number:3,weekly_topics:[{week:2,content:'Marketing definitions'}],ksbs:[],source_curriculum:curriculum}} as Delivery;
beforeEach(()=>vi.clearAllMocks());

it('shows a compact source-backed date only beside live session components, preserving hours and snapshot',()=>{
  const before=JSON.stringify(curriculum);
  render(<CurriculumContent topics={delivery.curriculum.weekly_topics} ksbs={[]} sourceCurriculum={curriculum} deliverySessions={[session()]} />);
  fireEvent.click(screen.getByText('Week 2'));
  expect(screen.getByText('09 Feb 2027')).toBeInTheDocument();
  expect(screen.getByText('2.50 planned OTJ hours')).toBeInTheDocument();
  for(const type of ['quiz','video','podcast','reading','powerpoint']){
    const row=screen.getByText(type,{exact:true}).closest('li')!;
    expect(within(row).queryByText('09 Feb 2027')).not.toBeInTheDocument();
  }
  expect(JSON.stringify(curriculum)).toBe(before);
  expect(screen.getByLabelText(/Saved LMS delivery date; no linked session occurrence/)).toBeInTheDocument();
});

it('preserves multiple actual occurrences including different times on the same day',()=>{
  render(<SessionDateBadges sessions={[session({date_basis:'occurrence',occurrence_id:'one'}),session({id:'two',date_basis:'occurrence',occurrence_id:'two',start_at:'2027-02-09T13:00:00Z',end_at:'2027-02-09T15:00:00Z'})]} />);
  expect(screen.getAllByText('09 Feb 2027')).toHaveLength(2);
  expect(screen.getByText('· 09:00–11:00 UK')).toBeInTheDocument();
  expect(screen.getByText('· 13:00–15:00 UK')).toBeInTheDocument();
});

it('displays each different occurrence date and marks missing times and cancellation',()=>{
  render(<SessionDateBadges sessions={[session({date_basis:'occurrence',occurrence_id:'one'}),session({id:'two',date_basis:'occurrence',delivery_date:'2027-02-16',start_at:null,end_at:null,status:'cancelled'})]} />);
  expect(screen.getByText('16 Feb 2027')).toBeInTheDocument();
  expect(screen.getByText('· Time unavailable')).toBeInTheDocument();
  expect(screen.getByText('· cancelled')).toBeInTheDocument();
});

it('never creates a date from a week number and leaves reusable template content without delivery badges',()=>{
  const {rerender}=render(<CurriculumContent topics={delivery.curriculum.weekly_topics} ksbs={[]} sourceCurriculum={curriculum} deliverySessions={[]} />);
  fireEvent.click(screen.getByText('Week 2'));
  expect(screen.getByText('Delivery date unavailable')).toBeInTheDocument();
  rerender(<CurriculumContent topics={delivery.curriculum.weekly_topics} ksbs={[]} sourceCurriculum={curriculum} />);
  expect(screen.queryByText('Delivery date unavailable')).not.toBeInTheDocument();
  expect(deliveryDateLabel('2027-02-31')).toBe('Delivery date unavailable');
});

it('reads exact delivery/revision/group scope and refreshes after Sync Now without duplicates',async()=>{
  mocks.request.mockResolvedValue({state:'ready',delivery_id:'delivery',curriculum_revision_id:'revision',records:[session(),session({id:'wrong',group_id:'other',delivery_date:'2027-03-01'})]});
  const {rerender}=render(<ScheduledCurriculumContent programmeId="programme" delivery={delivery} refreshKey={0} />);
  fireEvent.click(screen.getByText('Week 2'));
  expect(await screen.findByText('09 Feb 2027')).toBeInTheDocument();
  expect(screen.queryByText('01 Mar 2027')).not.toBeInTheDocument();
  expect(mocks.request.mock.calls[0][0]).toBe('programmes/programme/deliveries/delivery/session-schedule/');
  mocks.request.mockResolvedValue({state:'ready',delivery_id:'delivery',curriculum_revision_id:'revision',records:[session({delivery_date:'2027-02-12'})]});
  rerender(<ScheduledCurriculumContent programmeId="programme" delivery={delivery} refreshKey={1} />);
  expect(await screen.findByText('12 Feb 2027')).toBeInTheDocument();
  expect(screen.queryByText('09 Feb 2027')).not.toBeInTheDocument();
  expect(mocks.request).toHaveBeenCalledTimes(2);
  expect(mocks.request.mock.calls.every(([,options])=>!options.method)).toBe(true);
});

it('shows an unavailable state on setup/source errors without hiding pinned content',async()=>{
  mocks.request.mockResolvedValue({state:'setup_required',delivery_id:'delivery',curriculum_revision_id:'revision',records:[]});
  render(<ScheduledCurriculumContent programmeId="programme" delivery={delivery} />);
  expect(await screen.findByText('Session delivery dates are awaiting setup.')).toBeInTheDocument();
  expect(screen.getByText('Weekly topics')).toBeInTheDocument();
});
