import * as React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { UserListRow } from '../../types';
import { CreateUserModal } from '../CreateUserModal';

const mocks = vi.hoisted(() => ({
  fields: vi.fn(), update: vi.fn(), create: vi.fn(), coaches: vi.fn(),
  organisations: vi.fn(),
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
  listOrganisationContactOptions: async () => ({ results: [
    { id: '7', name: 'Old Manager', organisationId: '1', email: 'old@example.test' },
    { id: '8', name: 'New Manager', organisationId: '1', email: 'new@example.test' },
  ] }),
  listOrganisationOptions: mocks.organisations,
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
  mocks.organisations.mockResolvedValue({ results: [{ id: '1', name: 'Example Org' }], count: 1 });
  mocks.fields.mockResolvedValue({
    username: 'Sample Learner', email: 'learner@example.test', learnerType: 'apprenticeship',
    status: 'FullUser', programmeStatus: 'Onboarding', caseOwner: 'Old Owner',
    organisationId: 1, organization: 'Example Org', lineManagerContactId: 7,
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

it('shows organisation names without a postcode even when two organisations have the same name', async () => {
  mocks.organisations.mockResolvedValue({ results: [
    { id: '1', name: 'Example Org', postCode: 'ME14 5FY' },
    { id: '2', name: 'Example Org', postCode: 'CT1 1AA' },
  ] });
  render(<CreateUserModal onClose={vi.fn()} onCreated={vi.fn()} />);

  fireEvent.click(screen.getByRole('combobox', { name: 'Organisation' }));
  const options = await screen.findAllByRole('option', { name: 'Example Org' });
  expect(options).toHaveLength(2);
  expect(screen.queryByRole('option', { name: /ME14 5FY|CT1 1AA/ })).not.toBeInTheDocument();
});

it('prefills the saved Learning Provider and saves a provider override separately from the employer', async () => {
  mocks.organisations.mockResolvedValue({ results: [
    { id: '1', name: 'Example Org', type: 'Employer', status: 'Confirmed' },
    { id: '12', name: 'Kent Business College', type: 'Our Organisation', status: 'Confirmed', isDefault: true },
    { id: '13', name: 'Example Provider', type: 'Training Provider', status: 'Confirmed', ukprn: '12345678' },
    { id: '14', name: 'Pending Provider', type: 'Training Provider', status: 'Opportunity' },
  ] });
  mocks.fields.mockResolvedValue({
    username: 'Sample Learner', email: 'learner@example.test', learnerType: 'apprenticeship',
    caseOwner: 'Old Owner', organisationId: 1, learningProviderId: 13,
  });
  render(<CreateUserModal editing={{ id: '42', name: 'Sample Learner' } as UserListRow}
    onClose={vi.fn()} onCreated={vi.fn()} />);

  await screen.findByRole('option', { name: 'Example Provider · UKPRN 12345678' });
  const provider = screen.getByRole('combobox', { name: 'Learning Provider' });
  expect(provider).toHaveValue('13');
  expect(screen.queryByRole('option', { name: 'Pending Provider' })).not.toBeInTheDocument();
  fireEvent.change(provider, { target: { value: '12' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  await waitFor(() => expect(mocks.update).toHaveBeenCalledWith('42', expect.objectContaining({
    organisationId: 1, learningProviderId: 12,
  })));
});

it('shows the current default Learning Provider when creating a learner', async () => {
  mocks.organisations.mockResolvedValue({ results: [
    { id: '12', name: 'Kent Business College', type: 'Our Organisation', status: 'Confirmed', isDefault: true },
  ] });
  render(<CreateUserModal onClose={vi.fn()} onCreated={vi.fn()} />);
  await screen.findByRole('option', { name: 'Kent Business College' });
  expect(screen.getByRole('combobox', { name: 'Learning Provider' })).toHaveValue('12');
  expect(screen.getByRole('combobox', { name: 'Learning Provider' })).toBeDisabled();
});

it.each([
  ['apprenticeship', 'Former Coach', 'former@example.test'],
  ['commercial', 'Former Coach', 'former@example.test'],
])('saves the %s learner manager and case owner while preserving stored coach %s', async (learnerType, coachName, coachEmail) => {
  mocks.fields.mockResolvedValue({
    username: 'Sample Learner', email: 'learner@example.test', learnerType,
    status: 'FullUser', programmeStatus: 'Onboarding', caseOwner: 'Old Owner',
    organisationId: 1, organization: 'Example Org', lineManagerContactId: 7,
    lineManager: 'Old Manager', coachName, coachEmail, mentor: 'Saved Mentor',
  });
  const onClose = vi.fn();
  const onSaved = vi.fn();
  const onCreated = vi.fn();
  render(<CreateUserModal editing={{ id: '42', name: 'Sample Learner' } as UserListRow}
    onClose={onClose} onCreated={onCreated} onSaved={onSaved} />);

  await screen.findByDisplayValue('Sample Learner');
  await screen.findAllByRole('option', { name: 'New Manager' });
  expect(screen.queryByRole('option', { name: /new@example\.test/ })).not.toBeInTheDocument();
  expect(screen.queryByLabelText(/^Mentor/)).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText(/^Line manager/), { target: { value: '8' } });
  fireEvent.change(screen.getByLabelText(/^Employer representative/), { target: { value: '7' } });
  fireEvent.change(screen.getByLabelText(/^Case owner/), { target: { value: 'New Owner' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

  await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
  expect(mocks.update).toHaveBeenCalledOnce();
  expect(mocks.update).toHaveBeenCalledWith('42', expect.objectContaining({
    lineManagerContactId: 8, representativeContactId: 7, organisationId: 1, caseOwner: 'New Owner',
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
])('saves a %s learner with an empty or incomplete skills coach assignment', async (learnerType, coachName, coachEmail) => {
  mocks.fields.mockResolvedValue({
    username: 'Sample Learner', email: 'learner@example.test', learnerType,
    caseOwner: 'Old Owner', coachName, coachEmail,
  });
  const onSaved = vi.fn();
  const onClose = vi.fn();
  render(<CreateUserModal editing={{ id: '42', name: 'Sample Learner' } as UserListRow}
    onClose={onClose} onCreated={vi.fn()} onSaved={onSaved} />);
  await screen.findByDisplayValue('Sample Learner');
  expect(screen.getByLabelText(/^Skills coach/)).not.toBeRequired();
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
  expect(mocks.update.mock.calls[0][1]).not.toHaveProperty('coachName');
  expect(mocks.update.mock.calls[0][1]).not.toHaveProperty('coachEmail');
  expect(mocks.error).not.toHaveBeenCalled();
  expect(onClose).toHaveBeenCalledOnce();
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
    caseOwner: 'Old Owner', lineManagerContactId: 7,
  }));
  expect(mocks.error).not.toHaveBeenCalled();
});

it('saves a cleared skills coach without requiring a replacement', async () => {
  const onSaved = vi.fn();
  render(<CreateUserModal editing={{ id: '42', name: 'Sample Learner' } as UserListRow}
    onClose={vi.fn()} onCreated={vi.fn()} onSaved={onSaved} />);
  await screen.findByDisplayValue('Sample Learner');
  await screen.findByRole('option', { name: 'Assigned Coach' });
  expect(screen.getByLabelText(/^Skills coach/)).toHaveValue('former@example.test');
  fireEvent.change(screen.getByLabelText(/^Skills coach/), { target: { value: '' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
  expect(mocks.update).toHaveBeenCalledWith('42', expect.objectContaining({
    coachName: '', coachEmail: '', caseOwner: 'Old Owner', lineManagerContactId: 7,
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
