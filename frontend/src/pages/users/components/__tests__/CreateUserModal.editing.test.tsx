import * as React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { UserListRow } from '../../types';
import { CreateUserModal } from '../CreateUserModal';

const mocks = vi.hoisted(() => ({
  fields: vi.fn(), update: vi.fn(), create: vi.fn(), coaches: vi.fn(),
  success: vi.fn(), error: vi.fn(), warning: vi.fn(),
}));

vi.mock('@/api/enrolmentUsers', async () => ({
  ...await vi.importActual('@/api/enrolmentUsers'),
  fetchEnrolmentUserFields: mocks.fields,
  updateEnrolmentUser: mocks.update,
  createEnrolmentUser: mocks.create,
}));
vi.mock('@/api/curriculum', () => ({
  fetchProgrammes: async () => [], fetchCohorts: async () => [], fetchGroups: async () => [],
}));
vi.mock('@/api/staffUsers', () => ({
  fetchCaseOwners: async () => ['Old Owner', 'New Owner'],
  fetchCoachOptions: mocks.coaches,
}));
vi.mock('@/api/employers', () => ({
  listEmployers: async () => ({ results: [
    { id: '7', name: 'Old Manager', employerGroupIds: ['1'], employerGroupNames: ['Example Org'] },
    { id: '8', name: 'New Manager', employerGroupIds: ['1'], employerGroupNames: ['Example Org'] },
  ] }),
  listOrganisations: async () => ({ results: [{ id: '1', name: 'Example Org' }], count: 1 }),
}));
vi.mock('@/hooks/useToast.helpers', () => ({ useToast: () => mocks }));
vi.mock('../Modal', () => ({
  Modal: ({ children, footer }: { children: React.ReactNode; footer: React.ReactNode }) => <div>{children}{footer}</div>,
}));

beforeEach(() => {
  vi.resetAllMocks();
  vi.stubGlobal('AppIcon', () => null);
  vi.stubGlobal('fetch', vi.fn(() => Promise.reject(new Error('Unexpected network request'))));
  mocks.coaches.mockResolvedValue([{ name: 'Assigned Coach', email: 'assigned@example.test' }]);
  mocks.fields.mockResolvedValue({
    username: 'Sample Learner', email: 'learner@example.test', learnerType: 'apprenticeship',
    status: 'FullUser', programmeStatus: 'Onboarding', caseOwner: 'Old Owner',
    organisationId: 1, organization: 'Example Org', employerId: 7,
    lineManager: 'Old Manager', coachName: 'Former Coach', coachEmail: 'former@example.test',
  });
  mocks.update.mockImplementation(async (_id: string, payload: Record<string, unknown>) => {
    // Match the server's validation boundary: explicitly submitting the old
    // coach would require Coach or Tutor access and reject the entire profile update.
    if (payload.coachEmail === 'former@example.test') {
      throw new Error('The selected skills coach must have Coach or Tutor access.');
    }
    return {};
  });
});

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it.each([
  ['apprenticeship', 'Former Coach', 'former@example.test'],
  ['commercial', 'Former Coach', 'former@example.test'],
])('saves the %s learner manager and case owner while preserving stored coach %s', async (learnerType, coachName, coachEmail) => {
  mocks.fields.mockResolvedValue({
    username: 'Sample Learner', email: 'learner@example.test', learnerType,
    status: 'FullUser', programmeStatus: 'Onboarding', caseOwner: 'Old Owner',
    organisationId: 1, organization: 'Example Org', employerId: 7,
    lineManager: 'Old Manager', coachName, coachEmail, mentor: 'Saved Mentor',
  });
  const onClose = vi.fn();
  const onSaved = vi.fn();
  const onCreated = vi.fn();
  render(<CreateUserModal editing={{ id: '42', name: 'Sample Learner' } as UserListRow}
    onClose={onClose} onCreated={onCreated} onSaved={onSaved} />);

  await screen.findByDisplayValue('Sample Learner');
  await screen.findByRole('option', { name: 'New Manager — Example Org' });
  expect(screen.queryByLabelText(/^Mentor/)).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText(/^Manager/), { target: { value: '8' } });
  fireEvent.change(screen.getByLabelText(/^Case owner/), { target: { value: 'New Owner' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

  await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
  expect(mocks.update).toHaveBeenCalledOnce();
  expect(mocks.update).toHaveBeenCalledWith('42', expect.objectContaining({
    employerId: 8, organisationId: 1, lineManager: 'New Manager', caseOwner: 'New Owner',
  }));
  const payload = mocks.update.mock.calls[0][1];
  expect(payload).not.toHaveProperty('coachName');
  expect(payload).not.toHaveProperty('coachEmail');
  expect(payload).not.toHaveProperty('learnerType');
  expect(payload).not.toHaveProperty('mentor');
  expect(mocks.error).not.toHaveBeenCalled();
  expect(onClose).toHaveBeenCalledOnce();
  expect(onCreated).not.toHaveBeenCalled();
  expect(mocks.create).not.toHaveBeenCalled();
});

it.each([
  ['apprenticeship', '', ''],
  ['commercial', null, null],
  ['commercial', 'Former Coach', null],
])('requires a Skills coach before saving a %s learner with an incomplete assignment', async (learnerType, coachName, coachEmail) => {
  mocks.fields.mockResolvedValue({
    username: 'Sample Learner', email: 'learner@example.test', learnerType,
    caseOwner: 'Old Owner', coachName, coachEmail,
  });
  const onSaved = vi.fn();
  const onClose = vi.fn();
  render(<CreateUserModal editing={{ id: '42', name: 'Sample Learner' } as UserListRow}
    onClose={onClose} onCreated={vi.fn()} onSaved={onSaved} />);
  await screen.findByDisplayValue('Sample Learner');
  expect(screen.getByLabelText(/^Skills coach/)).toBeRequired();
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  expect(mocks.error).toHaveBeenCalledWith('Missing details', 'Please complete: Skills coach');
  expect(mocks.update).not.toHaveBeenCalled();
  expect(onSaved).not.toHaveBeenCalled();
  expect(onClose).not.toHaveBeenCalled();
});

it('saves an explicitly selected Skills coach independently of the case owner and manager', async () => {
  const onSaved = vi.fn();
  render(<CreateUserModal editing={{ id: '42', name: 'Sample Learner' } as UserListRow}
    onClose={vi.fn()} onCreated={vi.fn()} onSaved={onSaved} />);
  await screen.findByDisplayValue('Sample Learner');
  await screen.findByRole('option', { name: 'Assigned Coach' });
  fireEvent.change(screen.getByLabelText(/^Skills coach/), { target: { value: 'assigned@example.test' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
  expect(mocks.update).toHaveBeenCalledWith('42', expect.objectContaining({
    coachName: 'Assigned Coach', coachEmail: 'assigned@example.test',
    caseOwner: 'Old Owner', employerId: 7,
  }));
  expect(mocks.error).not.toHaveBeenCalled();
});

it('requires a replacement coach after clearing the selection', async () => {
  const onSaved = vi.fn();
  render(<CreateUserModal editing={{ id: '42', name: 'Sample Learner' } as UserListRow}
    onClose={vi.fn()} onCreated={vi.fn()} onSaved={onSaved} />);
  await screen.findByDisplayValue('Sample Learner');
  await screen.findByRole('option', { name: 'Assigned Coach' });
  expect(screen.getByLabelText(/^Skills coach/)).toHaveValue('former@example.test');
  fireEvent.change(screen.getByLabelText(/^Skills coach/), { target: { value: '' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  expect(mocks.error).toHaveBeenCalledWith('Missing details', 'Please complete: Skills coach');
  expect(mocks.update).not.toHaveBeenCalled();
  expect(onSaved).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText(/^Skills coach/), { target: { value: 'assigned@example.test' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
  expect(mocks.update).toHaveBeenCalledWith('42', expect.objectContaining({
    coachName: 'Assigned Coach', coachEmail: 'assigned@example.test', caseOwner: 'Old Owner', employerId: 7,
  }));
});

it('preserves the stored coach if loading coach options fails', async () => {
  mocks.coaches.mockRejectedValue(new Error('Options unavailable'));
  const onSaved = vi.fn();
  render(<CreateUserModal editing={{ id: '42', name: 'Sample Learner' } as UserListRow}
    onClose={vi.fn()} onCreated={vi.fn()} onSaved={onSaved} />);
  await screen.findByDisplayValue('Sample Learner');
  await screen.findByText(/Could not load skills coaches/);
  expect(screen.getByLabelText(/^Skills coach/)).toBeDisabled();
  fireEvent.change(screen.getByLabelText(/^Case owner/), { target: { value: 'New Owner' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
  expect(mocks.update.mock.calls[0][1]).not.toHaveProperty('coachName');
  expect(mocks.update.mock.calls[0][1]).not.toHaveProperty('coachEmail');
});

it('keeps a legacy case owner visible and unchanged when assigning a coach', async () => {
  mocks.fields.mockResolvedValue({
    username: 'Sample Learner', email: 'learner@example.test', learnerType: 'commercial',
    caseOwner: 'Legacy Owner', coachName: '', coachEmail: '',
  });
  const onSaved = vi.fn();
  render(<CreateUserModal editing={{ id: '42', name: 'Sample Learner' } as UserListRow}
    onClose={vi.fn()} onCreated={vi.fn()} onSaved={onSaved} />);
  await screen.findByDisplayValue('Sample Learner');
  await screen.findByRole('option', { name: 'Assigned Coach' });
  expect(screen.getByLabelText(/^Case owner/)).toHaveValue('Legacy Owner');
  expect(screen.getByRole('option', { name: 'Legacy Owner (current assignment)' })).toBeDisabled();
  fireEvent.change(screen.getByLabelText(/^Skills coach/), { target: { value: 'assigned@example.test' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
  expect(mocks.update).toHaveBeenCalledWith('42', expect.objectContaining({
    caseOwner: 'Legacy Owner', coachName: 'Assigned Coach', coachEmail: 'assigned@example.test',
  }));
});
