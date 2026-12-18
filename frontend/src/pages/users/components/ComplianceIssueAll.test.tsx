import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ComplianceIssueAll } from './ComplianceIssueAll';

const calls = vi.hoisted(() => ({ agreement: vi.fn(), ilr: vi.fn(), plan: vi.fn(), written: vi.fn() }));
vi.mock('@/api/apprenticeshipAgreement', () => ({ issueAgreement: calls.agreement }));
vi.mock('@/api/ilrDocument', () => ({ issueIlrDocument: calls.ilr }));
vi.mock('@/api/trainingPlanDocument', () => ({ issueTrainingPlanDocument: calls.plan }));
vi.mock('@/api/writtenAgreement', () => ({ issueWrittenAgreement: calls.written }));

beforeEach(() => {
  vi.resetAllMocks();
  calls.agreement.mockResolvedValue({}); calls.ilr.mockResolvedValue({});
  calls.plan.mockResolvedValue({}); calls.written.mockResolvedValue({});
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ documents: [
    { key: 'apprenticeship-agreement', label: 'Apprenticeship Agreement', status: 'ready', reason: 'Ready to issue.' },
    { key: 'ilr', label: 'Individual Learner Record', status: 'already_issued', reason: 'Already issued.' },
    { key: 'training-plan', label: 'Training Plan', status: 'blocked', reason: 'Rebook the meeting schedule.' },
    { key: 'written-agreement', label: 'Written Agreement', status: 'ready', reason: 'Ready to issue.' },
  ] }) }));
});

it('issues only selected ready documents once and reports a partial failure', async () => {
  calls.written.mockRejectedValue(new Error('Pricing changed.'));
  const onIssued = vi.fn(async () => {});
  render(<ComplianceIssueAll learnerId="41" onIssued={onIssued} />);
  fireEvent.click(screen.getByRole('button', { name: 'Issue All' }));
  expect(await screen.findByRole('dialog', { name: 'Issue compliance documents' })).toBeVisible();
  expect(screen.getByRole('checkbox', { name: 'Issue Training Plan' })).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: 'Confirm issue of 2' }));
  await waitFor(() => expect(onIssued).toHaveBeenCalledTimes(1));
  expect(calls.agreement).toHaveBeenCalledExactlyOnceWith('41');
  expect(calls.written).toHaveBeenCalledExactlyOnceWith('41');
  expect(calls.ilr).not.toHaveBeenCalled(); expect(calls.plan).not.toHaveBeenCalled();
  expect(screen.getByText(/Written Agreement: failed/)).toBeVisible();
  expect(screen.queryByRole('button', { name: /Confirm issue/ })).not.toBeInTheDocument();
});
