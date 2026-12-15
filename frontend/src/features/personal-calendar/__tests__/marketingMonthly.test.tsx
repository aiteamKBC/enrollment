import {fireEvent,render,screen,waitFor,within} from '@testing-library/react';
import {expect,it,vi} from 'vitest';
import {SupportPreferences} from '../SupportPreferences';
import type {CalendarData,RecurringPreview} from '../types';
import {proposedMonthlyDate,recurringChoice} from '../marketingRecurrence';

function fixture():CalendarData {
 const months=['02','03','04'];
 return {status:'ready',revision:1,contextKey:'context',academic:{status:'provisional'},schedulingRules:{category:'marketing',version:5,weekdays:[0,1,2,3,4,5,6],coachingWindowStartDay:20},
  requirements:months.map(month=>({id:'coaching:2027-'+month,type:'coaching',title:'Monthly coaching '+month,month:'2027-'+month,dates:Array.from({length:new Date(Date.UTC(2027,Number(month),0)).getUTCDate()-19},(_,i)=>`2027-${month}-${i+20}`),minutes:50,required:true})),
  recurringOptions:{coaching:Array.from({length:12},(_,n)=>({key:String(n+20),label:'Day '+(n+20),disabled:false,reason:'',times:['11:00','13:00','14:00','16:30'].map(time=>({time,coverage:time==='16:30'?0:n===11?1:2,total:3}))})),progress:[]},
  recurringPreferences:{coaching:{key:'25',time:'11:00',exceptions:{}}},
  appointmentOptions:Object.fromEntries(months.map(month=>['coaching:2027-'+month,Object.fromEntries(Array.from({length:new Date(Date.UTC(2027,Number(month),0)).getUTCDate()-19},(_,i)=>i+20).filter(day=>![0,6].includes(new Date(Date.UTC(2027,Number(month)-1,day)).getUTCDay())).map(day=>[`2027-${month}-${day}`,['11:00','13:00','14:00']]))])),
  preferences:Object.fromEntries(months.map(month=>['coaching:2027-'+month,{date:`2027-${month}-25`,time:'11:00',status:'unverified_preference'}])),
  contingentRequirements:[],pendingRequirementIds:[],changeSummary:{preserved:[],affected:[]},scheduleUpdated:false,issues:[],sessionCoverageComplete:true,monthlyDay:25,monthlyTime:'11:00'} as CalendarData;
}
const props={readOnly:false,busy:false,error:'',onSave:vi.fn().mockResolvedValue(undefined)};
const checked={ready:true,loading:false,error:'',issues:[],retry:vi.fn(),interact:vi.fn()};

function weekdayFixture(programmeId='MM_L6'):CalendarData {
 const value=fixture();
 value.schedulingRules={...value.schedulingRules!,version:6,programmeId,coachingRecurrence:'weekday',coachingWeekdays:[0,1,2,3,4]};
 value.recurringPreferences={coaching:{key:'weekday:1:2027-02-23',time:'11:00',exceptions:{}}};
 value.preferences=Object.fromEntries(value.requirements.map(item=>[item.id,{date:proposedMonthlyDate(item,value.recurringPreferences!.coaching!.key),time:'11:00',status:'unverified_preference'}]));
 weekdayOptions(value);
 return value;
}
function weekdayOptions(value:CalendarData) {
 const first=value.requirements.find(item=>item.type==='coaching'&&!['confirmed','historical'].includes(value.preferences[item.id]?.status??'')&&!value.preferences[item.id]?.externalEventId)!;
 value.recurringOptions!.coaching=first.dates.map(date=>{
  const parsed=new Date(date+'T12:00:00Z'),weekday=(parsed.getUTCDay()+6)%7;
  return {key:`weekday:${weekday}:${date}`,referenceDate:date,weekday,label:new Intl.DateTimeFormat('en-GB',{weekday:'long',timeZone:'UTC'}).format(parsed)+' — '+new Intl.DateTimeFormat('en-GB',{day:'numeric',month:'short',timeZone:'UTC'}).format(parsed),disabled:weekday>4,reason:'',
   times:['11:00','13:00','14:00','16:30'].map(time=>({time,coverage:time==='16:30'||weekday>4?0:3,total:3}))};
 });
}

it.each(['ME_L4','MM_L6'])('shows actual reference dates for %s with disabled weekends and clean times',programme=>{
 const value=weekdayFixture(programme);
 render(<SupportPreferences {...props} data={value} availability={checked}/>);
 expect(screen.getByText(/Reference month:/)).toHaveTextContent('February 2027');
 const days=within(screen.getByLabelText('Preferred recurring weekday'));
 expect(days.getByRole('option',{name:'Saturday — 20 Feb — Weekend'})).toBeDisabled();
 expect(days.getByRole('option',{name:'Sunday — 21 Feb — Weekend'})).toBeDisabled();
 expect(days.getByRole('option',{name:'Tuesday — 23 Feb'})).toBeEnabled();
 expect(days.queryByRole('option',{name:'Day 25'})).not.toBeInTheDocument();
 expect(screen.getByLabelText('Preferred recurring weekday')).toHaveValue('weekday:1:2027-02-23');
 expect(within(screen.getByLabelText('Preferred MCM time (UK)')).getByRole('option',{name:'16:30'})).toBeDisabled();
});

it('clearly reports a reference window containing only weekends without offering an invalid weekday',()=>{
 const value=weekdayFixture();value.recurringOptions!.coaching=value.recurringOptions!.coaching.filter(option=>option.weekday!>4);
 render(<SupportPreferences {...props} data={value} availability={checked}/>);
 expect(screen.getByText(/No eligible weekday is available in the reference month/)).toBeVisible();
 expect(screen.getByLabelText('Preferred MCM time (UK)')).toBeDisabled();
});

it('preserves the exact later reference date when a month has two occurrences of a weekday',async()=>{
 const value=weekdayFixture();value.requirements=value.requirements.filter(item=>item.month!=='2027-02');weekdayOptions(value);
 value.recurringPreferences={};value.preferences={};
 const preview=vi.fn().mockResolvedValue({complete:true,preferences:{},issues:[],recurring:{}});
 render(<SupportPreferences {...props} data={value} onPreview={preview} availability={checked}/>);
 const days=within(screen.getByLabelText('Preferred recurring weekday'));
 expect(days.getByRole('option',{name:'Tuesday — 23 Mar'})).toBeEnabled();
 expect(days.getByRole('option',{name:'Tuesday — 30 Mar'})).toBeEnabled();
 fireEvent.change(screen.getByLabelText('Preferred recurring weekday'),{target:{value:'weekday:1:2027-03-30'}});
 fireEvent.change(screen.getByLabelText('Preferred MCM time (UK)'),{target:{value:'11:00'}});
 fireEvent.click(screen.getByRole('button',{name:'Save meeting preferences'}));
 await waitFor(()=>expect(preview).toHaveBeenCalledTimes(1));
 expect(preview.mock.calls[0][0].coaching.key).toBe('weekday:1:2027-03-30');
 expect(proposedMonthlyDate(value.requirements[0],'weekday:1:2027-03-30')).toBe('2027-03-30');
 expect(proposedMonthlyDate(value.requirements[1],'weekday:1:2027-03-30')).toBe('2027-04-20');
});

it('retains saved numeric preferences and dates until an explicit weekday selection',async()=>{
 const value=weekdayFixture();value.recurringPreferences={coaching:{key:'25',time:'11:00',exceptions:{}}};
 value.preferences['coaching:2027-02'].date='2027-02-25';
 const original=structuredClone(value),preview=vi.fn().mockResolvedValue({complete:false,preferences:{},issues:[],recurring:{}});
 render(<SupportPreferences {...props} data={value} onPreview={preview} availability={checked}/>);
 expect(screen.getByText(/Your saved calendar-day schedule is preserved/)).toBeVisible();
 expect(screen.getByLabelText('Preferred recurring weekday')).toHaveValue('25');
 expect(screen.getByLabelText('Preferred MCM time (UK)')).toBeDisabled();
 await new Promise(resolve=>setTimeout(resolve,250));expect(preview).not.toHaveBeenCalled();expect(value).toEqual(original);
 fireEvent.change(screen.getByLabelText('Preferred recurring weekday'),{target:{value:'weekday:1:2027-02-23'}});
 fireEvent.click(screen.getByRole('button',{name:'Save meeting preferences'}));
 await waitFor(()=>expect(preview).toHaveBeenCalledTimes(1));
 expect(preview.mock.calls[0][0].coaching).toEqual({key:'weekday:1:2027-02-23',time:'11:00',exceptions:{}});
});

it('displays a later reference month without rewriting a saved weekday anchor or override',async()=>{
 const value=weekdayFixture();value.preferences['coaching:2027-02'].status='confirmed';weekdayOptions(value);
 value.recurringPreferences!.coaching!.exceptions={'coaching:2027-04':{date:'2027-04-26',time:'13:00'}};
 const preview=vi.fn().mockResolvedValue({complete:true,preferences:{},issues:[],recurring:{}});
 render(<SupportPreferences {...props} data={value} onPreview={preview} availability={checked}/>);
 expect(screen.getByText(/Reference month:/)).toHaveTextContent('March 2027');
 expect(screen.getByLabelText('Preferred recurring weekday')).toHaveValue('weekday:1:2027-03-23');
 expect(value.recurringPreferences!.coaching!.key).toBe('weekday:1:2027-02-23');
 expect(recurringChoice(value.recurringOptions!.coaching,value.recurringPreferences!.coaching!.key)?.referenceDate).toBe('2027-03-23');
 fireEvent.change(screen.getByLabelText('Preferred MCM time (UK)'),{target:{value:'14:00'}});
 fireEvent.click(screen.getByRole('button',{name:'Save meeting preferences'}));
 await waitFor(()=>expect(preview).toHaveBeenCalledTimes(1));
 expect(preview.mock.calls[0][0].coaching.key).toBe('weekday:1:2027-02-23');
});

it.each([['date only','2027-03-30',undefined],['time only',undefined,'13:00'],['both','2027-03-29','14:00']])('preserves weekday preferences when editing one month: %s',async(_kind,date,time)=>{
 const value=weekdayFixture(),preview=vi.fn().mockResolvedValue({complete:true,preferences:value.preferences,issues:[],recurring:{}});
 render(<SupportPreferences {...props} data={value} onPreview={preview} availability={checked}/>);
 fireEvent.click(screen.getByText('Review monthly meeting dates'));
 fireEvent.click(screen.getByRole('button',{name:'Change March 2027 meeting'}));
 if(date)fireEvent.change(screen.getByLabelText('Meeting date for March 2027'),{target:{value:date}});
 if(time)fireEvent.change(screen.getByLabelText('Meeting time (UK) for March 2027'),{target:{value:time}});
 fireEvent.click(screen.getByRole('button',{name:'Save meeting preferences'}));
 await waitFor(()=>expect(preview).toHaveBeenCalledTimes(1));
 expect(preview.mock.calls[0][0].coaching.exceptions['coaching:2027-03']).toEqual({date:date??'2027-03-23',time:time??'11:00'});
 expect(preview.mock.calls[0][3]).toEqual({'coaching:2027-02':{date:'2027-02-23',time:'11:00'},'coaching:2027-04':{date:'2027-04-20',time:'11:00'}});
});

it.each([['time only',undefined,'13:00','2027-02-25'],['date only','2027-02-22',undefined,'2027-02-22'],['both','2027-02-22','14:00','2027-02-22']])('edits an available monthly appointment: %s, preserving every other selection',async(_kind,date,time,expectedDate)=>{
 const value=fixture(),save=vi.fn().mockResolvedValue(undefined);
 const changed={date:expectedDate!,time:time??'11:00',status:'unverified_preference'};
 const next={...value.preferences,'coaching:2027-02':changed};
 const preview=vi.fn().mockResolvedValue({complete:true,ownershipReady:true,preferences:next,issues:[],recurring:{}} as RecurringPreview);
 render(<SupportPreferences {...props} data={value} onSave={save} onPreview={preview} availability={checked}/>);
 fireEvent.click(screen.getByText('Review monthly meeting dates'));
 fireEvent.click(screen.getByRole('button',{name:'Change February 2027 meeting'}));
 if(date)fireEvent.change(screen.getByLabelText('Meeting date for February 2027'),{target:{value:date}});
 expect(screen.getByLabelText('Meeting time (UK) for February 2027')).toBeVisible();
 if(time)fireEvent.change(screen.getByLabelText('Meeting time (UK) for February 2027'),{target:{value:time}});
 expect(screen.getByRole('button',{name:'Save meeting preferences'})).toBeEnabled();
 fireEvent.click(screen.getByRole('button',{name:'Save meeting preferences'}));
 await waitFor(()=>expect(preview).toHaveBeenCalledTimes(1));
 expect(preview.mock.calls[0][0].coaching.exceptions['coaching:2027-02']).toEqual({date:expectedDate,time:time??'11:00'});
 expect(preview.mock.calls[0][3]).toEqual({'coaching:2027-03':{date:'2027-03-25',time:'11:00'},'coaching:2027-04':{date:'2027-04-25',time:'11:00'}});
 await waitFor(()=>expect(screen.getByRole('button',{name:'Save meeting preferences'})).toBeEnabled());
 fireEvent.click(screen.getByRole('button',{name:'Save meeting preferences'}));
 await waitFor(()=>expect(save).toHaveBeenCalledTimes(1));
 expect(save.mock.calls[0][0].preferences['coaching:2027-02']).toEqual({date:expectedDate,time:time??'11:00'});
 expect(save.mock.calls[0][0].preferences['coaching:2027-03']).toEqual({date:'2027-03-25',time:'11:00'});
});

it('keeps a recurring day with a missing date selectable and identifies that month without automatic replacement',async()=>{
 const value=fixture();value.preferences={};
 const preview=vi.fn().mockResolvedValue({complete:false,preferences:{},issues:[{id:'coaching:2027-02',title:'February coaching',reason:'Preferred day does not exist',alternativeTimes:[]}],recurring:{}});
 render(<SupportPreferences {...props} data={value} onPreview={preview} availability={checked}/>);
 expect(within(screen.getByLabelText('Preferred recurring day')).getByRole('option',{name:'Day 31'})).toBeEnabled();
 fireEvent.change(screen.getByLabelText('Preferred recurring day'),{target:{value:'31'}});
 fireEvent.change(screen.getByLabelText('Preferred MCM time (UK)'),{target:{value:'14:00'}});
 fireEvent.click(screen.getByRole('button',{name:'Save meeting preferences'}));
 await screen.findByText(/The preferred day is outside this month/);
 expect(screen.getByRole('button',{name:'Save meeting preferences'})).toBeEnabled();
 fireEvent.click(screen.getByRole('button',{name:'Change February 2027 meeting'}));
 expect(screen.getByLabelText('Meeting date for February 2027')).toHaveValue('');
 expect(screen.getByLabelText('Meeting time (UK) for February 2027')).toHaveValue('');
 fireEvent.change(screen.getByLabelText('Meeting date for February 2027'),{target:{value:'2027-02-22'}});
 fireEvent.click(screen.getByRole('button',{name:'Save meeting preferences'}));
 await waitFor(()=>expect(preview).toHaveBeenCalledTimes(2));
 expect(preview.mock.calls[1][0].coaching.exceptions['coaching:2027-02']).toEqual({date:'2027-02-22',time:'14:00'});
 expect(within(screen.getByLabelText('Meeting date for February 2027')).queryByRole('option',{name:/19 Feb/})).not.toBeInTheDocument();
});

it('uses clean recurring times and disables times unavailable for every month without disabling a partial day',()=>{
 render(<SupportPreferences {...props} data={fixture()} availability={checked}/>);
 const times=within(screen.getByLabelText('Preferred MCM time (UK)'));
 expect(times.getByRole('option',{name:'11:00',exact:true})).toBeEnabled();
 expect(times.getByRole('option',{name:'16:30',exact:true})).toBeDisabled();
 expect(screen.queryByText(/some meetings need another date or time/)).not.toBeInTheDocument();
 expect(within(screen.getByLabelText('Preferred recurring day')).getByRole('option',{name:'Day 31'})).toBeEnabled();
});

it.each(['ME_L4','MM_L6'])('calculates %s only on Save, expands monthly outcomes and does not save an incomplete result',async(programmeId)=>{
 const value=fixture();value.recurringPreferences={};value.preferences={};
 value.schedulingRules!.programmeId=programmeId;
 const save=vi.fn(),preview=vi.fn().mockResolvedValue({complete:false,preferences:{'coaching:2027-02':{date:'2027-02-25',time:'11:00'}},
  issues:[{id:'coaching:2027-04',title:'April',reason:'Unavailable',alternativeTimes:[]}],recurring:{}});
 const {rerender}=render(<SupportPreferences {...props} data={value} onPreview={preview} onSave={save} availability={checked}/>);
 fireEvent.change(screen.getByLabelText('Preferred recurring day'),{target:{value:'25'}});
 expect(preview).not.toHaveBeenCalled();
 fireEvent.change(screen.getByLabelText('Preferred MCM time (UK)'),{target:{value:'11:00'}});
 fireEvent.click(screen.getByRole('button',{name:'Save meeting preferences'}));
 await screen.findByText('Available');
 expect(preview).toHaveBeenCalledTimes(1);
 expect(screen.getByText('Needs a change')).toBeVisible();
 expect(screen.getByText('This date falls on a weekend. Choose another date.')).toBeVisible();
 expect(screen.getByText('1 monthly meeting needs a change. Other available meetings are kept.')).toBeVisible();
 rerender(<SupportPreferences {...props} data={value} onPreview={preview} onSave={save} availability={checked}/>);
 await new Promise(resolve=>setTimeout(resolve,250));
 expect(preview).toHaveBeenCalledTimes(1);expect(save).not.toHaveBeenCalled();
 expect(save).not.toHaveBeenCalled();
});

it('shows disabled named weekends and unavailable weekdays, with only verified non-conflicting full-duration times',()=>{
 const value=fixture();value.appointmentOptions!['coaching:2027-02']['2027-02-22']=['11:00','13:00'];
 delete value.appointmentOptions!['coaching:2027-02']['2027-02-23'];
 value.requirements.push({id:'progress:a:1',type:'progress',title:'Existing PR',dates:['2027-02-22'],minutes:50,required:true});
 value.preferences['progress:a:1']={date:'2027-02-22',time:'11:30',status:'unverified_preference'};
 render(<SupportPreferences {...props} data={value} availability={checked}/>);
 fireEvent.click(screen.getByText('Review monthly meeting dates'));
 fireEvent.click(screen.getByRole('button',{name:'Change February 2027 meeting'}));
 const dates=within(screen.getByLabelText('Meeting date for February 2027'));
 expect(dates.getByRole('option',{name:'20 February 2027 — Saturday — Weekend'})).toBeDisabled();
 expect(dates.getByRole('option',{name:'21 February 2027 — Sunday — Weekend'})).toBeDisabled();
 expect(dates.getByRole('option',{name:'23 February 2027 — Tuesday — Unavailable'})).toBeDisabled();
 expect(dates.getByRole('option',{name:'22 February 2027 — Monday'})).toBeEnabled();
 fireEvent.change(screen.getByLabelText('Meeting date for February 2027'),{target:{value:'2027-02-22'}});
 const times=within(screen.getByLabelText('Meeting time (UK) for February 2027'));
 expect(times.queryByRole('option',{name:'11:00',exact:true})).not.toBeInTheDocument();
 expect(times.getByRole('option',{name:'13:00',exact:true})).toBeEnabled();
 expect(times.queryByRole('option',{name:'14:00',exact:true})).not.toBeInTheDocument();
 expect(screen.getByLabelText('Meeting time (UK) for February 2027')).toHaveValue('');
 expect(value.preferences['coaching:2027-03'].time).toBe('11:00');
});

it('never calculates or reserves an incomplete preference while required reviews have no preference',async()=>{
 const value=fixture();value.requirements.push({id:'progress:a:1',type:'progress',title:'PR',dates:['2027-03-02'],minutes:50,required:true});
 const preview=vi.fn().mockResolvedValue({complete:true,preferences:value.preferences,issues:[],recurring:{}});
 render(<SupportPreferences {...props} data={value} onPreview={preview} availability={checked}/>);
 fireEvent.change(screen.getByLabelText('Preferred MCM time (UK)'),{target:{value:'14:00'}});
 await new Promise(resolve=>setTimeout(resolve,250));expect(preview).not.toHaveBeenCalled();
 expect(screen.getByRole('button',{name:'Save meeting preferences'})).toBeDisabled();
});

it('does not automatically preview when Graph availability failed or a reservation is active',async()=>{
 const preview=vi.fn();
 const {rerender}=render(<SupportPreferences {...props} data={fixture()} onPreview={preview} availability={{...checked,ready:false,error:'Graph unavailable'}}/>);
 expect(screen.getByLabelText('Preferred MCM time (UK)')).toBeDisabled();
 const value=fixture();value.reservation={enabled:true,id:'held',status:'temporarily_reserved',version:1,expiresAt:'2027-01-03T08:00:00Z',rebookingRequired:false};
 rerender(<SupportPreferences {...props} data={value} onPreview={preview} availability={checked}/>);
 await new Promise(resolve=>setTimeout(resolve,250));expect(preview).not.toHaveBeenCalled();
 expect(screen.getByLabelText('Preferred recurring day')).toBeDisabled();
});

it('recalculates global day and time, clears monthly overrides and retains valid PR selections',async()=>{
 const value=fixture();value.recurringPreferences!.coaching!.exceptions={'coaching:2027-02':{date:'2027-02-22',time:'13:00'}};
 value.recurringPreferences!.progress={key:'1',time:'13:00',exceptions:{}};
 value.requirements.push({id:'progress:a:1',type:'progress',title:'Existing PR',dates:['2027-03-02'],minutes:50,required:true});
 value.preferences['progress:a:1']={date:'2027-03-02',time:'13:00',status:'unverified_preference'};
 const preview=vi.fn().mockResolvedValue({complete:true,preferences:{},issues:[],recurring:{}});
 render(<SupportPreferences {...props} data={value} onPreview={preview} availability={checked}/>);
 fireEvent.change(screen.getByLabelText('Preferred recurring day'),{target:{value:'20'}});
 fireEvent.change(screen.getByLabelText('Preferred MCM time (UK)'),{target:{value:'14:00'}});
 fireEvent.click(screen.getByRole('button',{name:'Save meeting preferences'}));
 await waitFor(()=>expect(preview).toHaveBeenCalledTimes(1));
 expect(preview.mock.calls[0][0].coaching).toEqual({key:'20',time:'14:00',exceptions:{}});
 expect(preview.mock.calls[0][3]).toEqual({'progress:a:1':{date:'2027-03-02',time:'13:00'}});
});

it('protects confirmed appointments and an active hold without changing its original deadline',()=>{
 const value=fixture();value.preferences['coaching:2027-02'].status='confirmed';
 value.reservation={enabled:true,id:'active',status:'temporarily_reserved',version:1,expiresAt:'2027-01-03T08:00:00Z',rebookingRequired:false};
 const original=structuredClone(value);
 render(<SupportPreferences {...props} data={value} availability={checked}/>);
 expect(screen.getByLabelText('Preferred recurring day')).toBeDisabled();
 fireEvent.click(screen.getByText('Review monthly meeting dates'));
 expect(screen.queryByRole('button',{name:'Change February 2027 meeting'})).not.toBeInTheDocument();
 expect(screen.getByRole('button',{name:'Change March 2027 meeting'})).toBeDisabled();
 expect(screen.queryByRole('button',{name:'Reserve complete schedule (48 hours)'})).not.toBeInTheDocument();
 expect(value).toEqual(original);
});

it('does not offer a global edit when every MCM is already confirmed, including older records without a reservation',()=>{
 const value=fixture();for(const pref of Object.values(value.preferences))pref.status='confirmed';
 render(<SupportPreferences {...props} data={value} availability={checked}/>);
 expect(screen.getByLabelText('Preferred recurring day')).toBeDisabled();
 expect(screen.getByLabelText('Preferred MCM time (UK)')).toBeDisabled();
});

it('offers retry for a month with no available dates without changing other appointments',()=>{
 const value=fixture(),retry=vi.fn();value.appointmentOptions!['coaching:2027-02']={};
 render(<SupportPreferences {...props} data={value} availability={{...checked,retry}}/>);
 fireEvent.click(screen.getByText('Review monthly meeting dates'));
 fireEvent.click(screen.getByRole('button',{name:'Change February 2027 meeting'}));
 fireEvent.click(screen.getByRole('button',{name:'Retry meeting times'}));
 expect(retry).toHaveBeenCalledTimes(1);
 expect(value.preferences['coaching:2027-03']).toEqual({date:'2027-03-25',time:'11:00',status:'unverified_preference'});
});
