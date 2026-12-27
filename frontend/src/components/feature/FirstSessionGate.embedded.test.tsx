// @vitest-environment jsdom
// @vitest-environment-options {"url":"https://localhost:3001/learner/onboarding/next-steps"}
import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import type { LearnerFirstSession } from '@/api/learnerCalendar';

vi.mock('@/api/learnerCalendar', () => ({
  updateExternalFirstSession: vi.fn(),
  fetchFirstSessionSlots: vi.fn(),
  bookLearnerCalendarSession: vi.fn(),
  fetchLearnerFirstSession: vi.fn(),
  ukOffsetForDate: vi.fn(),
}));
import { Booking } from './FirstSessionGate';

it('embeds the assigned Microsoft Bookings page on the secure onboarding step', () => {
  const state = {
    caseOwner: null,
    skillsCoach: { name: 'Assigned Coach', email: 'coach@example.test' },
    learnerIdentity: { id: 77, name: 'Example Learner', email: 'learner@example.test' },
    externalBookingUrl: 'https://bookings.cloud.microsoft/book/example/s/service',
    externalAppointment: { status: 'pending' }, bookingStatus: 'pending',
    booked: false, event: null, startsOn: null, access: 'book', canBook: true,
  } as LearnerFirstSession;
  const { rerender } = render(<Booking state={state} kind="apprenticeship" learnerId="77" onBooked={vi.fn()} />);
  const frame = screen.getByTitle('Microsoft Bookings for Assigned Coach');
  expect(frame)
    .toHaveAttribute('src', state.externalBookingUrl);
  expect(frame).toHaveAttribute('loading', 'eager');
  expect(screen.getByText('Loading Microsoft Bookings…')).toBeInTheDocument();
  fireEvent.load(frame);
  expect(screen.queryByText('Loading Microsoft Bookings…')).not.toBeInTheDocument();
  rerender(<Booking state={{ ...state, externalAppointment: { status: 'pending', displayStatus: 'Needs verification' } }} kind="apprenticeship" learnerId="77" onBooked={vi.fn()} />);
  expect(screen.getByTitle('Microsoft Bookings for Assigned Coach')).toBe(frame);
  expect(screen.getByRole('status')).toHaveTextContent('Checking your booking automatically');
  expect(screen.getByRole('link', { name: /Open Microsoft Bookings in a new tab/ })).toBeInTheDocument();
  expect(screen.queryByText('Booking confirmed')).not.toBeInTheDocument();
});
