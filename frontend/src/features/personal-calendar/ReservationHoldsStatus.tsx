import type {MeetingReservation} from './types';

export function ReservationHoldsStatus({reservation}:{reservation:MeetingReservation}) {
  const invitations=reservation.outlookInvitations;
  if(reservation.status==='confirmed_internally'&&invitations){
    return <p>Your signed reservation is confirmed internally and protected from expiry cleanup. {invitations.state==='attendees_synced'?'Teams details and Outlook attendees are synchronised. Email delivery has not been verified.':invitations.state==='attention_required'?'Teams or attendee synchronisation needs staff review. Your signed schedule remains unchanged.':`Teams and attendee synchronisation is pending (${invitations.attendeesSynced} of ${invitations.operations} meetings synchronised).`} {reservation.outlookHolds?.cleanupPending?'Previous replaced holds still need cleanup.':''}</p>;
  }
  const final=reservation.outlookFinalisation;
  if(reservation.status==='confirmed_internally'&&final){
    return <p>Your signed reservation is confirmed internally and protected from expiry cleanup. {final.state==='finalised'?'All Outlook bookings are finalised.':final.state==='attention_required'?'Outlook finalisation needs staff review. Your signed schedule remains unchanged.':`Outlook finalisation is pending (${final.finalised} of ${final.operations} bookings finalised). You do not need to sign again.`} {reservation.outlookHolds?.cleanupPending?'Previous replaced holds still need cleanup. ':''}No invitations or Teams meetings have been created.</p>;
  }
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
