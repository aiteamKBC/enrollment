import * as React from 'react';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { FirstSessionReschedule } from './FirstSessionReschedule';

const mocks = vi.hoisted(() => ({ fetchEvents: vi.fn(), fetchFirst: vi.fn(), reschedule: vi.fn() }));
vi.mock('@/api/learnerCalendar', () => ({
  fetchLearnerCalendarEvents: mocks.fetchEvents,
  fetchLearnerFirstSession: mocks.fetchFirst,
  rescheduleLearnerCalendarSession: mocks.reschedule,
}));

/** A date in UK time, offset by whole days from today. */
function ukDay(offsetDays: number): string {
  const day = new Date();
  day.setDate(day.getDate() + offsetDays);
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Europe/London', year: 'numeric', month: '2-digit', day: '2-digit',
  }).format(day);
}

function event(overrides: Record<string, unknown> = {}) {
  return {
    eventKey: 'first-session:7:1:2026-10-05',
    source: 'first-session',
    status: 'scheduled',
    scheduledDate: ukDay(7),
    scheduledTime: '10:00:00',
    durationMinutes: 60,
    ...overrides,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal('React', React);
  mocks.fetchEvents.mockResolvedValue({ events: [event()] });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const view = () => render(<FirstSessionReschedule kind="commercial" learnerId="7" />);

describe('FirstSessionReschedule', () => {
  it('shows the booked session and offers to move it', async () => {
    view();

    expect(await screen.findByText(/10:00 AM/)).toBeTruthy();
    expect(screen.getByRole('button', { name: /Reschedule/ })).toBeTruthy();
  });

  it('renders nothing for a learner with no first session', async () => {
    // Enrolled before the feature, or imported from Aptem — both are skipped
    // by the booking code, and an empty control would imply otherwise.
    mocks.fetchEvents.mockResolvedValue({ events: [] });
    const { container } = view();

    await waitFor(() => expect(mocks.fetchEvents).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it('shows a verified Microsoft appointment without offering an internal reschedule', async () => {
    mocks.fetchEvents.mockResolvedValue({ events: [] });
    mocks.fetchFirst.mockResolvedValue({ externalBookingUrl: 'https://bookings.cloud.microsoft/book/example/s/one',
      bookingStatus: 'confirmed', skillsCoach: { name: 'Coach Example' },
      provisionalStartDate: '2027-02-10', adminStartDateApproval: 'pending',
      externalAppointment: { displayStatus: 'Booking confirmed', startsAt: '2027-02-10T10:00:00Z',
        endsAt: '2027-02-10T11:00:00Z', durationMinutes: 60, meetingLink: 'https://teams.microsoft.com/example' } });
    render(<FirstSessionReschedule kind="apprenticeship" learnerId="7" />);
    expect(await screen.findByText(/Coach Example · Wednesday, 10 February 2027 · 10:00–11:00 UK/)).toBeVisible();
    expect(screen.getByRole('link', { name: 'Verified Teams meeting' })).toHaveAttribute('href', 'https://teams.microsoft.com/example');
    expect(screen.queryByRole('button', { name: 'Reschedule' })).not.toBeInTheDocument();
  });

  it('shows verified booking details and a Teams link in the Admin tab', async () => {
    mocks.fetchEvents.mockResolvedValue({ events: [] });
    mocks.fetchFirst.mockResolvedValue({ externalBookingUrl: 'https://bookings.cloud.microsoft/book/example/s/one',
      bookingStatus: 'confirmed', skillsCoach: { name: 'Coach Example' },
      provisionalStartDate: '2027-02-10', adminStartDateApproval: 'pending',
      externalAppointment: { appointmentId: 'appointment-7', displayStatus: 'Booking confirmed',
        startsAt: '2027-02-10T10:00:00Z', endsAt: '2027-02-10T11:00:00Z',
        durationMinutes: 60, meetingLink: 'https://teams.microsoft.com/example' } });
    render(<FirstSessionReschedule kind="apprenticeship" learnerId="7" display="tab" />);
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Verified'));
    expect(screen.getByText('Wednesday, 10 February 2027')).toBeInTheDocument();
    expect(screen.getByText('10:00–11:00 UK')).toBeInTheDocument();
    expect(screen.getByText('Coach Example')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Verified Teams meeting' })).toHaveAttribute('href', 'https://teams.microsoft.com/example');
    fireEvent.click(screen.getByText('Booking details and rescheduling'));
    expect(screen.getByText(/appointment-7/)).toBeInTheDocument();
    expect(screen.getByText(/Manage changes in Microsoft Bookings/)).toBeInTheDocument();
    expect(screen.getByText(/MCM and Progress Review reservations are separate/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Reschedule' })).not.toBeInTheDocument();
  });

  it('keeps pending booking details unverified and hides its meeting link', async () => {
    mocks.fetchEvents.mockResolvedValue({ events: [] });
    mocks.fetchFirst.mockResolvedValue({ externalBookingUrl: 'https://bookings.cloud.microsoft/book/example/s/one',
      bookingStatus: 'pending', skillsCoach: { name: 'Coach Example' },
      externalAppointment: { displayStatus: 'Needs verification', meetingLink: 'https://teams.microsoft.com/unverified' } });
    render(<FirstSessionReschedule kind="apprenticeship" learnerId="7" display="tab" />);
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Pending'));
    expect(screen.getAllByText('Awaiting verification')).toHaveLength(2);
    expect(screen.queryByRole('link', { name: 'Verified Teams meeting' })).not.toBeInTheDocument();
  });

  it('shows unavailable booking guidance and ignores MCM and Progress Review events', async () => {
    mocks.fetchEvents.mockResolvedValue({ events: [event({ source: 'mcr' }), event({ source: 'progress-review' })] });
    mocks.fetchFirst.mockResolvedValue({ bookingStatus: 'not-booked', bookingIssue: 'Assign an eligible Skills Coach.',
      externalBookingUrl: '', skillsCoach: null });
    render(<FirstSessionReschedule kind="apprenticeship" learnerId="7" display="tab" />);
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Unavailable'));
    expect(screen.getByText('Assign an eligible Skills Coach.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Reschedule' })).not.toBeInTheDocument();
  });

  it('reports an authoritative booking read error and offers a read-only retry', async () => {
    mocks.fetchEvents.mockResolvedValue({ events: [] });
    mocks.fetchFirst.mockRejectedValueOnce(new Error('Booking service unavailable.'));
    mocks.fetchFirst.mockResolvedValueOnce({ bookingStatus: 'not-booked', bookingIssue: 'Coach link is pending.', externalBookingUrl: '' });
    render(<FirstSessionReschedule kind="apprenticeship" learnerId="7" display="tab" />);
    expect(await screen.findByText('Booking service unavailable.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Retry booking details' }));
    expect(await screen.findByText('Coach link is pending.')).toBeInTheDocument();
    expect(mocks.fetchFirst).toHaveBeenCalledTimes(2);
    expect(mocks.reschedule).not.toHaveBeenCalled();
  });

  it('ignores a cancelled session, which is not one to move', async () => {
    mocks.fetchEvents.mockResolvedValue({ events: [event({ status: 'cancelled' })] });
    const { container } = view();

    await waitFor(() => expect(mocks.fetchEvents).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it('will not move a session whose day has passed', async () => {
    mocks.fetchEvents.mockResolvedValue({ events: [event({ scheduledDate: ukDay(-1) })] });
    view();

    // The date is still shown — it is when the learner's programme started —
    // but there is nothing to rearrange.
    expect(await screen.findByText(/already held/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Reschedule/ })).toBeNull();
  });

  it('still offers to move a session later the same day', async () => {
    // "Past" is the whole day having gone, not the hour: a session at 4pm can
    // still be moved at 9am on the same date.
    mocks.fetchEvents.mockResolvedValue({ events: [event({ scheduledDate: ukDay(0) })] });
    view();

    expect(await screen.findByRole('button', { name: /Reschedule/ })).toBeTruthy();
  });

  it('sends the new slot and reports that both people were re-invited', async () => {
    const moved = event({ scheduledDate: ukDay(10), scheduledTime: '14:30:00' });
    mocks.reschedule.mockResolvedValue({ event: moved, warning: '' });
    view();

    fireEvent.click(await screen.findByRole('button', { name: /Reschedule/ }));
    fireEvent.change(screen.getByLabelText(/New date/), { target: { value: ukDay(10) } });
    fireEvent.click(within(screen.getByRole('list', { name: 'Hour' })).getByRole('button', { name: '14' }));
    fireEvent.click(within(screen.getByRole('list', { name: 'Minute' })).getByRole('button', { name: '30' }));
    fireEvent.click(screen.getByRole('button', { name: /Move session/ }));

    await waitFor(() => expect(mocks.reschedule).toHaveBeenCalledWith('commercial', '7', expect.objectContaining({
      eventKey: 'first-session:7:1:2026-10-05',
      scheduledDate: ukDay(10),
      scheduledTime: '14:30',
      durationMinutes: 60,
    })));
    expect(await screen.findByText(/have been sent the new invitation/)).toBeTruthy();
  });

  it('says the Teams meeting is unconfirmed when Graph warns', async () => {
    // The row moved but Microsoft has not confirmed it. Reporting a clean
    // move would imply an invitation nobody has received.
    mocks.reschedule.mockResolvedValue({ event: event(), warning: 'Microsoft rejected the change.' });
    view();

    fireEvent.click(await screen.findByRole('button', { name: /Reschedule/ }));
    fireEvent.click(within(screen.getByRole('list', { name: 'Hour' })).getByRole('button', { name: '11' }));
    fireEvent.click(screen.getByRole('button', { name: /Move session/ }));

    expect(await screen.findByText(/Microsoft rejected the change/)).toBeTruthy();
  });

  it('reports a failure instead of implying the session moved', async () => {
    mocks.reschedule.mockRejectedValue(new Error('That time overlaps another session.'));
    view();

    fireEvent.click(await screen.findByRole('button', { name: /Reschedule/ }));
    fireEvent.click(within(screen.getByRole('list', { name: 'Hour' })).getByRole('button', { name: '11' }));
    fireEvent.click(screen.getByRole('button', { name: /Move session/ }));

    expect(await screen.findByRole('alert')).toHaveTextContent('That time overlaps another session.');
  });

  it('stays quiet when the calendar cannot be read', async () => {
    // The rest of the enrolment record is still usable, and the session can
    // still be moved from the learner's own calendar.
    mocks.fetchEvents.mockRejectedValue(new Error('offline'));
    const { container } = view();

    await waitFor(() => expect(mocks.fetchEvents).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
