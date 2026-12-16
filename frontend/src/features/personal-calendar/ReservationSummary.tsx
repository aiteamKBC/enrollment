import type {CalendarData} from './types';
import {reservationPhase} from './reservationState';
import {ReservationHoldsStatus} from './ReservationHoldsStatus';

export function ReservationSummary({data}:{data:CalendarData}){
 const reservation=data.reservation,phase=reservationPhase(reservation);
 if(!reservation?.id||phase==='draft')return null;
 const counts=data.requirements.reduce((value,item)=>({...value,[item.type]:(value[item.type]??0)+1}),{} as Record<string,number>);
 return <div className="plc-notice" role="status" aria-label="Meeting reservation status">
  <strong>{phase==='reserved'?'Your complete meeting schedule is temporarily reserved.':phase==='confirmed'?'Meeting schedule confirmed internally':
   phase==='pending'?'Schedule saved internally — Outlook holds pending verification.':phase==='internal'?'Meeting schedule reserved internally.':
   phase==='expired'?'Meeting reservation expired — rebooking required.':'Calendar holds need staff attention.'}</strong>
  <p>{counts.coaching??0} Monthly Coaching Meetings · {counts.progress??0} Progress Reviews · {data.policy?.meeting_minutes??50} minutes each.</p>
  {reservation.status==='temporarily_reserved'&&reservation.expiresAt&&<p>Original reservation deadline: {new Intl.DateTimeFormat('en-GB',{dateStyle:'medium',timeStyle:'medium',timeZone:'Europe/London'}).format(new Date(reservation.expiresAt))} UK. You and your Manager must sign the applicable Training Plan version before this deadline. Provider signature is not required.</p>}
  {phase==='pending'&&<p>Calendar synchronisation is pending ({reservation.outlookHolds?.verified??0} of {reservation.outlookHolds?.operations??0} holds verified). The complete Outlook hold operation has not succeeded. Do not reserve again; the original deadline still applies.</p>}
  {phase!=='pending'&&<ReservationHoldsStatus reservation={reservation}/>}
  <p>Review your meeting details below.</p>
 </div>;
}
