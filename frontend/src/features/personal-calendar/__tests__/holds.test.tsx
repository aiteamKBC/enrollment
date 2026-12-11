import {render,screen,cleanup} from '@testing-library/react';
import {afterEach,describe,expect,it} from 'vitest';
import {ReservationHoldsStatus} from '../ReservationHoldsStatus';
import type {MeetingReservation} from '../types';

afterEach(cleanup);
const reservation:MeetingReservation={enabled:true,id:'test',status:'temporarily_reserved',version:1,expiresAt:'2027-01-01T11:00:00Z',rebookingRequired:false};
describe('temporary hold status',()=>{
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
