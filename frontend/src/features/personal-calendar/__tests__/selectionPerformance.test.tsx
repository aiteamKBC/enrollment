import {act,fireEvent,render,screen,waitFor,within} from '@testing-library/react';
import {expect,it,vi} from 'vitest';
import {SupportPreferences} from '../SupportPreferences';
import type {CalendarData,RecurringPreview} from '../types';

function data(code='MM_L6'):CalendarData{
 const project=['APM_L4','PCP_L6'].includes(code),key=project?'last:4':'weekday:1:2027-02-23';
 const prefs={'coaching:2027-02':{date:'2027-02-23',time:'11:00'},'progress:a:1':{date:'2027-03-03',time:'13:00'}};
 const clocks=[{time:'11:00',coverage:1,total:1},{time:'14:00',coverage:1,total:1}];
 return {status:'ready',revision:1,contextKey:'ctx',academic:{status:'provisional'},availabilityMode:'on_demand',
  schedulingRules:{version:6,category:project?'project':'marketing',weekdays:project?[2,3,4]:[0,1,2,3,4],coachingRecurrence:project?undefined:'weekday',reviewPreferenceMode:'week_weekday'},
  requirements:[{id:'coaching:2027-02',type:'coaching',title:'February',month:'2027-02',dates:['2027-02-23','2027-02-25'],minutes:50,required:true},
   {id:'progress:a:1',type:'progress',title:'Module A PR1',moduleName:'Module A',reviewNumber:1,dates:['2027-03-03','2027-03-10'],calendarDates:['2027-03-03','2027-03-10'],minutes:50,required:true}],
  recurringPreferences:{coaching:{key,time:'11:00',exceptions:{}},progress:{key:'week:1:2',time:'13:00',exceptions:{}}},
  recurringOptions:{coaching:[{key,label:'Tuesday',disabled:false,reason:'',times:clocks},
    {key:project?'last:3':'weekday:3:2027-02-25',label:'Thursday',disabled:false,reason:'',times:clocks}],
   progress:[1,2].map(week=>({key:`week:${week}:2`,label:'Wednesday',week,weekday:2,referenceDate:week===1?'2027-03-03':'2027-03-10',disabled:false,reason:'',times:[{time:'13:00',coverage:1,total:1},{time:'14:00',coverage:1,total:1}]}))},
  appointmentOptions:{'coaching:2027-02':{'2027-02-23':['11:00','14:00'],'2027-02-25':['14:00']},'progress:a:1':{'2027-03-03':['13:00','14:00'],'2027-03-10':['14:00']}},
  preferences:prefs,contingentRequirements:[],issues:[],pendingRequirementIds:[],changeSummary:{preserved:[],affected:[],restoredModules:[],changedDeliveries:[],added:[],superseded:[]},
  events:[],monthlyDays:[],preferencesComplete:true,reconciliationRequired:false,monthlyDay:null,monthlyTime:'',scheduleUpdated:false,sessionCoverageComplete:true,reservation:{enabled:true,id:null,status:'draft',version:null,expiresAt:null,rebookingRequired:false}};
}
const checked={ready:true,usable:true,loading:false,error:'',issues:[],retry:vi.fn(),interact:vi.fn()};
const props={busy:false,readOnly:false,error:''};

it.each(['ME_L4','MM_L6','APM_L4','PCP_L6'])('keeps all five selector changes local for %s until Reserve and explicit confirmation',async code=>{
 const value=data(code),preview=vi.fn().mockResolvedValue({complete:true,ownershipReady:true,preferences:value.preferences,issues:[],recurring:value.recurringPreferences} as RecurringPreview),save=vi.fn().mockResolvedValue(undefined);
 render(<SupportPreferences {...props} data={value} onSave={save} onPreview={preview} availability={checked}/>);
 const project=['APM_L4','PCP_L6'].includes(code);
 fireEvent.change(screen.getByLabelText(project?'Preferred recurring weekday pattern':'Preferred recurring weekday'),{target:{value:project?'last:3':'weekday:3:2027-02-25'}});
 fireEvent.change(screen.getByLabelText('Preferred MCM time (UK)'),{target:{value:'14:00'}});
 fireEvent.change(screen.getByLabelText('Preferred review week'),{target:{value:'2'}});
 fireEvent.change(screen.getByLabelText('Preferred review weekday'),{target:{value:'week:2:2'}});
 fireEvent.change(screen.getByLabelText('Preferred review time (UK)'),{target:{value:'14:00'}});
 await new Promise(resolve=>setTimeout(resolve,300));
 expect(preview).not.toHaveBeenCalled();expect(save).not.toHaveBeenCalled();
 expect(screen.getByLabelText('Preferred review week')).toBeEnabled();
 expect(screen.queryByRole('button',{name:'Calculate recurring schedule'})).not.toBeInTheDocument();
 fireEvent.click(screen.getByRole('button',{name:'Reserve complete schedule (48 hours)'}));
 const confirm=await screen.findByRole('button',{name:'Confirm reservation (48 hours)'});
 expect(preview).toHaveBeenCalledTimes(1);expect(save).not.toHaveBeenCalled();
 expect(screen.getByText(/Review your meeting dates below/)).toBeVisible();
 fireEvent.click(confirm);await waitFor(()=>expect(save).toHaveBeenCalledTimes(1));
});

it('prevents duplicate confirmations while preserving a failed reservation draft',async()=>{
 const value=data(),preview=vi.fn().mockResolvedValue({complete:true,ownershipReady:true,preferences:value.preferences,issues:[],recurring:value.recurringPreferences});
 let finish!:(value?:unknown)=>void;
 const save=vi.fn().mockReturnValue(new Promise(resolve=>{finish=resolve;}));
 render(<SupportPreferences {...props} data={value} onSave={save} onPreview={preview} availability={checked}/>);
 fireEvent.change(screen.getByLabelText('Preferred MCM time (UK)'),{target:{value:'14:00'}});
 fireEvent.click(screen.getByRole('button',{name:'Reserve complete schedule (48 hours)'}));
 const confirm=await screen.findByRole('button',{name:'Confirm reservation (48 hours)'});
 fireEvent.click(confirm);fireEvent.click(confirm);
 expect(save).toHaveBeenCalledTimes(1);await act(async()=>finish());
});

it('keeps verified coaching choices usable when only the review horizon has failed',()=>{
 const value=data();value.recurringOptions!.progress.forEach(option=>option.times=[]);
 render(<SupportPreferences {...props} data={value} onSave={vi.fn()} onPreview={vi.fn()} availability={{...checked,ready:false,issues:[{requirementId:'progress:a:1',message:'Unavailable'}]}}/>);
 expect(screen.getByLabelText('Preferred recurring weekday')).toBeEnabled();
 expect(within(screen.getByLabelText('Preferred MCM time (UK)')).getByRole('option',{name:'11:00'})).toBeEnabled();
 expect(screen.getByRole('button',{name:'Retry review times'})).toBeEnabled();
 expect(screen.queryByText('Meeting times are currently unavailable')).not.toBeInTheDocument();
});

it('retains a fresh partial result and lets an available appointment be edited without background calculation',async()=>{
 const value=data(),save=vi.fn(),preview=vi.fn().mockResolvedValue({complete:false,ownershipReady:true,
  preferences:{'coaching:2027-02':value.preferences['coaching:2027-02']},issues:[{id:'progress:a:1',title:'PR1',reason:'Unavailable',alternativeTimes:[]}],recurring:value.recurringPreferences});
 render(<SupportPreferences {...props} data={value} onSave={save} onPreview={preview} availability={checked}/>);
 fireEvent.change(screen.getByLabelText('Preferred review week'),{target:{value:'2'}});
 fireEvent.click(screen.getByRole('button',{name:'Reserve complete schedule (48 hours)'}));
 await screen.findByText('Choose another eligible date or available time for this review.');
 expect(save).not.toHaveBeenCalled();
 fireEvent.click(screen.getByRole('button',{name:'Change February 2027 meeting'}));
 fireEvent.change(screen.getByLabelText('Meeting time (UK) for February 2027'),{target:{value:'14:00'}});
 await new Promise(resolve=>setTimeout(resolve,300));expect(preview).toHaveBeenCalledTimes(1);
 expect(screen.getByLabelText('Preferred review week')).toBeEnabled();
});
