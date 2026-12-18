import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ update: vi.fn() }));
vi.mock('@/api/enrolmentUsers', () => ({ updateEnrolmentUser: mocks.update }));
vi.mock('@/api/programmeDates', () => ({ fetchProgrammeDates: vi.fn().mockResolvedValue({
  startDate: '', endDate: '', confirmed: false, planApproved: false, approval: {},
}), confirmProgrammeDates: vi.fn() }));
vi.mock('@/components/feature/DatePickerField', () => ({
  DatePickerField: ({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) =>
    <input type="date" aria-label={label} value={value} onChange={event => onChange(event.target.value)} />,
}));

import { LearnerDatesEditor, LearnerHeaderDates } from '../LearnerHeaderDates';

beforeEach(() => mocks.update.mockReset());

it('shows saved learner dates in the header without editable controls', () => {
  render(<LearnerHeaderDates startDate="2026-09-10" endDate="2027-09-10" />);
  expect(screen.getByText('10/09/2026')).toBeVisible();
  expect(screen.getByText('10/09/2027')).toBeVisible();
  expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
  expect(screen.queryByRole('button')).not.toBeInTheDocument();
});

it('saves ILR date edits to the existing learner record and requests a header refresh', async () => {
  const onSaved = vi.fn();
  mocks.update.mockResolvedValue({ programme: { learnerStartDate: '2026-09-10', learnerEndDate: '2027-10-01' } });
  render(<LearnerDatesEditor learnerId="123" startDate="2026-09-10" endDate="2027-09-10" onSaved={onSaved} />);
  fireEvent.change(screen.getByLabelText('End date'), { target: { value: '2027-10-01' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save dates' }));
  await waitFor(() => expect(mocks.update).toHaveBeenCalledWith('123', {
    learnerStartDate: '2026-09-10', learnerEndDate: '2027-10-01',
  }));
  expect(onSaved).toHaveBeenCalledTimes(1);
});
