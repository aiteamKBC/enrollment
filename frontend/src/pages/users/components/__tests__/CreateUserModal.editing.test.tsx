import * as React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { UserListRow } from '../../types';
import { CreateUserModal } from '../CreateUserModal';

const mocks = vi.hoisted(() => ({
  fields: vi.fn(), update: vi.fn(), create: vi.fn(), coaches: vi.fn(),
  organisations: vi.fn(), fetchOrganisation: vi.fn(), defaultProvider: vi.fn(), providers: vi.fn(),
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
  peekProgrammes: () => undefined, peekCohorts: () => undefined, peekGroups: () => undefined,
}));
vi.mock('@/api/staffUsers', () => ({
  fetchCaseOwners: async () => ['Old Owner', 'New Owner'],
  fetchCoachOptions: mocks.coaches,
  peekCaseOwners: () => undefined, peekCoachOptions: () => undefined,
}));
vi.mock('@/api/employers', () => ({
  listOrganisationContacts: async () => ({ results: [
    { id: '7', name: 'Old Manager', organisationId: '1' },
    { id: '8', name: 'New Manager', organisationId: '1' },
  ] }),
  listOrganisations: mocks.organisations,
  peekOrganisations: () => undefined,
  fetchOrganisation: mocks.fetchOrganisation,
  fetchDefaultLearningProvider: mocks.defaultProvider,
  peekDefaultLearningProvider: () => undefined,
  listLearningProviders: mocks.providers,
  peekLearningProviders: () => undefined,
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
  mocks.fetchOrganisation.mockImplementation(async (id: string) => ({ id, name: id === '13' ? 'Historical Provider' : 'Example Org', ukprn: '12345678' }));
  mocks.defaultProvider.mockResolvedValue({ id: '12', name: 'Kent Business College', ukprn: '', isDefault: true });
  mocks.providers.mockResolvedValue({ results: [{ id: '12', name: 'Kent Business College', ukprn: '', isDefault: true }], count: 1, page: 1, pageSize: 10 });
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

it('loads bounded organisation pages and searches remotely before selection', async () => {
  mocks.organisations.mockImplementation(async ({ search, page }: { search?: string; page?: number }) => {
    if (search) return { results: [{ id: '3', name: 'Beta Org' }], count: 1 };
    return page === 2
      ? { results: [{ id: '2', name: 'Second Org' }], count: 2 }
      : { results: [{ id: '1', name: 'Example Org' }], count: 2 };
  });
  render(<CreateUserModal onClose={vi.fn()} onCreated={vi.fn()} />);
  await waitFor(() => expect(mocks.organisations).toHaveBeenCalledWith({ search: undefined, page: 1 }));
  fireEvent.click(screen.getByRole('combobox', { name: 'Organisation' }));
  fireEvent.click(screen.getByRole('button', { name: 'Load more organisations' }));
  await waitFor(() => expect(mocks.organisations).toHaveBeenCalledWith({ search: undefined, page: 2 }));
  fireEvent.change(screen.getByRole('textbox', { name: 'Search organisations' }), { target: { value: 'Beta' } });
  await waitFor(() => expect(mocks.organisations).toHaveBeenCalledWith({ search: 'Beta', page: 1 }));
  fireEvent.click(await screen.findByRole('option', { name: 'Beta Org' }));
  expect(screen.getByRole('combobox', { name: 'Organisation' })).toHaveTextContent('Beta Org');
});

it('prefills the saved Learning Provider and saves a provider override separately from the employer', async () => {
  mocks.fields.mockResolvedValue({
    username: 'Sample Learner', email: 'learner@example.test', learnerType: 'apprenticeship',
    caseOwner: 'Old Owner', organisationId: 1, learningProviderId: 13,
  });
  render(<CreateUserModal editing={{ id: '42', name: 'Sample Learner' } as UserListRow}
    onClose={vi.fn()} onCreated={vi.fn()} />);

  await waitFor(() => expect(mocks.fetchOrganisation).toHaveBeenCalledWith('13'));
  const provider = screen.getByRole('combobox', { name: 'Learning Provider' });
  expect(provider).toHaveTextContent('Historical Provider');
  expect(mocks.providers).not.toHaveBeenCalled();
  fireEvent.click(provider);
  await waitFor(() => expect(mocks.providers).toHaveBeenCalledWith('', 1));
  fireEvent.click(await screen.findByRole('option', { name: 'Kent Business College' }));
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  await waitFor(() => expect(mocks.update).toHaveBeenCalledWith('42', expect.objectContaining({
    organisationId: 1, learningProviderId: 12,
  })));
});

it('shows the current default Learning Provider when creating a learner', async () => {
  render(<CreateUserModal onClose={vi.fn()} onCreated={vi.fn()} />);
  await screen.findByRole('option', { name: 'Kent Business College' });
  expect(screen.getByRole('combobox', { name: 'Learning Provider' })).toHaveValue('12');
  expect(screen.getByRole('combobox', { name: 'Learning Provider' })).toBeDisabled();
  expect(mocks.defaultProvider).toHaveBeenCalledOnce();
  expect(mocks.providers).not.toHaveBeenCalled();
});

it('preserves a historical provider assignment when saving other learner fields', async () => {
  mocks.fields.mockResolvedValue({ username: 'Sample Learner', email: 'learner@example.test',
    learnerType: 'apprenticeship', caseOwner: 'Old Owner', organisationId: 1, learningProviderId: 13 });
  render(<CreateUserModal editing={{ id: '42', name: 'Sample Learner' } as UserListRow}
    onClose={vi.fn()} onCreated={vi.fn()} />);
  await waitFor(() => expect(screen.getByRole('combobox', { name: 'Learning Provider' })).toHaveTextContent('Historical Provider'));
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  await waitFor(() => expect(mocks.update).toHaveBeenCalledOnce());
  expect(mocks.update.mock.calls[0][1]).not.toHaveProperty('learningProviderId');
  expect(mocks.providers).not.toHaveBeenCalled();
});

it('searches and pages eligible provider options only after opening the edit dropdown', async () => {
  mocks.fields.mockResolvedValue({ username: 'Sample Learner', email: 'learner@example.test',
    learnerType: 'apprenticeship', caseOwner: 'Old Owner', learningProviderId: 13 });
  mocks.providers.mockImplementation(async (search: string, page: number) => ({
    count: search ? 1 : 2, page, pageSize: 1,
    results: search ? [{ id: '15', name: 'Search Provider', ukprn: '', isDefault: false }]
      : [{ id: String(page + 11), name: `Provider ${page}`, ukprn: '', isDefault: false }],
  }));
  render(<CreateUserModal editing={{ id: '42', name: 'Sample Learner' } as UserListRow}
    onClose={vi.fn()} onCreated={vi.fn()} />);
  const picker = await screen.findByRole('combobox', { name: 'Learning Provider' });
  expect(mocks.providers).not.toHaveBeenCalled();
  fireEvent.click(picker);
  await waitFor(() => expect(mocks.providers).toHaveBeenCalledWith('', 1));
  fireEvent.click(screen.getByRole('button', { name: 'Load more providers' }));
  await waitFor(() => expect(mocks.providers).toHaveBeenCalledWith('', 2));
  fireEvent.change(screen.getByRole('textbox', { name: 'Search learning providers' }), { target: { value: 'Search' } });
  await waitFor(() => expect(mocks.providers).toHaveBeenCalledWith('Search', 1));
  expect(picker).toHaveTextContent('Historical Provider');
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
