import {useCallback,useEffect,useRef,useState} from 'react';
import {useLocation,useNavigate} from 'react-router-dom';
import {useAuth} from '@/hooks/useAuth.helpers';
import {Modal} from '@/pages/users/components/Modal';
import {prefetchAssessmentSecurity} from '@/features/programme-suitability/api';
import {SupportPreferences} from './SupportPreferences';
import type {CalendarData,MeetingAvailability,RecurringPreferences,RecurringPreview} from './types';
import './personalCalendar.css';

export type ManagerScheduleReview={enabled:boolean;required:boolean;learnerId:number;kind:string;learnerName:string;programme:string;
 reservationId:string;version:number;fingerprint:string;expiresAt:string;status:string;issue:string;
 pending?:{requestId:string;state:string}|null;calendar:CalendarData;
 signatureReady?:boolean;
 lastResult?:{state:string;reason?:string;requestId:string};
 reviews:{id:string;start:string;end:string;minutes:number;staff:string;role:string}[]};
const base='/learner_api/manager-meeting-review/';
export async function managerRequest<T>(url:string,body?:unknown):Promise<T>{
 const headers:Record<string,string>={};
 if(body){headers['Content-Type']='application/json';headers['X-CSRFToken']=(await prefetchAssessmentSecurity()).csrfToken;}
 const response=await fetch(url,{credentials:'include',cache:'no-store',headers,...(body?{method:'POST',body:JSON.stringify(body)}:{})});
 const result=await response.json();if(!response.ok)throw new Error(result.error||'Could not review the Progress Review schedule.');return result;
}
export function ManagerSchedulePopup({review,onComplete,onRefresh,onLogout}:{review:ManagerScheduleReview;onComplete:()=>void;onRefresh:()=>Promise<void>;onLogout:()=>void}){
 const [rescheduling,setRescheduling]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const [available,setAvailable]=useState<MeetingAvailability>();const requestId=useRef(crypto.randomUUID());
 useEffect(()=>{if(review.lastResult?.state==='failed'){requestId.current=crypto.randomUUID();setError(review.lastResult.reason||'The replacement failed. Your previous schedule is preserved.');}},[review.lastResult?.requestId]);
 const url=`${base}${encodeURIComponent(review.kind)}/${review.learnerId}/`;
 const authority={reservationId:review.reservationId,version:review.version,fingerprint:review.fingerprint};
 const uk=(value:string)=>new Intl.DateTimeFormat('en-GB',{dateStyle:'medium',timeStyle:'short',timeZone:'Europe/London'}).format(new Date(value));
 async function execute(action:()=>Promise<void>){setBusy(true);setError('');try{await action();}catch(e){setError(e instanceof Error?e.message:'Please retry.');}finally{setBusy(false);}}
 const data={...review.calendar,recurringOptions:available?.recurringOptions??{coaching:[],progress:[]},
  appointmentOptions:available?.appointmentOptions,
  recurringPreferences:{progress:review.calendar.recurringPreferences?.progress}};
 return <Modal title="Review the Progress Review schedule" onClose={()=>{}} dismissible={false} size="max-w-5xl">
  <div className="plc-root space-y-4"><p><strong>{review.learnerName}</strong> · {review.programme}</p>
   <p>Your attendance at these Progress Reviews is required. Confirm the schedule or choose a recurring replacement schedule. Confirmation is separate from signing the Training Plan.</p>
   <p>Reservation: {review.status}. Original deadline: {uk(review.expiresAt)} UK. This deadline will not pause or restart.</p>
   <div className="overflow-x-auto"><table><caption>Progress Review meetings · UK time</caption><thead><tr><th>Start</th><th>End</th><th>Duration</th><th>Coach or Tutor</th></tr></thead>
    <tbody>{review.reviews.map(r=><tr key={r.id}><td>{uk(r.start)}</td><td>{uk(r.end)}</td><td>{r.minutes} minutes</td><td>{r.staff} ({r.role})</td></tr>)}</tbody></table></div>
   {review.issue&&<p role="alert">{review.issue}</p>}
   {error&&<p role="alert">{error}</p>}
   {review.pending?<div role="status"><p>Replacement holds are being verified. Your previous schedule remains in place until the replacement succeeds. No new 48-hour period has started.</p>
    <button disabled={busy} onClick={()=>void execute(onRefresh)}>Refresh replacement status</button></div>:
   <><div className="flex gap-3"><button className="plc-primary" disabled={busy||!!review.issue} onClick={()=>void execute(async()=>{
    await managerRequest(url,{action:'confirm',...authority});onComplete();
   })}>Confirm Schedule</button><button disabled={busy||!!review.issue} onClick={()=>void execute(async()=>{
    setRescheduling(true);setAvailable(await managerRequest<MeetingAvailability>(url,{action:'availability'}));
   })}>Reschedule</button></div>
   {rescheduling&&<SupportPreferences key={review.version} data={data} progressOnly readOnly={false} busy={busy} error={error} submitLabel="Save replacement Progress Reviews"
    availability={{loading:busy,error,ready:available?.status==='ready',issues:available?.issues??[],retry:()=>void execute(async()=>setAvailable(await managerRequest<MeetingAvailability>(url,{action:'availability'}))),interact:()=>{}}}
    onPreview={async(recurring:RecurringPreferences)=>{
     const result=await managerRequest<{plan:RecurringPreview;availability:MeetingAvailability}>(url,{action:'preview',recurring});setAvailable(result.availability);return result.plan;
    }}
    onSave={async draft=>{setBusy(true);try{
     const result=await managerRequest<{state:string}>(url,{action:'reschedule',...authority,requestId:requestId.current,recurring:draft.recurring});
     if(result.state==='rescheduled'||result.state==='confirmed')onComplete();else await onRefresh();
    }catch(e){setError(e instanceof Error?e.message:'Replacement failed.');throw e;}finally{setBusy(false);}}}/>}</>}
   <div className="flex gap-3"><button disabled={busy} onClick={()=>void execute(onRefresh)}>Reload schedule</button><details><summary>Get support</summary><p>Contact the enrolment team if the schedule or your assigned learner needs review. Your original reservation deadline still applies.</p></details><button onClick={onLogout}>Log out</button></div>
  </div>
 </Modal>;
}

export function ManagerScheduleGate(){
 const {auth,logout}=useAuth();const location=useLocation();const navigate=useNavigate();
 const [review,setReview]=useState<ManagerScheduleReview>();const [error,setError]=useState('');
 const employer=auth.account?.role==='employer';
 const owner=useRef(auth.account?.id);owner.current=auth.account?.id;
 const flight=useRef<{owner:string|number|undefined;promise:Promise<void>}|undefined>(undefined);
 const match=location.pathname.match(/\/employers\/[^/]+\/learner\/([^/]+)\/([^/]+)/);
 const target=match?`${base}${encodeURIComponent(match[1])}/${encodeURIComponent(match[2])}/`:base;
 const currentTarget=useRef(target);currentTarget.current=target;
 const load=useCallback(async()=>{
  if(!employer)return;
  const identity=`${auth.account?.id}:${target}`;
  if(flight.current?.owner===identity)return flight.current.promise;
  const promise=managerRequest<{review?:ManagerScheduleReview|null}&Partial<ManagerScheduleReview>>(target).then(value=>{
   if(`${owner.current}:${currentTarget.current}`===identity){setReview(target===base?value.review??undefined:value.required?value as ManagerScheduleReview:undefined);setError('');}
  }).finally(()=>{if(flight.current?.promise===promise)flight.current=undefined;});
  flight.current={owner:identity,promise};return promise;
 },[employer,auth.account?.id,target]);
 useEffect(()=>{if(employer)void load().catch(e=>setError(e.message));else{setReview(undefined);setError('');}},[load,employer,location.pathname,location.search]);
 if(!employer)return null;
 if(error&&!review)return <Modal title="Schedule review unavailable" dismissible={false} onClose={()=>{}}><p role="alert">{error}</p><button onClick={()=>void load().catch(e=>setError(e.message))}>Retry</button><button onClick={()=>void logout()}>Log out</button></Modal>;
 if(!review)return null;
 return <ManagerSchedulePopup key={`${review.reservationId}:${review.version}`} review={review} onLogout={()=>void logout()} onRefresh={load}
  onComplete={()=>{const id=review.learnerId,kind=review.kind;setReview(undefined);if(review.signatureReady)navigate(`/employers/${auth.account?.subjectId}/learner/${kind}/${id}?tab=documents`);else void load().catch(e=>setError(e.message));}}/>;
}
