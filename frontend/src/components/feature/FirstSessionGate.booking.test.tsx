import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { LearnerFirstSession } from '@/api/learnerCalendar';

const api = vi.hoisted(() => ({ update: vi.fn() }));
vi.mock('@/api/learnerCalendar', () => ({
  updateExternalFirstSession: api.update,
  fetchFirstSessionSlots: vi.fn(),
  bookLearnerCalendarSession: vi.fn(),
  fetchLearnerFirstSession: vi.fn(),
  ukOffsetForDate: vi.fn(),
}));
import { Booking } from './FirstSessionGate';

const state = (status = 'pending'): LearnerFirstSession => ({
  caseOwner: null, skillsCoach: { name: 'Assigned Coach', email: 'coach@example.test' },
  learnerIdentity: { id: 77, name: 'Example Learner', email: 'learner@example.test' },
  externalBookingUrl: 'https://bookings.cloud.microsoft/book/example/s/service',
  externalAppointment: { status }, bookingStatus: status === 'not-booked' ? 'not-booked' : 'pending',
  booked: false, event: null, startsOn: null, access: 'book', canBook: true,
});

beforeEach(() => { vi.clearAllMocks(); vi.useFakeTimers(); });
afterEach(() => { vi.useRealTimers(); });

it('shows saved identity, one external fallback, and never confirms on iframe opening', async () => {
  api.update.mockResolvedValue({ status: 'pending' });
  const onBooked = vi.fn();
  render(<Booking state={state('not-booked')} kind="apprenticeship" learnerId="77" onBooked={onBooked} />);
  expect(screen.getByRole('textbox', { name: 'Full name' })).toHaveValue('Example Learner');
  expect(screen.getByRole('textbox', { name: 'Email' })).toHaveValue('learner@example.test');
  expect(screen.getAllByRole('link', { name: /Open Microsoft Bookings/ })).toHaveLength(1);
  await act(async () => { await Promise.resolve(); });
  expect(api.update).toHaveBeenCalledOnce();
  expect(api.update).toHaveBeenCalledWith('apprenticeship', '77', 'begin');
  expect(onBooked).toHaveBeenCalledOnce(); // Refreshes pending state; never claims confirmation.
  expect(screen.queryByText('Booking confirmed')).not.toBeInTheDocument();
});

it('stops automatic checks after a bounded delay and retains manual checking', async () => {
  api.update.mockResolvedValue({ status: 'pending' });
  const onBooked = vi.fn();
  render(<Booking state={state()} kind="apprenticeship" learnerId="77" onBooked={onBooked} />);
  await act(async () => { await vi.advanceTimersByTimeAsync(170_000); });
  expect(api.update).toHaveBeenCalledTimes(6);
  expect(screen.getByRole('status')).toHaveTextContent('Needs verification');
  await act(async () => { await vi.advanceTimersByTimeAsync(300_000); });
  expect(api.update).toHaveBeenCalledTimes(6);
  fireEvent.click(screen.getByRole('button', { name: 'Check booking status' }));
  await act(async () => { await Promise.resolve(); });
  expect(api.update).toHaveBeenCalledTimes(7);
  expect(onBooked).toHaveBeenCalledOnce();
});

it('refreshes the page when a delayed appointment is verified and stops polling', async () => {
  api.update.mockResolvedValueOnce({ status: 'pending' }).mockResolvedValueOnce({ status: 'confirmed' });
  const onBooked = vi.fn();
  render(<Booking state={state()} kind="apprenticeship" learnerId="77" onBooked={onBooked} />);
  await act(async () => { await vi.advanceTimersByTimeAsync(12_000); });
  expect(api.update).toHaveBeenCalledTimes(2);
  expect(onBooked).toHaveBeenCalledOnce();
  await act(async () => { await vi.advanceTimersByTimeAsync(170_000); });
  expect(api.update).toHaveBeenCalledTimes(2);
});
