import {fireEvent,render,screen,waitFor,within} from '@testing-library/react';
import {expect,it,vi} from 'vitest';
import {SupportPreferences} from '../SupportPreferences';
import type {CalendarData,RecurringPreview,Requirement} from '../types';

const programmes=['ME_L4','MM_L6','APM_L4','PCP_L6'];
function fixture(code='MM_L6'):CalendarData {
 const project=code==='APM_L4'||code==='PCP_L6',allowed=project?[2,3,4]:[0,1,2,3,4];
 const days=(month:string,count:number,first=1)=>Array.from({length:count},(_,i)=>`2027-${month}-${String(first+i).padStart(2,'0')}`);
 const reviews=([['03',1],['05',2]] as const).map(([month,reviewNumber]):Requirement=>{
  const calendarDates=days(month,14);
  return {id:`progress:a:${reviewNumber}`,type:'progress',title:`Module A — Progress Review ${reviewNumber}`,moduleName:'Module A',reviewNumber,minutes:50,required:true,
   dates:calendarDates.filter(day=>allowed.includes((new Date(day+'T12:00Z').getUTCDay()+6)%7)),calendarDates,allowedWeekdays:allowed,windowStart:calendarDates[0],windowEnd:calendarDates[13]};
 });
 const mcmDate=project?'2027-02-26':'2027-02-25',mcmKey=project?'last:4':'weekday:3:2027-02-25';
 const required:Requirement[]=[{id:'coaching:2027-02',type:'coaching',title:'Monthly coaching',month:'2027-02',dates:days('02',9,20),minutes:50,required:true},...reviews];
 return {status:'ready',revision:1,contextKey:'ctx',academic:{status:'provisional',programmeId:code},schedulingRules:{version:project?4:6,category:project?'project':'marketing',programmeId:code,
  weekdays:project?[2,3,4]:[0,1,2,3,4,5,6],reviewPreferenceMode:'week_weekday',reviewWeekdays:allowed},requirements:required,
  recurringPreferences:{coaching:{key:mcmKey,time:'11:00',exceptions:{}},progress:{key:'week:1:2',time:'13:00',exceptions:{}}},
  recurringOptions:{coaching:[{key:mcmKey,label:project?'Friday — Last week':'Thursday — 25 Feb',disabled:false,reason:'',times:[{time:'11:00',coverage:1,total:1}]}],
   progress:reviews[0].calendarDates!.map(date=>{
    const parsed=new Date(date+'T12:00Z'),weekday=(parsed.getUTCDay()+6)%7,week=Number(date.slice(-2))<=7?1:2;
    return {key:`week:${week}:${weekday}`,label:new Intl.DateTimeFormat('en-GB',{weekday:'long',timeZone:'UTC'}).format(parsed)+' — '+new Intl.DateTimeFormat('en-GB',{day:'numeric',month:'short',timeZone:'UTC'}).format(parsed),referenceDate:date,weekday,week,disabled:!allowed.includes(weekday),reason:'',
     times:['11:00','13:00','14:00','16:30'].map(time=>({time,coverage:time==='16:30'?0:2,total:2}))};
   })},
  appointmentOptions:Object.fromEntries(required.map(item=>[item.id,Object.fromEntries(item.dates.map(date=>[date,['11:00','13:00','14:00']]))])),
  preferences:{'coaching:2027-02':{date:mcmDate,time:'11:00',status:'unverified_preference'},'progress:a:1':{date:'2027-03-03',time:'13:00',status:'unverified_preference'},'progress:a:2':{date:'2027-05-05',time:'13:00',status:'unverified_preference'}},
  contingentRequirements:[],pendingRequirementIds:[],changeSummary:{preserved:[],affected:[],restoredModules:[],changedDeliveries:[],added:[],superseded:[]},scheduleUpdated:false,issues:[],sessionCoverageComplete:true,events:[],monthlyDays:[],preferencesComplete:true,reconciliationRequired:false,monthlyDay:null,monthlyTime:'11:00'};
}
const props={readOnly:false,busy:false,error:'',onSave:vi.fn().mockResolvedValue(undefined)};
const checked={ready:true,loading:false,error:'',issues:[],retry:vi.fn(),interact:vi.fn()};
const result=(value:CalendarData):RecurringPreview=>({complete:true,ownershipReady:true,preferences:value.preferences,issues:[],recurring:{},status:'provisional_unverified'});

it.each(programmes)('shows week controls and authoritative weekday restrictions for %s without modifying MCM',code=>{
 const value=fixture(code);render(<SupportPreferences {...props} data={value} availability={checked}/>);
 expect(screen.getByLabelText('Preferred review week')).toHaveValue('1');
 const days=within(screen.getByLabelText('Preferred review weekday'));
 expect(days.getByRole('option',{name:/Saturday.*Weekend/})).toBeDisabled();
 expect(days.getByRole('option',{name:/Sunday.*Weekend/})).toBeDisabled();
 expect(days.getByRole('option',{name:/Wednesday — 3 Mar/})).toBeEnabled();
 if(code==='APM_L4'||code==='PCP_L6'){
  expect(days.getByRole('option',{name:/Monday.*Not eligible/})).toBeDisabled();
  expect(days.getByRole('option',{name:/Tuesday.*Not eligible/})).toBeDisabled();
  expect(screen.getByLabelText('Preferred recurring weekday pattern')).toHaveValue('last:4');
 }else expect(days.getByRole('option',{name:'Tuesday — 2 Mar'})).toBeEnabled();
 expect(within(screen.getByLabelText('Preferred review time (UK)')).getByRole('option',{name:'13:00'})).toBeEnabled();
 expect(within(screen.getByLabelText('Preferred review time (UK)')).getByRole('option',{name:'16:30'})).toBeDisabled();
 expect(screen.queryByText(/some meetings need another date or time/)).not.toBeInTheDocument();
});

it.each(programmes)('calculates the second week for %s on Save and retains exact MCM selections',async code=>{
 const value=fixture(code),next=structuredClone(value);next.preferences['progress:a:1'].date='2027-03-10';next.preferences['progress:a:2'].date='2027-05-12';
 const preview=vi.fn().mockResolvedValue(result(next)),save=vi.fn();
 render(<SupportPreferences {...props} data={value} onPreview={preview} onSave={save} availability={checked}/>);
 fireEvent.change(screen.getByLabelText('Preferred review week'),{target:{value:'2'}});
 expect(preview).not.toHaveBeenCalled();fireEvent.click(screen.getByRole('button',{name:'Save meeting preferences'}));
 await waitFor(()=>expect(preview).toHaveBeenCalledTimes(1));
 expect(preview.mock.calls[0][0].progress).toEqual({key:'week:2:2',time:'13:00',exceptions:{}});
 expect(preview.mock.calls[0][3]).toEqual({'coaching:2027-02':{date:value.preferences['coaching:2027-02'].date,time:'11:00'}});
 await screen.findByText(/Wed, 10 Mar 2027/);expect(screen.getByText(/Wed, 12 May 2027/)).toBeVisible();
 expect(save).not.toHaveBeenCalled();
});

it.each([['week',undefined,undefined,'2','2027-03-10','13:00'],['date','2027-03-04',undefined,undefined,'2027-03-04','13:00'],
 ['time',undefined,'14:00',undefined,'2027-03-03','14:00'],['both','2027-03-11','11:00',undefined,'2027-03-11','11:00']])('edits one PR %s without moving another PR or MCM',async(_kind,date,time,week,expectedDate,expectedTime)=>{
 const value=fixture('PCP_L6'),next=structuredClone(value);next.preferences['progress:a:1']={date:expectedDate!,time:expectedTime!,status:'unverified_preference'};
 const preview=vi.fn().mockResolvedValue(result(next));
 render(<SupportPreferences {...props} data={value} onPreview={preview} availability={checked}/>);
 fireEvent.click(screen.getByText('Review Progress Review dates'));
 fireEvent.click(screen.getByRole('button',{name:'Edit Module A — PR1'}));
 if(week)fireEvent.change(screen.getByLabelText('Review week for Module A — PR1'),{target:{value:week}});
 if(date)fireEvent.change(screen.getByLabelText('Review date for Module A — PR1'),{target:{value:date}});
 if(time)fireEvent.change(screen.getByLabelText('Review time (UK) for Module A — PR1'),{target:{value:time}});
 fireEvent.click(screen.getByRole('button',{name:'Save meeting preferences'}));
 await waitFor(()=>expect(preview).toHaveBeenCalledTimes(1));
 expect(preview.mock.calls[0][0].progress.exceptions).toEqual({'progress:a:1':{date:expectedDate,time:expectedTime},'progress:a:2':{date:'2027-05-05',time:'13:00'}});
 expect(preview.mock.calls[0][3]).toEqual({'coaching:2027-02':{date:'2027-02-26',time:'11:00'},'progress:a:2':{date:'2027-05-05',time:'13:00'}});
});

it('lists disabled project weekdays and weekends in the individual editor and offers only verified non-conflicting 50-minute slots',()=>{
 const value=fixture('APM_L4');value.appointmentOptions!['progress:a:1']['2027-03-03']=['11:00','13:00'];
 value.preferences['coaching:2027-02']={date:'2027-03-03',time:'11:30',status:'unverified_preference'};
 render(<SupportPreferences {...props} data={value} availability={checked}/>);
 fireEvent.click(screen.getByText('Review Progress Review dates'));fireEvent.click(screen.getByRole('button',{name:'Edit Module A — PR1'}));
 const dates=within(screen.getByLabelText('Review date for Module A — PR1'));
 expect(dates.getByRole('option',{name:/Monday, 1 Mar 2027.*Not eligible/})).toBeDisabled();
 expect(dates.getByRole('option',{name:/Tuesday, 2 Mar 2027.*Not eligible/})).toBeDisabled();
 expect(dates.getByRole('option',{name:/Saturday, 6 Mar 2027.*Weekend/})).toBeDisabled();
 expect(dates.getByRole('option',{name:/Wednesday, 10 Mar 2027/})).toBeEnabled();
 const times=within(screen.getByLabelText('Review time (UK) for Module A — PR1'));
 expect(times.queryByRole('option',{name:'11:00'})).not.toBeInTheDocument();
 expect(times.getByRole('option',{name:'13:00'})).toBeEnabled();
 expect(times.queryByRole('option',{name:'14:00'})).not.toBeInTheDocument();
});

it('preserves legacy review dates until an explicit week and weekday choice',async()=>{
 const value=fixture();value.recurringPreferences!.progress={key:'2',time:'13:00',exceptions:{}};
 const preview=vi.fn().mockResolvedValue(result(value));
 render(<SupportPreferences {...props} data={value} onPreview={preview} availability={checked}/>);
 expect(screen.getByText(/Your saved review dates are preserved/)).toBeVisible();
 expect(screen.getByLabelText('Preferred review week')).toHaveValue('');
 expect(screen.getByLabelText('Preferred review weekday')).toBeDisabled();
 await new Promise(resolve=>setTimeout(resolve,250));expect(preview).not.toHaveBeenCalled();
 fireEvent.change(screen.getByLabelText('Preferred review week'),{target:{value:'2'}});
 fireEvent.change(screen.getByLabelText('Preferred review weekday'),{target:{value:'week:2:2'}});
 fireEvent.click(screen.getByRole('button',{name:'Save meeting preferences'}));
 await waitFor(()=>expect(preview).toHaveBeenCalledTimes(1));
 expect(preview.mock.calls[0][0].progress.key).toBe('week:2:2');
});

it('protects active learner reservations and confirmed/historical reviews but retains the Manager replacement route',()=>{
 const value=fixture();value.preferences['progress:a:1'].status='confirmed';value.preferences['progress:a:2'].status='historical';
 value.requirements[1].organiser={name:'Current assignment is not historical ownership',role:'coach'};
 value.reservation={enabled:true,id:'hold',status:'temporarily_reserved',version:1,expiresAt:'2027-01-03T09:00:00Z',rebookingRequired:false};
 const original=structuredClone(value);
 const {rerender}=render(<SupportPreferences {...props} data={value} availability={checked}/>);
 expect(screen.getByLabelText('Preferred review week')).toBeDisabled();
 fireEvent.click(screen.getByText('Review Progress Review dates'));
 expect(screen.queryByRole('button',{name:'Edit Module A — PR1'})).not.toBeInTheDocument();
 expect(screen.queryByText(/Current assignment is not historical ownership/)).not.toBeInTheDocument();
 expect(value).toEqual(original);
 value.preferences['progress:a:1'].status='unverified_preference';
 rerender(<SupportPreferences {...props} data={value} progressOnly availability={checked}/>);
 expect(screen.getByLabelText('Preferred review week')).toBeEnabled();
});

it('keeps a completed preview across equivalent parent JSON objects and never auto-saves or loops',async()=>{
 const value=fixture(),preview=vi.fn().mockResolvedValue(result(value)),save=vi.fn();
 const {rerender}=render(<SupportPreferences {...props} data={value} progressOnly onPreview={preview} onSave={save} availability={checked}/>);
 fireEvent.change(screen.getByLabelText('Preferred review time (UK)'),{target:{value:'14:00'}});
 await waitFor(()=>expect(preview).toHaveBeenCalledTimes(1));
 await waitFor(()=>expect(screen.getByRole('button',{name:'Save meeting preferences'})).toBeEnabled());
 rerender(<SupportPreferences {...props} data={{...value,recurringPreferences:structuredClone(value.recurringPreferences)}} progressOnly onPreview={preview} onSave={save} availability={checked}/>);
 await new Promise(resolve=>setTimeout(resolve,250));
 expect(preview).toHaveBeenCalledTimes(1);expect(save).not.toHaveBeenCalled();
 expect(screen.getByRole('button',{name:'Save meeting preferences'})).toBeEnabled();
});

it('shows the already resolved exact delivery Tutor when an unavailable review has no preview preference',async()=>{
 const value=fixture('PCP_L6');value.requirements[1].organiser={name:'Module delivery Tutor',role:'tutor',staffUuid:'verified-staff'};
 value.appointmentOptions!['progress:a:1']['2027-03-10']=['11:00','14:00'];
 const response={...result(value),complete:false,preferences:{'coaching:2027-02':value.preferences['coaching:2027-02'],'progress:a:2':value.preferences['progress:a:2']},
  issues:[{id:'progress:a:1',title:'PR1',reason:'Unavailable',alternativeTimes:[]}]};
 const preview=vi.fn().mockResolvedValue(response);
 render(<SupportPreferences {...props} data={value} onPreview={preview} availability={checked}/>);
 fireEvent.change(screen.getByLabelText('Preferred review week'),{target:{value:'2'}});
 fireEvent.click(screen.getByRole('button',{name:'Save meeting preferences'}));
 await screen.findByText('Tutor: Module delivery Tutor');
 await screen.findByText('Choose another eligible date or available time for this review.');
 fireEvent.click(screen.getByRole('button',{name:'Edit Module A — PR1'}));
 expect(screen.getByText('Choose another eligible date or available time for this review.')).toBeVisible();
 expect(screen.queryByText('Choose another available time or date for this review.')).not.toBeInTheDocument();
});
