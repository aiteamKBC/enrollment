import {render,screen,cleanup} from '@testing-library/react';
import {afterEach,describe,expect,it} from 'vitest';
import {ReservationHoldsStatus} from '../ReservationHoldsStatus';
import type {MeetingReservation} from '../types';

afterEach(cleanup);
const reservation:MeetingReservation={enabled:true,id:'test',status:'temporarily_reserved',version:1,expiresAt:'2027-01-01T11:00:00Z',rebookingRequired:false};
describe('temporary hold status',()=>{
  it('reports attendee synchronisation without claiming email delivery or adding join controls',()=>{
    const invitations={state:'pending',operations:16,attendeesSynced:15,failed:0,emailDelivery:'unverified' as const};
    const {rerender}=render(<ReservationHoldsStatus reservation={{...reservation,status:'confirmed_internally',outlookInvitations:invitations}}/>);
    expect(screen.getByText(/15 of 16 meetings synchronised/)).toBeInTheDocument();
    rerender(<ReservationHoldsStatus reservation={{...reservation,status:'confirmed_internally',outlookInvitations:{...invitations,state:'attendees_synced',attendeesSynced:16}}}/>);
    expect(screen.getByText(/Email delivery has not been verified/)).toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
    rerender(<ReservationHoldsStatus reservation={{...reservation,status:'confirmed_internally',outlookInvitations:{...invitations,state:'attention_required',failed:1}}}/>);
    expect(screen.getByText(/needs staff review/)).toHaveTextContent('signed schedule remains unchanged');
  });
  it('separates internal confirmation from pending, failed and final Outlook work',()=>{
    const final={state:'pending',operations:16,finalised:15,failed:0};
    const {rerender}=render(<ReservationHoldsStatus reservation={{...reservation,status:'confirmed_internally',outlookFinalisation:final}}/>);
    expect(screen.getByText(/confirmed internally/)).toHaveTextContent('15 of 16 bookings finalised');
    expect(screen.getByText(/confirmed internally/)).toHaveTextContent('do not need to sign again');
    rerender(<ReservationHoldsStatus reservation={{...reservation,status:'confirmed_internally',outlookFinalisation:{...final,state:'attention_required',failed:1}}}/>);
    expect(screen.getByText(/needs staff review/)).toHaveTextContent('signed schedule remains unchanged');
    rerender(<ReservationHoldsStatus reservation={{...reservation,status:'confirmed_internally',outlookHolds:{state:'attention_required',cleanupPending:true,nextAttemptAt:null,operations:20,verified:0,failed:1},outlookFinalisation:{...final,state:'finalised',finalised:16}}}/>);
    expect(screen.getByText(/All Outlook bookings are finalised/)).toHaveTextContent('No invitations or Teams');
    expect(screen.getByText(/All Outlook bookings are finalised/)).toHaveTextContent('Previous replaced holds still need cleanup');
  });
  it('never reports partial or pending holds as a completed Outlook operation',()=>{
    render(<ReservationHoldsStatus reservation={{...reservation,outlookHolds:{state:'pending',cleanupPending:false,nextAttemptAt:null,operations:16,verified:15,failed:0}}}/>);
    expect(screen.getByText(/15 of 16 holds verified/)).toHaveTextContent('has not succeeded');
  });
  it('explains that expired cleanup can leave times unavailable',()=>{
    render(<ReservationHoldsStatus reservation={{...reservation,status:'expired',outlookHolds:{state:'cleanup_pending',cleanupPending:true,nextAttemptAt:null,operations:16,verified:0,failed:0}}}/>);
    expect(screen.getByText(/awaiting cleanup/)).toHaveTextContent('may remain unavailable');
  });
  it('protects confirmed reservations and exposes permanent failure',()=>{
    const holds={state:'attention_required',cleanupPending:false,nextAttemptAt:null,operations:16,verified:0,failed:1};
    const {rerender}=render(<ReservationHoldsStatus reservation={{...reservation,outlookHolds:holds}}/>);
    expect(screen.getByText(/needs staff review/)).toBeInTheDocument();
    rerender(<ReservationHoldsStatus reservation={{...reservation,status:'confirmed_internally',outlookHolds:holds}}/>);
    expect(screen.getByText(/protected from expiry cleanup/)).toBeInTheDocument();
  });
});
