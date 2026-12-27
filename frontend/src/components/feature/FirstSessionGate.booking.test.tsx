import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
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
import { Booking, Waiting } from './FirstSessionGate';

const state = (status = 'pending'): LearnerFirstSession => ({
  caseOwner: null, skillsCoach: { name: 'Assigned Coach', email: 'coach@example.test' },
  learnerIdentity: { id: 77, name: 'Example Learner', email: 'learner@example.test' },
  externalBookingUrl: 'https://bookings.cloud.microsoft/book/example/s/service',
  externalAppointment: { status }, bookingStatus: status === 'not-booked' ? 'not-booked' : 'pending',
  booked: false, event: null, startsOn: null, access: 'book', canBook: true,
});

beforeEach(() => { vi.clearAllMocks(); vi.useFakeTimers(); });
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); });

it('shows saved identity, one external fallback, and never confirms on iframe opening', async () => {
  api.update.mockResolvedValue({ status: 'pending' });
  const onBooked = vi.fn();
  render(<Booking state={state('not-booked')} kind="apprenticeship" learnerId="77" onBooked={onBooked} />);
  expect(screen.getByRole('textbox', { name: 'Full name' })).toHaveValue('Example Learner');
  expect(screen.getByRole('textbox', { name: 'Email' })).toHaveValue('learner@example.test');
  expect(screen.getAllByRole('link', { name: /Open Microsoft Bookings/ })).toHaveLength(1);
  expect(screen.queryByTitle('Microsoft Bookings for Assigned Coach')).not.toBeInTheDocument();
  expect(screen.getByRole('status')).toHaveTextContent('Not booked');
  expect(screen.queryByRole('link', { name: /Continue on this step over HTTPS/ })).not.toBeInTheDocument();
  await act(async () => { await Promise.resolve(); });
  expect(api.update).toHaveBeenCalledOnce();
  expect(api.update).toHaveBeenCalledWith('apprenticeship', '77', 'begin');
  expect(onBooked).toHaveBeenCalledOnce(); // Refreshes pending state; never claims confirmation.
  expect(screen.queryByText('Booking confirmed')).not.toBeInTheDocument();
});

it('retries preparation automatically after a transient error', async () => {
  api.update.mockRejectedValueOnce(new Error('Booking service unavailable'))
    .mockResolvedValue({ status: 'pending' });
  const onBooked = vi.fn();
  render(<Booking state={state('not-booked')} kind="apprenticeship" learnerId="77" onBooked={onBooked} />);
  await act(async () => { await Promise.resolve(); });
  expect(screen.getByRole('alert')).toHaveTextContent('Booking service unavailable');
  expect(api.update).toHaveBeenCalledTimes(1);
  await act(async () => { await vi.advanceTimersByTimeAsync(5_100); });
  expect(api.update).toHaveBeenCalledTimes(2);
  expect(onBooked).toHaveBeenCalledOnce();
  expect(screen.queryByRole('button', { name: 'Check booking status' })).not.toBeInTheDocument();
});

it('stops automatic checks after a bounded period without a manual action', async () => {
  api.update.mockResolvedValue({ status: 'pending' });
  const onBooked = vi.fn();
  render(<Booking state={state()} kind="apprenticeship" learnerId="77" onBooked={onBooked} />);
  await act(async () => { await vi.advanceTimersByTimeAsync(16 * 60_000); });
  expect(api.update).toHaveBeenCalledTimes(18);
  expect(screen.getByRole('status')).toHaveTextContent('Booking still pending');
  expect(screen.getByText(/Return to this step later for another automatic check/)).toBeInTheDocument();
  await act(async () => { await vi.advanceTimersByTimeAsync(300_000); });
  expect(api.update).toHaveBeenCalledTimes(18);
  expect(screen.queryByRole('button', { name: 'Check booking status' })).not.toBeInTheDocument();
  expect(onBooked).not.toHaveBeenCalled();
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

it('recovers from a failed verification without claiming a booking', async () => {
  api.update.mockRejectedValueOnce(new Error('The request timed out. Please try again.'))
    .mockResolvedValue({ status: 'pending' });
  render(<Booking state={state()} kind="apprenticeship" learnerId="77" onBooked={vi.fn()} />);
  await act(async () => { await vi.advanceTimersByTimeAsync(1_600); });
  expect(screen.getByRole('status')).toHaveTextContent('Verification temporarily unavailable');
  expect(screen.getByRole('alert')).toHaveTextContent('timed out');
  expect(screen.queryByText('Booking confirmed')).not.toBeInTheDocument();
  await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
  expect(api.update).toHaveBeenCalledTimes(1);
  await act(async () => { await vi.advanceTimersByTimeAsync(10_000); fireEvent.focus(window); });
  expect(api.update).toHaveBeenCalledTimes(1);
  await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
  expect(api.update).toHaveBeenCalledTimes(2);
  expect(screen.getByRole('status')).toHaveTextContent('Checking your booking automatically');
});

it('checks on tab return, throttles focus events, and does not duplicate an in-flight request', async () => {
  let finish!: (value: { status: string }) => void;
  api.update.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }))
    .mockResolvedValue({ status: 'pending' });
  render(<Booking state={state()} kind="apprenticeship" learnerId="77" onBooked={vi.fn()} />);
  await act(async () => { await vi.advanceTimersByTimeAsync(1_600); });
  expect(api.update).toHaveBeenCalledTimes(1);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(20_000);
    fireEvent.focus(window); fireEvent.focus(window);
  });
  expect(api.update).toHaveBeenCalledTimes(1);
  await act(async () => { finish({ status: 'pending' }); await Promise.resolve(); });
  await act(async () => { fireEvent.focus(window); await Promise.resolve(); });
  expect(api.update).toHaveBeenCalledTimes(2);
  await act(async () => { fireEvent.focus(window); await Promise.resolve(); });
  expect(api.update).toHaveBeenCalledTimes(2);
});

it('pauses while hidden and checks promptly when the learner returns', async () => {
  let visible = true;
  vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visible ? 'visible' : 'hidden');
  api.update.mockResolvedValue({ status: 'pending' });
  render(<Booking state={state()} kind="apprenticeship" learnerId="77" onBooked={vi.fn()} />);
  await act(async () => { await vi.advanceTimersByTimeAsync(1_600); });
  visible = false;
  act(() => { fireEvent(document, new Event('visibilitychange')); });
  await act(async () => { await vi.advanceTimersByTimeAsync(20 * 60_000); });
  expect(api.update).toHaveBeenCalledTimes(1);
  visible = true;
  await act(async () => { fireEvent(document, new Event('visibilitychange')); await Promise.resolve(); });
  expect(api.update).toHaveBeenCalledTimes(2);
});

it('starts a fresh bounded check when the pending onboarding step is reopened', async () => {
  api.update.mockResolvedValue({ status: 'pending' });
  const first = render(<Booking state={state()} kind="apprenticeship" learnerId="77" onBooked={vi.fn()} />);
  await act(async () => { await vi.advanceTimersByTimeAsync(1_600); });
  expect(api.update).toHaveBeenCalledTimes(1);
  first.unmount();
  render(<Booking state={state()} kind="apprenticeship" learnerId="77" onBooked={vi.fn()} />);
  await act(async () => { await vi.advanceTimersByTimeAsync(1_600); });
  expect(api.update).toHaveBeenCalledTimes(2);
});

it('shows a saved confirmed booking with UK time, coach and Teams link without manual checking', async () => {
  const confirmed = { ...state('confirmed'), booked: true, bookingStatus: 'confirmed' as const,
    provisionalStartDate: '2026-12-30', access: 'waiting' as const,
    externalAppointment: { status: 'confirmed', displayStatus: 'Booking confirmed',
      startsAt: '2026-12-30T11:30:00Z', endsAt: '2026-12-30T12:00:00Z',
      meetingLink: 'https://teams.microsoft.com/example' } };
  api.update.mockResolvedValue(confirmed.externalAppointment);
  render(<Waiting state={confirmed} kind="apprenticeship" learnerId="77" onRefresh={vi.fn()} />);
  expect(screen.getByRole('status')).toHaveTextContent('Booking confirmed');
  expect(screen.getByRole('heading', { name: 'First Learning Session: Wednesday, 30 December 2026' })).toBeInTheDocument();
  expect(screen.getByText(/11:30–12:00 UK time/)).toBeInTheDocument();
  expect(screen.getByText(/Assigned Coach/)).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Join the Teams meeting' })).toHaveAttribute('href', 'https://teams.microsoft.com/example');
  expect(screen.queryByRole('button', { name: 'Check booking status' })).not.toBeInTheDocument();
  await act(async () => { await Promise.resolve(); });
  expect(api.update).toHaveBeenCalledTimes(1);
  await act(async () => { await vi.advanceTimersByTimeAsync(10 * 60_000); });
  expect(api.update).toHaveBeenCalledTimes(1);
});

it('refreshes a saved confirmation when Graph later reports cancellation', async () => {
  const confirmed = { ...state('confirmed'), booked: true, bookingStatus: 'confirmed' as const,
    access: 'waiting' as const, externalAppointment: {
      status: 'confirmed', startsAt: '2026-12-30T11:30:00Z', endsAt: '2026-12-30T12:00:00Z',
      displayStatus: 'Booking confirmed' } };
  api.update.mockResolvedValue({ status: 'review_required', startsAt: null, endsAt: null,
    displayStatus: 'Requires Admin review' });
  const onRefresh = vi.fn();
  render(<Waiting state={confirmed} kind="apprenticeship" learnerId="77" onRefresh={onRefresh} />);
  await act(async () => { await Promise.resolve(); });
  expect(onRefresh).toHaveBeenCalledOnce();
});
