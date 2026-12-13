import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { updateEnrolmentUser } from '@/api/enrolmentUsers';
import type { EnrolmentBoard } from '../types';
import { LearnerDatesEditor } from './LearnerHeaderDates';

vi.mock('@/api/enrolmentUsers', () => ({ updateEnrolmentUser: vi.fn() }));

describe('LearnerDatesEditor', () => {
  beforeEach(() => vi.resetAllMocks());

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
});
