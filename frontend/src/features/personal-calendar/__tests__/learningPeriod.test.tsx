import {render,renderHook,screen} from '@testing-library/react';
import {expect,it,vi} from 'vitest';
import {SupportPreferences} from '../SupportPreferences';
import {useMeetingAvailability} from '../useMeetingAvailability';
import type {CalendarData,Requirement} from '../types';

vi.mock('../api',()=>({getMeetingAvailability:vi.fn()}));
import {getMeetingAvailability} from '../api';

function data(code='MM_L6',ppl=true):CalendarData {
 const project=['APM_L4','PCP_L6'].includes(code);
 const rows=(type:'coaching'|'progress',count:number):Requirement[]=>Array.from({length:count},(_,i)=>({id:`${type}:${i}`,type,title:`${type} ${i}`,minutes:50,dates:[],required:true}));
 return {status:'ready',contextKey:'ctx',revision:0,availabilityMode:'on_demand',
  academic:{status:'provisional',period:{start:'2027-02-01',end:'2028-06-30'}},
  supportPeriod:{version:1,status:'ready',mode:ppl?'proposed':'home',issues:[],
   learningPeriod:{start:ppl?'2027-02-03':'2027-02-01',end:ppl?'2028-01-23':'2028-06-30'},
   mcmPeriod:{start:ppl?'2027-02-03':'2027-02-01',end:ppl?'2028-01-31':'2028-06-30'},mcmExtended:ppl},
  schedulingRules:{version:6,category:project?'project':'marketing',weekdays:project?[2,3,4]:[0,1,2,3,4,5,6]},
  requirements:[...rows('coaching',ppl?12:17),...rows('progress',ppl?6:8)],preferences:{},contingentRequirements:[],
  issues:[],changeSummary:{preserved:[],affected:[]},monthlyTime:'',monthlyDay:null} as CalendarData;
}
const props={readOnly:false,busy:false,error:'',onSave:vi.fn()};

it.each(['ME_L4','MM_L6','APM_L4','PCP_L6'])('shows authoritative proposed boundaries and actual counts for %s',code=>{
 render(<SupportPreferences {...props} data={data(code)}/>);
 expect(screen.getByText('Your proposed learning period')).toBeVisible();
 expect(screen.getByText(/3 Feb 2027.*23 Jan 2028/)).toBeVisible();
 expect(screen.getByText('Based on your selected modules.')).toBeVisible();
 expect(screen.getByText(/Monthly coaching can be scheduled until.*31 Jan 2028/)).toBeVisible();
 expect(screen.getByText('12 monthly meetings · 50 minutes each')).toBeVisible();
 expect(screen.getByText('6 reviews · 50 minutes per review')).toBeVisible();
});

it('shows original home training dates for verified no-PPL and restores changed counts',()=>{
 const view=render(<SupportPreferences {...props} data={data('MM_L6',false)}/>);
 expect(screen.getByText('Your learning period')).toBeVisible();
 expect(screen.getByText(/1 Feb 2027.*30 Jun 2028/)).toBeVisible();
 expect(screen.getByText('17 monthly meetings · 50 minutes each')).toBeVisible();
 expect(screen.getByText('8 reviews · 50 minutes per review')).toBeVisible();
 expect(screen.queryByText(/Monthly coaching can be scheduled until/)).not.toBeInTheDocument();
 view.rerender(<SupportPreferences {...props} data={{...data(),contextKey:'changed'}}/>);
 expect(screen.getByText('12 monthly meetings · 50 minutes each')).toBeVisible();
});

it('incomplete proposal shows one actionable instruction, no shortened period or booking controls',()=>{
 const value=data();value.supportPeriod={version:1,status:'unavailable',learningPeriod:null,mcmPeriod:null,
  issues:[{code:'proposal_incomplete',message:'Complete and save your module selections in Your Modules first.'}]};
 render(<SupportPreferences {...props} data={value}/>);
 expect(screen.getByRole('status')).toHaveTextContent('Complete and save your module selections');
 expect(screen.queryByText('Your proposed learning period')).not.toBeInTheDocument();
 expect(screen.queryByRole('button',{name:/Save/})).not.toBeInTheDocument();
});

it('does not request staff availability while the authoritative period is unavailable',()=>{
 vi.mocked(getMeetingAvailability).mockClear();
 const value=data();value.supportPeriod={version:1,status:'unavailable',learningPeriod:null,mcmPeriod:null,issues:[]};
 const hook=renderHook(()=>useMeetingAvailability('apprenticeship','synthetic',value));
 expect(hook.result.current.enabled).toBe(false);
 expect(getMeetingAvailability).not.toHaveBeenCalled();
});

it('retains the verified empty approved plan without manufacturing booking requirements',()=>{
 const value=data();value.supportPeriod={version:1,status:'ready',mode:'approved',learningPeriod:null,mcmPeriod:null,noMeetingsRequired:true,issues:[]};
 render(<SupportPreferences {...props} data={value}/>);
 expect(screen.getByText('No support meetings are required under your approved learning plan.')).toBeVisible();
 expect(screen.queryByRole('button',{name:/Save/})).not.toBeInTheDocument();
 vi.mocked(getMeetingAvailability).mockClear();
 const hook=renderHook(()=>useMeetingAvailability('apprenticeship','synthetic',value));
 expect(hook.result.current.enabled).toBe(false);expect(getMeetingAvailability).not.toHaveBeenCalled();
});
