import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { StaffAssignmentControl, type AssignmentPerson } from './StaffAssignmentControl';
import { notifyStaffDirectoryChanged } from '@/api/staffDirectoryEvents';

const request = vi.hoisted(() => vi.fn());
vi.mock('./catalogApi', async original => ({ ...(await original<typeof import('./catalogApi')>()), catalogRequest: request }));
const coach: AssignmentPerson = { id: 'coach-uuid', name: 'Alex Coach', email: 'coach@example.test', staffId: 12, eligible: true, issue: '' };
const unavailable: AssignmentPerson = { ...coach, id: 'inactive', name: 'Inactive Coach', staffId: 13, eligible: false, issue: 'Inactive staff account' };
afterEach(() => { cleanup(); notifyStaffDirectoryChanged(); request.mockReset(); });

it('searches Skills Coach identities, persists selection, survives remount and clears explicitly', async () => {
  let selected: AssignmentPerson | null = null;
  let revision = 0;
  request.mockImplementation(async (path: string, options?: { method?: string; data?: { staff_id: string | null; revision: number } }) => {
    if (path.startsWith('assignment-staff/')) return { staff: [coach, unavailable] };
    if (options?.method === 'PATCH') { selected = options.data?.staff_id ? coach : null; revision++; }
    return { selected, revision, recordUnavailable: false, legacyStaffId: 'source-uuid' };
  });
  const user = userEvent.setup();
  const props = { programmeId: 'pcp', recordId: 'group', resource: 'groups' as const, canEdit: true, label: 'Skills Coach for Group 1' };
  const first = render(<StaffAssignmentControl {...props} />);
  await waitFor(() => expect(screen.getByRole('combobox')).toBeEnabled());
  await user.click(screen.getByRole('combobox'));
  await user.type(screen.getByPlaceholderText('Search Skills Coaches by name'), 'Alex');
  await user.click(screen.getByRole('option', { name: /Alex Coach/ }));
  await screen.findByText('Saved');
  expect(request).toHaveBeenCalledWith(expect.stringContaining('groups/group/staff-assignment/'), expect.objectContaining({ data: { staff_id: coach.id, revision: 0 } }));
  first.unmount(); render(<StaffAssignmentControl {...props} />);
  await waitFor(() => expect(screen.getByRole('combobox')).toHaveTextContent('Alex Coach'));
  expect(screen.getByText(/Previous\/source assignment retained/)).toBeVisible();
  await user.click(screen.getByRole('combobox'));
  await user.click(screen.getByRole('option', { name: 'Unassigned' }));
  await screen.findByText('Saved');
  expect(request).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ data: { staff_id: null, revision: 1 } }));
});

it('uses the existing Tutor role directory and reports a failed save without changing selection', async () => {
  request.mockImplementation(async (path: string, options?: { method?: string }) => {
    if (path.startsWith('assignment-staff/')) return { staff: [{ ...coach, name: 'Taylor Tutor' }] };
    if (options?.method) throw new Error('Another administrator changed this assignment. Reload and try again.');
    return { selected: null, revision: 4, recordUnavailable: false, legacyStaffId: null };
  });
  render(<StaffAssignmentControl programmeId="apm" recordId="delivery" resource="deliveries" canEdit label="Tutor for Module A" />);
  const user = userEvent.setup();
  await waitFor(() => expect(screen.getByRole('combobox')).toBeEnabled());
  await user.click(screen.getByRole('combobox'));
  await user.type(screen.getByPlaceholderText('Search Tutor accounts by name'), 'Taylor');
  await user.click(screen.getByRole('option', { name: /Taylor Tutor/ }));
  expect(await screen.findByRole('alert')).toHaveTextContent('Another administrator');
  expect(screen.getByRole('combobox')).toHaveTextContent('Unassigned');
  expect(request).toHaveBeenCalledWith('assignment-staff/?kind=tutor');
});

it('retains and labels unavailable assignments and disables archived record editing', async () => {
  request.mockImplementation(async (path:string)=>path.startsWith('assignment-staff/')?{staff:[unavailable]}:{ selected: unavailable, revision: 2, recordUnavailable: true, legacyStaffId: null });
  render(<StaffAssignmentControl programmeId="pcp" recordId="archived" resource="groups" canEdit label="Archived group coach" />);
  await screen.findByText(/Inactive staff account/);
  expect(screen.getByRole('combobox')).toBeDisabled();
  expect(screen.getByText(/Record archived or unavailable/)).toBeVisible();
});

it('explains the staff-management correction for an assigned administrator without Coach access', async () => {
  const admin = { ...unavailable, name: 'Gamal Ahmed', issue: 'Coach access required' };
  request.mockImplementation(async (path: string) => path.startsWith('assignment-staff/')
    ? { staff: [admin] } : { selected: admin, revision: 2, recordUnavailable: false, legacyStaffId: null });
  render(<StaffAssignmentControl programmeId="marketing" recordId="g1" resource="groups" canEdit label="Skills Coach for G1" />);
  expect(await screen.findByText('Grant Coach access in Staff management. Assignment retained.')).toBeVisible();
});
