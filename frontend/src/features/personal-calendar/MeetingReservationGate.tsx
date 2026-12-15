import {useCallback,useEffect,useRef,useState} from 'react';
import {Modal} from '@/pages/users/components/Modal';
import {useMyLearner} from '@/hooks/useMyLearner';
import {useAuth} from '@/hooks/useAuth.helpers';
import {useLocation} from 'react-router-dom';
import {SupportPreferences} from './SupportPreferences';
import {getCalendar,getMeetingReservation,previewRecurring,reserveMeetings,verifyReservationOutcome,MEETING_SCHEDULE_CHANGED,savedMeetingCalendar} from './api';
import type {CalendarData,MeetingReservation} from './types';
import './personalCalendar.css';
import {useMeetingAvailability} from './useMeetingAvailability';
import { ModalContentSkeleton } from '@/components/feature/Skeletons';

export function RebookingPopup({kind,learnerId,onComplete,onLogout}:{kind:string;learnerId:string;onComplete:(data:CalendarData)=>void;onLogout?:()=>void}){
 const [data,setData]=useState<CalendarData>();const [error,setError]=useState('');const [busy,setBusy]=useState(false);
 const [verifyingOutcome,setVerifyingOutcome]=useState(false),[outcomeUnverified,setOutcomeUnverified]=useState(false);
 const requestId=useRef(crypto.randomUUID());
 const saving=useRef(false);
 const load=useCallback(()=>getCalendar(kind,learnerId).then(value=>{setData(value);setError('');}).catch(reason=>setError(reason.message)),[kind,learnerId]);
 const availability=useMeetingAvailability(kind,learnerId,data,false,load);
 useEffect(()=>{void load();},[load]);
 return <Modal title="Your meeting reservation has expired" onClose={()=>{}} dismissible={false} size="max-w-5xl" className="border-t-4 border-amber-500">
  <div className="plc-calendar space-y-4"><p>Your previous meeting slots have been released because your Training Plan was not signed by you and your manager within 48 hours. Please select new meeting dates and times to continue your enrolment.</p>
  <p>A successful new reservation starts a new 48-hour period. Both meetings last 50 minutes. {data?.reservation?.outlookHolds?'Staff availability will be checked again when you reserve. Manager availability is not checked.':'Coach, Tutor and Manager calendar availability has not been verified.'}</p>
  {data?.status==='ready'?<SupportPreferences data={availability.data??data} availability={availability.controls} readOnly={false} busy={busy} error={error} reservationMode submitLabel="Confirm new meeting schedule"
   verifyingOutcome={verifyingOutcome} outcomeUnverified={outcomeUnverified} onVerifyOutcome={()=>{
    setBusy(true);setVerifyingOutcome(true);
    void verifyReservationOutcome(kind,learnerId,requestId.current).then(result=>onComplete(result.calendar))
      .catch(reason=>setError(reason.message)).finally(()=>{setBusy(false);setVerifyingOutcome(false);});
   }}
   onPreview={async(recurring,revision,key,preferences)=>{const fresh=await availability.refresh();return previewRecurring(kind,learnerId,recurring,revision,key,fresh?.token,...(preferences?[preferences]:[]));}}
   onSave={async draft=>{
    if(saving.current)return;
    if(!draft.recurring)throw new Error('Choose both recurring preferences.');saving.current=true;setBusy(true);setError('');
    try{const result=await reserveMeetings(kind,learnerId,draft.recurring,data,requestId.current,Object.keys(draft.preferences).length?draft.preferences:undefined,()=>setVerifyingOutcome(true));onComplete(result.calendar);}
    catch(reason){const failure=reason as {preview?:unknown;availability?:Parameters<typeof availability.accept>[0];code?:string};
      if(failure.code==='reservation_outcome_unverified'){setOutcomeUnverified(true);setError(reason instanceof Error?reason.message:'Check reservation status before trying again.');}
      else if(failure.preview){availability.accept(failure.availability);setError('');}
      else setError(reason instanceof Error?reason.message:'Could not reserve the complete schedule.');throw reason;}
    finally{saving.current=false;setBusy(false);setVerifyingOutcome(false);}
   }}/>:!data&&!error?<ModalContentSkeleton fields={4}/>:<p role="status">{error||data?.message||'Your academic schedule is unavailable. Contact the enrolment team to review it.'}<button onClick={()=>void load()}>Retry</button></p>}
  <div className="flex gap-4"><button type="button" disabled={busy} onClick={()=>void load()}>Refresh scheduling information</button><a href="/learner/support">Get support</a>{onLogout&&<button type="button" onClick={onLogout}>Log out</button>}</div>
  </div>
 </Modal>;
}

function LearnerGate(){
 const location=useLocation();
 const {kind,id}=useMyLearner();const {logout}=useAuth();const [reservation,setReservation]=useState<MeetingReservation>();
 const [failure,setFailure]=useState('');
 const sequence=useRef(0);
 const refresh=useCallback(()=>{const seq=++sequence.current;return getMeetingReservation(kind,id).then(value=>{if(seq===sequence.current){setReservation(value);setFailure('');}}).catch(reason=>{if(seq===sequence.current)setFailure(reason.message);});},[kind,id]);
 useEffect(()=>{
  const sequenceRef=sequence;
  void refresh();const focus=(event:Event)=>{
   const saved=savedMeetingCalendar(event,kind,id);
   if(saved){++sequence.current;setReservation(saved.reservation);setFailure('');}
   else if(event.type===MEETING_SCHEDULE_CHANGED&&(event as CustomEvent).detail)return;
   else if(document.visibilityState!=='hidden')void refresh();
  };
  window.addEventListener('focus',focus);window.addEventListener(MEETING_SCHEDULE_CHANGED,focus);
  return()=>{++sequenceRef.current;window.removeEventListener('focus',focus);window.removeEventListener(MEETING_SCHEDULE_CHANGED,focus);};
 },[refresh,location.pathname,location.search,kind,id]);
 if(failure)return <Modal title="Check your meeting reservation" onClose={()=>{}} dismissible={false}><p role="alert">{failure}</p><button onClick={()=>void refresh()}>Retry</button><a href="/learner/support">Get support</a><button onClick={()=>void logout()}>Log out</button></Modal>;
 return reservation?.enabled&&reservation.rebookingRequired?<RebookingPopup kind={kind} learnerId={id} onLogout={()=>void logout()} onComplete={data=>{++sequence.current;setReservation(data.reservation);}}/>:null;
}

export function MeetingReservationGate(){
 const {auth}=useAuth();
 const location=useLocation();
 // Production activation requires a separate explicit release; no idle polling.
 if(import.meta.env.VITE_MEETING_RESERVATIONS_ENABLED!=='true'||auth.account?.role!=='learner'||/support|logout|login|recovery/.test(location.pathname))return null;
 return <LearnerGate/>;
}
