import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { EmploymentStatusCard } from '../EmploymentStatusCard';

const mocks = vi.hoisted(() => ({ fetch: vi.fn(), save: vi.fn() }));
vi.mock('@/api/employmentStatus', () => ({
  fetchEmploymentStatuses: mocks.fetch,
  saveEmploymentStatus: mocks.save,
}));

beforeEach(() => vi.clearAllMocks());
afterEach(cleanup);

it('shows the onboarding status once and dates it through Edit before Add is available', async () => {
  const initial = { employmentStatus: 'In paid employment', statusCode: '10', dateStatusApplies: '',
    source: 'onboarding', pendingReview: true, current: false, employmentStartDate: '2026-08-01', jobTitle: 'Coordinator',
    selfEmployed: false, fullTimeEducation: false, workingHoursPerWeek: '37.5', stateBenefits: 'None' };
  mocks.fetch.mockResolvedValue({ records: [initial], canEdit: true });
  mocks.save.mockResolvedValue({ records: [{ ...initial, dateStatusApplies: '2026-09-01', pendingReview: false, current: true }], canEdit: true });
  render(<EmploymentStatusCard kind="apprenticeship" learnerId="17" />);
  expect(await screen.findByText('10 - In paid employment')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Add employment status' })).toBeDisabled();
  expect(screen.getByRole('button', { name: 'Edit initial status' })).toBeEnabled();
  fireEvent.click(screen.getByRole('button', { name: 'Edit employment status from onboarding' }));
  expect(screen.getByRole('textbox', { name: /Agreement identifier/ })).not.toBeRequired();
  const date = screen.getByRole('combobox', { name: 'Date Status Applies' });
  fireEvent.change(date, { target: { value: '01/09/2026' } });
  fireEvent.blur(date);
  fireEvent.submit(screen.getByRole('button', { name: 'Save status' }).closest('form')!);
  await waitFor(() => expect(mocks.save).toHaveBeenCalledWith('apprenticeship', '17',
    expect.objectContaining({ dateStatusApplies: '2026-09-01', employmentStartDate: '2026-08-01' }), ''));
  expect(await screen.findByText('01/09/2026')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Add employment status' })).toBeEnabled();
});

it('allows a later record when the onboarding status already has a dated source', async () => {
  mocks.fetch.mockResolvedValue({ records: [{ employmentStatus: 'In paid employment', statusCode: '10',
    dateStatusApplies: '2026-09-01', source: 'onboarding', pendingReview: false, current: true }], canEdit: true });
  render(<EmploymentStatusCard kind="apprenticeship" learnerId="17" />);
  expect(await screen.findByText('01/09/2026')).toBeInTheDocument();
  expect(screen.queryByText('Needs review')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Add employment status' }));
  expect(screen.getByRole('heading', { name: 'Add employment status' })).toBeInTheDocument();
});

it('keeps previous dated records visible when Add is opened', async () => {
  mocks.fetch.mockResolvedValue({ records: [
    { employmentStatus: 'In paid employment', statusCode: '10', dateStatusApplies: '2026-09-01', current: true },
    { employmentStatus: 'Not known / not provided', statusCode: '98', dateStatusApplies: '2026-01-01', current: false },
  ], canEdit: true });
  render(<EmploymentStatusCard kind="apprenticeship" learnerId="17" />);
  expect(await screen.findByText('01/09/2026')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Add employment status' }));
  expect(screen.getByText('01/01/2026')).toBeInTheDocument();
  expect(screen.getByRole('heading', { name: 'Add employment status' })).toBeInTheDocument();
});
