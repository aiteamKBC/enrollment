import * as React from 'react';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CreateUserModal } from '../CreateUserModal';
import { CreateEmployerModal } from '../CreateEmployerModal';
import { CreateOrganisationModal } from '../CreateOrganisationModal';
import { AuthContext, type RbacContextValue } from '@/hooks/useAuth.helpers';
import type { OrganisationRow } from '@/api/employers';

const mocks = vi.hoisted(() => ({
  createLearner: vi.fn(), createEmployer: vi.fn(), createOrganisation: vi.fn(),
  fetchOrganisation: vi.fn(), updateOrganisation: vi.fn(), defaultProvider: vi.fn(),
  success: vi.fn(), error: vi.fn(),
}));
vi.mock('@/api/enrolmentUsers', async () => ({ ...await vi.importActual('@/api/enrolmentUsers'), createEnrolmentUser: mocks.createLearner }));
vi.mock('@/api/curriculum', () => ({ fetchProgrammes: async () => [], fetchCohorts: async () => [], fetchGroups: async () => [],
  peekProgrammes: () => undefined, peekCohorts: () => undefined, peekGroups: () => undefined }));
vi.mock('@/api/staffUsers', () => ({
  fetchCaseOwners: async () => ['Test Owner'],
  fetchCoachOptions: async () => [{ name: 'Learning Coach', email: 'coach@example.test' }],
  peekCaseOwners: () => undefined, peekCoachOptions: () => undefined,
}));
vi.mock('@/api/employers', () => ({
  createEmployer: mocks.createEmployer,
  createOrganisation: mocks.createOrganisation,
  fetchOrganisation: mocks.fetchOrganisation,
  updateOrganisation: mocks.updateOrganisation,
  fetchDefaultLearningProvider: mocks.defaultProvider,
  peekDefaultLearningProvider: () => undefined,
  listLearningProviders: async () => ({ results: [], count: 0, page: 1, pageSize: 10 }),
  peekLearningProviders: () => undefined,
  fetchEmployerOptions: async () => ({
    type: ['Employer', 'Training Provider', 'Our Organisation'], category: ['Marketing', 'Project Management'],
    status: ['Confirmed'], levyStatus: ['Levy', 'Non levy'],
  }),
  listEmployers: async () => ({ results: [] }),
  listOrganisations: async () => ({ results: [{ id: '1', name: 'Test organisation', type: 'Training Provider' }], count: 1 }),
  listOrganisationContacts: async () => ({ results: [] }),
  peekOrganisations: () => undefined,
}));
vi.mock("@/hooks/useToast.helpers", () => ({ useToast: () => ({ success: mocks.success, error: mocks.error }) }));
vi.mock('../Modal', () => ({ Modal: ({ children, footer }: { children: React.ReactNode; footer: React.ReactNode }) => <div>{children}{footer}</div> }));

beforeEach(() => {
  vi.clearAllMocks(); vi.stubGlobal('React', React); vi.stubGlobal('AppIcon', () => null);
  mocks.fetchOrganisation.mockImplementation(async (id: string) => ({ id, name: 'Saved organisation', type: 'Employer' }));
  mocks.defaultProvider.mockResolvedValue({ id: '12', name: 'Kent Business College', ukprn: '', isDefault: true });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it('resolves an employer edit selection by ID without loading the full organisation list', async () => {
  render(<CreateEmployerModal row={{ id: '9', name: 'Manager', firstName: 'Test', surname: 'Manager',
    email: 'manager@example.invalid', employerGroupIds: ['42'], employerGroupNames: ['Saved organisation'],
  } as never} onCreated={vi.fn()} onClose={vi.fn()} />);
  await waitFor(() => expect(mocks.fetchOrganisation).toHaveBeenCalledWith('42'));
  expect(await screen.findByText('1 record(s) selected.')).toBeInTheDocument();
});

it('requires explicit admin confirmation before switching the default Learning Provider', async () => {
  const organisation = { id: '13', name: 'Example Provider', type: 'Training Provider', status: 'Confirmed' } as OrganisationRow;
  const admin = { auth: { account: { role: 'admin' } } } as RbacContextValue;
  const confirmation = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true);
  vi.stubGlobal('confirm', confirmation);
  mocks.updateOrganisation.mockResolvedValue({ ...organisation, isDefault: true });
  render(<AuthContext.Provider value={admin}>
    <CreateOrganisationModal organisation={organisation} onClose={vi.fn()} onSaved={vi.fn()} />
  </AuthContext.Provider>);

  const fundingCard = screen.getByRole('heading', { name: 'Funding & compliance' }).closest('section');
  const defaultProvider = screen.getByRole('checkbox', { name: 'Default Learning Provider' });
  expect(fundingCard?.nextElementSibling).toContainElement(defaultProvider);

  fireEvent.click(defaultProvider);
  const save = screen.getByRole('button', { name: 'Save changes' });
  fireEvent.click(save);
  expect(confirmation).toHaveBeenCalledWith(expect.stringContaining('Existing users will keep their assigned Learning Provider'));
  expect(mocks.updateOrganisation).not.toHaveBeenCalled();
  fireEvent.click(save);
  await waitFor(() => expect(mocks.updateOrganisation).toHaveBeenCalledWith('13', {
    isDefault: true, confirmDefaultChange: true,
  }));
});

it('offers Type directly after the organisation name and saves the selected type', async () => {
  mocks.createOrganisation.mockResolvedValue({ id: '1', name: 'Example Training', type: 'Training Provider' });
  const onSaved = vi.fn();
  render(<CreateOrganisationModal onSaved={onSaved} onClose={vi.fn()} />);

  const name = screen.getByRole<HTMLInputElement>('textbox', { name: /^Name/ });
  const type = screen.getByRole('combobox', { name: /^Type/ });
  const categoryTrigger = screen.getByText('--Select--', { selector: 'summary span' });
  const categoryDropdown = categoryTrigger.closest('details');
  expect(categoryDropdown).not.toHaveAttribute('open');
  const controls = Array.from(name.form?.elements ?? []);
  expect(controls[controls.indexOf(name) + 1]).toBe(type);
  const employerIdentifier = screen.getByRole('textbox', { name: /^EDRS\/ERN number/ });
  const reference = screen.getByRole('textbox', { name: /^Reference number/ });
  expect(controls[controls.indexOf(employerIdentifier) + 1]).toBe(reference);
  await within(type).findByRole('option', { name: 'Training Provider' });
  expect(within(type).getAllByRole('option').map(option => option.textContent)).toEqual(['--Select--', 'Employer', 'Training Provider', 'Our Organisation']);
  fireEvent.click(categoryTrigger);
  expect(categoryDropdown).toHaveAttribute('open');
  const category = screen.getByRole('group', { name: /^Category/ });
  const marketing = await within(category).findByRole('checkbox', { name: 'Marketing' });
  const projectManagement = within(category).getByRole('checkbox', { name: 'Project Management' });
  expect(Array.from(name.form?.elements ?? [])[controls.indexOf(type) + 1]).toBe(marketing);
  expect(within(category).getAllByRole('checkbox')).toHaveLength(2);
  expect(marketing).not.toBeChecked();
  expect(projectManagement).not.toBeChecked();
  expect(type).toBeRequired();
  for (const select of screen.getAllByRole<HTMLSelectElement>('combobox')) {
    expect(select).toHaveValue('');
    expect(select.selectedOptions[0]).toHaveTextContent('--Select--');
  }

  fireEvent.change(name, { target: { value: 'Example Training' } });
  fireEvent.change(type, { target: { value: 'Training Provider' } });
  const projectManagementRow = within(category).getByText('Project Management', { selector: 'label' });
  fireEvent.pointerDown(projectManagementRow);
  fireEvent.blur(categoryTrigger.closest('summary')!, { relatedTarget: null });
  fireEvent.click(projectManagementRow);
  expect(projectManagement).toBeChecked();
  expect(categoryDropdown).toHaveAttribute('open');
  fireEvent.click(within(category).getByText('Marketing', { selector: 'label' }));
  expect(marketing).toBeChecked();
  expect(categoryDropdown).toHaveAttribute('open');
  expect(categoryTrigger).toHaveTextContent('Marketing, Project Management');
  fireEvent.pointerDown(reference);
  expect(categoryDropdown).not.toHaveAttribute('open');
  fireEvent.change(reference, { target: { value: 'ORG-001' } });
  fireEvent.change(screen.getByRole('textbox', { name: /^Job title/ }), { target: { value: 'Director' } });
  fireEvent.click(screen.getByRole('button', { name: 'Create' }));
  await waitFor(() => expect(mocks.createOrganisation).toHaveBeenCalledWith(
    expect.objectContaining({ name: 'Example Training', type: 'Training Provider', categories: ['Marketing', 'Project Management'], referenceNumber: 'ORG-001', contactRole: 'Director' }),
  ));
  expect(onSaved).toHaveBeenCalledOnce();
});

describe('successful creation awaiting a manual invitation', () => {
  it('creates a learner with a case owner and no skills coach', async () => {
    mocks.createLearner.mockResolvedValue({ id: '125', name: 'New Person' });
    const onCreated = vi.fn(); const onClose = vi.fn();
    render(<CreateUserModal onCreated={onCreated} onClose={onClose} />);
    fireEvent.change(screen.getByLabelText(/^First name/), { target: { value: 'New' } });
    fireEvent.change(screen.getByLabelText(/^Surname/), { target: { value: 'Person' } });
    fireEvent.change(screen.getByLabelText(/^Email/), { target: { value: 'new@example.test' } });
    await screen.findByRole('option', { name: 'Test Owner' });
    fireEvent.change(screen.getByLabelText(/^Case owner/), { target: { value: 'Test Owner' } });
    fireEvent.click(screen.getByRole('combobox', { name: 'Organisation' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Search organisations' }), { target: { value: 'Test' } });
    fireEvent.click(screen.getByRole('option', { name: 'Test organisation' }));
    expect(screen.getByLabelText(/^Skills coach/)).not.toBeRequired();
    fireEvent.click(screen.getByRole('button', { name: 'Create' }));
    await waitFor(() => expect(onCreated).toHaveBeenCalledOnce());
    expect(mocks.createLearner).toHaveBeenCalledWith(expect.objectContaining({
      caseOwner: 'Test Owner', coachName: '', coachEmail: '',
    }));
    expect(mocks.error).not.toHaveBeenCalled();
    expect(onClose).toHaveBeenCalledOnce();
  });

  it.each(['learner', 'employer'])('reports the saved %s and updates the directory instead of showing an error', async kind => {
    const row = { id: '125', name: 'New Person', invitation: { awaitingInvitation: true, invited: false, emailSent: false } };
    mocks.createLearner.mockResolvedValue(row); mocks.createEmployer.mockResolvedValue(row);
    const onCreated = vi.fn(); const onClose = vi.fn();
    render(kind === 'learner' ? <CreateUserModal onCreated={onCreated} onClose={onClose} /> : <CreateEmployerModal onCreated={onCreated} onClose={onClose} />);
    fireEvent.change(screen.getByLabelText(/^First name/), { target: { value: 'New' } });
    fireEvent.change(screen.getByLabelText(/^Surname/), { target: { value: 'Person' } });
    fireEvent.change(screen.getByLabelText(/^Email/), { target: { value: 'new@example.test' } });
    if (kind === 'employer') {
      const organisation = await screen.findByRole('checkbox', { name: 'Select Test organisation' });
      expect(screen.getByRole('columnheader', { name: 'Type' })).toBeInTheDocument();
      expect(screen.getByRole('cell', { name: 'Training Provider' })).toBeInTheDocument();
      fireEvent.click(organisation);
    }
    if (kind === 'learner') {
      // A learner is now enrolled with a case owner and a booked first session,
      // so the form cannot be submitted without them.
      // The first session is no longer arranged here: the learner books it
      // themselves after signing in. A case owner is still required, because
      // that is who they will book with.
      fireEvent.change(await screen.findByLabelText(/^Case owner/), { target: { value: 'Test Owner' } });
      fireEvent.change(await screen.findByLabelText(/^Skills coach/), { target: { value: 'coach@example.test' } });
      fireEvent.click(await screen.findByRole('combobox', { name: 'Organisation' }));
      fireEvent.change(screen.getByRole('textbox', { name: 'Search organisations' }), { target: { value: 'Test' } });
      fireEvent.click(screen.getByRole('option', { name: 'Test organisation' }));
    }
    fireEvent.click(screen.getByRole('button', { name: 'Create' }));
    await waitFor(() => expect(onCreated).toHaveBeenCalledWith(row));
    if (kind === 'learner') {
      expect(mocks.createLearner).toHaveBeenCalledWith(expect.objectContaining({
        caseOwner: 'Test Owner', coachName: 'Learning Coach', coachEmail: 'coach@example.test',
      }));
      expect(mocks.createLearner.mock.calls[0][0]).not.toHaveProperty('learningProviderId');
      expect(screen.queryByLabelText(/^Mentor/)).not.toBeInTheDocument();
      expect(mocks.createLearner.mock.calls[0][0]).not.toHaveProperty('mentor');
    } else {
      expect(mocks.createEmployer).toHaveBeenCalledWith(expect.objectContaining({ employerGroupIds: ['1'] }));
    }
    expect(onClose).toHaveBeenCalledOnce();
    expect(mocks.error).not.toHaveBeenCalled();
    if (kind === 'learner') {
      expect(mocks.success).toHaveBeenCalledWith(expect.stringContaining('learner'), expect.stringContaining('Send their invitation from Accounts'));
    } else {
      expect(mocks.success).toHaveBeenCalledWith('Line manager contact created', 'New Person was saved.');
    }
  });
});
