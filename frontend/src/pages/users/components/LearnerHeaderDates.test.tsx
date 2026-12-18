import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { updateEnrolmentUser } from '@/api/enrolmentUsers';
import { confirmProgrammeDates, fetchProgrammeDates } from '@/api/programmeDates';
import type { EnrolmentBoard } from '../types';
import { LearnerDatesEditor } from './LearnerHeaderDates';

vi.mock('@/api/enrolmentUsers', () => ({ updateEnrolmentUser: vi.fn() }));
vi.mock('@/api/programmeDates', () => ({ fetchProgrammeDates: vi.fn(), confirmProgrammeDates: vi.fn() }));

describe('LearnerDatesEditor', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(fetchProgrammeDates).mockResolvedValue({ startDate: '', endDate: '', confirmed: false,
      planApproved: false, approval: {} });
  });

  it('prefills dates, saves explicit edits, and supports clearing', async () => {
    vi.mocked(updateEnrolmentUser).mockResolvedValue({ programme: { learnerStartDate: '2028-02-29', learnerEndDate: '' } } as EnrolmentBoard);
    render(<LearnerDatesEditor learnerId="132" startDate="2028-01-01" endDate="2028-12-31" onSaved={vi.fn()} />);
    expect(screen.getByLabelText('Start date')).toHaveValue('01/01/2028');
    fireEvent.change(screen.getByLabelText('Start date'), { target: { value: '29/02/2028' } });
    fireEvent.blur(screen.getByLabelText('Start date'));
    fireEvent.change(screen.getByLabelText('End date'), { target: { value: '' } });
    fireEvent.blur(screen.getByLabelText('End date'));
    expect(updateEnrolmentUser).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Save dates' }));
    await screen.findByRole('status');
    expect(updateEnrolmentUser).toHaveBeenCalledWith('132', { learnerStartDate: '2028-02-29', learnerEndDate: null });
    expect(screen.queryByRole('button', { name: 'Save dates' })).not.toBeInTheDocument();
  });

  it('blocks a reversed date range', () => {
    render(<LearnerDatesEditor learnerId="132" startDate="2028-01-01" onSaved={vi.fn()} />);
    fireEvent.change(screen.getByLabelText('End date'), { target: { value: '31/12/2027' } });
    fireEvent.blur(screen.getByLabelText('End date'));
    expect(screen.getByLabelText('End date')).toHaveAttribute('aria-invalid', 'true');
    expect(screen.queryByRole('button', { name: 'Save dates' })).not.toBeInTheDocument();
    expect(updateEnrolmentUser).not.toHaveBeenCalled();
  });

  it('retains edits after a failed save so they can be retried', async () => {
    vi.mocked(updateEnrolmentUser).mockRejectedValue(new Error('Could not reach the server'));
    render(<LearnerDatesEditor learnerId="132" onSaved={vi.fn()} />);
    fireEvent.change(screen.getByLabelText('Start date'), { target: { value: '01/01/2028' } });
    fireEvent.blur(screen.getByLabelText('Start date'));
    fireEvent.click(screen.getByRole('button', { name: 'Save dates' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not reach the server');
    expect(screen.getByLabelText('Start date')).toHaveValue('01/01/2028');
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save dates' })).toBeEnabled());
  });

  it('requires a reason before confirming the exact saved dates', async () => {
    vi.mocked(fetchProgrammeDates).mockResolvedValue({ startDate: '2028-01-01', endDate: '2028-12-31',
      confirmed: false, planApproved: true, approval: {} });
    vi.mocked(confirmProgrammeDates).mockResolvedValue({ startDate: '2028-01-01', endDate: '2028-12-31',
      confirmed: true, planApproved: true, approval: { status: 'approved' } });
    render(<LearnerDatesEditor learnerId="132" startDate="2028-01-01" endDate="2028-12-31" onSaved={vi.fn()} />);
    const button = await screen.findByRole('button', { name: 'Confirm programme dates' });
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Confirmation reason'), { target: { value: 'Reviewed approved plan' } });
    fireEvent.click(button);
    await waitFor(() => expect(confirmProgrammeDates).toHaveBeenCalledWith(
      '132', '2028-01-01', '2028-12-31', 'Reviewed approved plan'));
    expect(await screen.findByText('Programme dates confirmed by Admin.')).toBeVisible();
  });

  it('flags a newly verified booking date without changing approved programme dates', async () => {
    vi.mocked(fetchProgrammeDates).mockResolvedValue({ startDate: '2028-01-01', endDate: '2028-12-31',
      confirmed: true, planApproved: true, approval: { status: 'approved' },
      externalBookingStatus: 'confirmed', provisionalStartDate: '2028-01-03' });
    render(<LearnerDatesEditor learnerId="132" startDate="2028-01-01" endDate="2028-12-31" onSaved={vi.fn()} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('First Learning Session now proposes a different date');
    expect(updateEnrolmentUser).not.toHaveBeenCalled();
  });

  it('shows the verified Microsoft coach, UK time, duration and proposed date', async () => {
    vi.mocked(fetchProgrammeDates).mockResolvedValue({ startDate: '', endDate: '',
      confirmed: false, planApproved: false, approval: {}, externalBookingStatus: 'confirmed',
      provisionalStartDate: '2027-02-10', externalBooking: {
        displayStatus: 'Booking confirmed', skillsCoach: 'Coach Example',
        startsAt: '2027-02-10T10:00:00Z', endsAt: '2027-02-10T11:00:00Z',
        durationMinutes: 60, meetingLink: 'https://teams.microsoft.com/example',
      } });
    render(<LearnerDatesEditor learnerId="132" onSaved={vi.fn()} />);
    expect(await screen.findByRole('region', { name: 'Microsoft First Learning Session' })).toHaveTextContent('Coach Example');
    expect(screen.getByText(/Wednesday, 10 February 2027 · 10:00–11:00 UK · 60 minutes/)).toBeInTheDocument();
    expect(screen.getByText(/Official Start Date: Pending Admin confirmation/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Verified Teams meeting' })).toHaveAttribute('href', 'https://teams.microsoft.com/example');
  });
});
