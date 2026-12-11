import type {MeetingReservation} from './types';

export function ReservationHoldsStatus({reservation}:{reservation:MeetingReservation}) {
  const holds=reservation.outlookHolds;
  if(!holds)return <p>Actual staff calendar availability is unverified. This is not an Outlook booking.</p>;
  if(holds.state==='not_requested')return <p>Meeting selections remain drafts. Temporary calendar holds start only after the complete schedule is reserved.</p>;
  if(holds.currentReady&&holds.cleanupPending)return <p>Your current calendar holds are verified. Previous replaced holds are awaiting cleanup{holds.state==='attention_required'?' and need staff review':''}. Your current schedule remains in place.</p>;
  if(reservation.status==='confirmed_internally')return <p>The signed reservation is protected from expiry cleanup. {holds.state==='ready'?'All staff calendar holds are verified.':'Calendar synchronisation is incomplete and requires follow-up.'} No invitations or Teams meetings have been created.</p>;
  if(holds.state==='ready')return <p>All temporary staff calendar holds are verified. These are temporary reservations; no invitations or Teams meetings have been created.</p>;
  if(holds.state==='cleaned')return <p>Previous temporary calendar holds have been released.</p>;
  if(holds.state==='attention_required')return <p>Calendar synchronisation needs staff review. Temporary holds are incomplete; contact the enrolment team.</p>;
  if(holds.cleanupPending)return <p>The reservation has ended. Some calendar holds are awaiting cleanup and their times may remain unavailable.</p>;
  return <p>Calendar synchronisation is pending ({holds.verified} of {holds.operations} holds verified). The complete Outlook hold operation has not succeeded. The original reservation deadline still applies.</p>;
}
