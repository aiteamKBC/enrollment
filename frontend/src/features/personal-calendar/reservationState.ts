import type {MeetingReservation} from './types';

/** Persisted internal lease and Outlook synchronisation are separate facts. */
export function activeReservation(value?:MeetingReservation){
 return !!value?.enabled&&!!value.id&&['temporarily_reserved','confirmed_internally'].includes(value.status);
}
export function reservationPhase(value?:MeetingReservation){
 if(!value?.enabled||!value.id)return 'draft';
 if(value.status==='confirmed_internally')return 'confirmed';
 if(['expired','requires_rescheduling','superseded'].includes(value.status))return 'expired';
 if(value.status!=='temporarily_reserved')return 'attention';
 if(!value.outlookHolds||value.outlookHolds.state==='not_requested')return 'internal';
 if(value.outlookHolds.currentReady)return 'reserved';
 if(value.outlookHolds.failed||value.outlookHolds.state==='attention_required')return 'attention';
 return 'pending';
}
