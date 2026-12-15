import type {Requirement} from './types';
import {parseDate,longDate} from './dates';

export function ReviewAppointmentEditor({item,date,time,weekday,options,blocked,expanded,hasIssue,onToggle,onChange,onRetry}:{
 item:Requirement;date:string;time:string;weekday:number;options:Record<string,string[]>;blocked:boolean;expanded:boolean;hasIssue?:boolean;
 onToggle:()=>void;onChange:(value:{date?:string;time?:string})=>void;onRetry?:()=>void;
}) {
 const title=item.moduleName?`${item.moduleName} — PR${item.reviewNumber}`:item.title;
 const week=date?(Number(date.slice(-2))<=7?1:2):undefined;
 const times=options[date]??[];
 return <div className="plc-month-editor">
  <button type="button" disabled={blocked} aria-expanded={expanded} onClick={onToggle}>Edit {title}</button>
  {expanded&&<div className="plc-three-columns">
   <label className="plc-label">Review week for {title}<select aria-label={`Review week for ${title}`} value={week??''} disabled={blocked}
    onChange={event=>{const selected=Number(event.target.value);onChange({date:item.dates.find(day=>(Number(day.slice(-2))<=7?1:2)===selected&&(parseDate(day).getUTCDay()+6)%7===weekday)??''});}}>
    <option value="">Choose week</option><option value="1">First week (1st–7th)</option><option value="2">Second week (8th–14th)</option>
   </select></label>
   <label className="plc-label">Review date for {title}<select aria-label={`Review date for ${title}`} value={date} disabled={blocked} onChange={event=>onChange({date:event.target.value})}>
    <option value="">Choose date</option>{date&&!(item.calendarDates??item.dates).includes(date)&&<option value={date} disabled>{longDate(date)} — unavailable</option>}
    {(item.calendarDates??item.dates).map(day=>{
     const parsed=parseDate(day),weekday=(parsed.getUTCDay()+6)%7,weekend=weekday>4,eligible=item.dates.includes(day);
     const label=new Intl.DateTimeFormat('en-GB',{weekday:'long',day:'numeric',month:'short',year:'numeric',timeZone:'UTC'}).format(parsed);
     return <option key={day} value={day} disabled={!eligible||weekend||!options[day]?.length}>{label}{weekend?' — Weekend':!eligible?' — Not eligible':!options[day]?.length?' — Unavailable':''}</option>;
    })}
   </select></label>
   <label className="plc-label">Review time (UK) for {title}<select aria-label={`Review time (UK) for ${title}`} value={times.includes(time)?time:''} disabled={blocked||!date||!item.dates.includes(date)||!times.length} onChange={event=>onChange({time:event.target.value})}>
    <option value="">Choose time</option>{times.map(clock=><option key={clock} value={clock}>{clock}</option>)}
   </select></label>
   {!date&&<p role="status">Choose an eligible date inside this review window.</p>}
   {!hasIssue&&date&&time&&!times.includes(time)&&<p role="status">Choose another available time or date for this review.</p>}
   {!Object.keys(options).length&&<p role="status">No available review time was found. <button type="button" disabled={!onRetry} onClick={onRetry}>Retry review times</button> or contact your enrolment team.</p>}
  </div>}
 </div>;
}
