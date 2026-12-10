import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { EducationLevelDateCard } from '../EducationLevelDateCard';

const mocks = vi.hoisted(() => ({ fetch: vi.fn(), save: vi.fn() }));
vi.mock('@/api/educationLevelDate', () => ({
  fetchEducationLevelDate: mocks.fetch,
  saveEducationLevelDate: mocks.save,
}));

beforeEach(() => vi.clearAllMocks());
afterEach(cleanup);

it('shows the saved effective date and persists an administrator correction', async () => {
  mocks.fetch.mockResolvedValue({ educationLevel: 'Full level 3', dateLevelAppliesFrom: '2026-09-01', firstSavedAt: '2026-09-01T10:00:00Z' });
  mocks.save.mockResolvedValue({ educationLevel: 'Full level 3', dateLevelAppliesFrom: '2026-08-20', firstSavedAt: '2026-09-01T10:00:00Z' });
  render(<EducationLevelDateCard kind="apprenticeship" learnerId="17" />);
  expect(await screen.findByText('01/09/2026')).toBeInTheDocument();
  expect(screen.getByRole('combobox', { name: 'Education Level' })).toHaveValue('Full level 3');
  fireEvent.click(screen.getByRole('button', { name: 'Edit Date Level Applies From' }));
  const date = screen.getByRole('combobox', { name: 'Date Level Applies From' });
  fireEvent.change(date, { target: { value: '20/08/2026' } });
  fireEvent.blur(date);
  fireEvent.submit(screen.getByRole('button', { name: 'Save date' }).closest('form')!);
  await waitFor(() => expect(mocks.save).toHaveBeenCalledWith('apprenticeship', '17', '2026-08-20'));
  expect(await screen.findByText('20/08/2026')).toBeInTheDocument();
});

it('marks undated historical education for administrator review', async () => {
  mocks.fetch.mockResolvedValue({ educationLevel: 'Level 4', dateLevelAppliesFrom: '', firstSavedAt: null });
  render(<EducationLevelDateCard kind="apprenticeship" learnerId="17" />);
  expect(await screen.findByText('Admin review needed')).toBeInTheDocument();
});
