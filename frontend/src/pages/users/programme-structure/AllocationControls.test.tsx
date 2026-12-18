import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import type { Group } from './catalogApi';
import { GroupCapacityTable } from './AllocationControls';

const request = vi.hoisted(() => vi.fn());
vi.mock('./catalogApi', async original => ({
  ...(await original<typeof import('./catalogApi')>()),
  catalogRequest: request,
}));

const group = { id: 'group-1', name: 'G1', maximum_capacity: 20, archived_at: null } as Group;
const availability = { assigned: 5, available: 15, status: 'Available', maximumCapacity: 20,
  acceptNewLearners: true, allocationEnabled: true, allocationPriority: 1 };
const onSaved = vi.fn();

function renderTable() {
  render(<GroupCapacityTable programmeId="programme-1" groups={[group]}
    canEdit preview={false} onSaved={onSaved} onOpenGroup={vi.fn()} />);
  return screen.getByRole('row', { name: /G1/ });
}

beforeEach(() => {
  request.mockReset(); onSaved.mockReset();
  request.mockImplementation((_path: string, options?: { method?: string }) =>
    Promise.resolve(options?.method === 'PATCH' ? { ...availability, maximumCapacity: 25, available: 20 } : availability));
});
afterEach(() => cleanup());

describe('explicit group capacity editing', () => {
  it('shows derived occupancy without a roster action and explains ambiguous placements', async () => {
    const row = renderTable();
    expect(await within(row).findByText('Available')).toBeVisible();
    expect(within(row).getByText('5')).toBeVisible();
    expect(within(row).queryByRole('button', { name: 'Verify roster' })).not.toBeInTheDocument();
    cleanup();
    request.mockResolvedValue({ ...availability, assigned: null, available: null,
      status: 'Review learner profiles without a linked enrolment.' });
    const unresolved = renderTable();
    expect(await within(unresolved).findByText('Review learner profiles without a linked enrolment.')).toBeVisible();
    expect(within(unresolved).getByRole('checkbox', { name: 'Accept new learners for G1' })).toBeDisabled();
    expect(within(unresolved).queryByRole('button', { name: 'Verify roster' })).not.toBeInTheDocument();
  });
  it('keeps typing and blur local, then Cancel restores the saved capacity', async () => {
    const row = renderTable();
    await waitFor(() => expect(within(row).getByText('15')).toBeVisible());
    const input = within(row).getByRole('spinbutton', { name: 'Maximum capacity for G1' });
    fireEvent.change(input, { target: { value: '25' } });
    fireEvent.blur(input);
    expect(request.mock.calls.filter(([, options]) => options?.method === 'PATCH')).toHaveLength(0);
    expect(within(row).getByText('15')).toBeVisible();
    expect(within(row).getByRole('button', { name: 'Save maximum capacity for G1' })).toBeVisible();
    fireEvent.click(within(row).getByRole('button', { name: 'Cancel maximum capacity for G1' }));
    expect(input).toHaveValue(20);
    expect(within(row).queryByRole('button', { name: 'Save maximum capacity for G1' })).not.toBeInTheDocument();
  });

  it('persists only on Save, then refreshes the remaining seats and hides the actions', async () => {
    const row = renderTable();
    await waitFor(() => expect(within(row).getByText('15')).toBeVisible());
    fireEvent.change(within(row).getByRole('spinbutton'), { target: { value: '25' } });
    fireEvent.click(within(row).getByRole('button', { name: 'Save maximum capacity for G1' }));
    await waitFor(() => expect(within(row).getByText('20')).toBeVisible());
    expect(request.mock.calls.filter(([, options]) => options?.method === 'PATCH')).toHaveLength(1);
    expect(request).toHaveBeenCalledWith(expect.any(String), {
      method: 'PATCH', data: { maximum_capacity: 25, accept_new_learners: true },
    });
    expect(within(row).getByRole('spinbutton')).toHaveValue(25);
    expect(within(row).queryByRole('button', { name: 'Save maximum capacity for G1' })).not.toBeInTheDocument();
    expect(onSaved).toHaveBeenCalledTimes(1);
  });

  it('retains the draft and saved seat count after a server validation failure', async () => {
    request.mockImplementation((_path: string, options?: { method?: string }) =>
      options?.method === 'PATCH' ? Promise.reject(new Error('Capacity cannot be below occupied seats.'))
        : Promise.resolve(availability));
    const row = renderTable();
    await waitFor(() => expect(within(row).getByText('15')).toBeVisible());
    fireEvent.change(within(row).getByRole('spinbutton'), { target: { value: '3' } });
    fireEvent.click(within(row).getByRole('button', { name: 'Save maximum capacity for G1' }));
    expect(await within(row).findByRole('status')).toHaveTextContent('Capacity cannot be below occupied seats.');
    expect(within(row).getByRole('spinbutton')).toHaveValue(3);
    expect(within(row).getByText('15')).toBeVisible();
    expect(within(row).getByRole('button', { name: 'Save maximum capacity for G1' })).toBeVisible();
    expect(onSaved).not.toHaveBeenCalled();
  });

  it('blocks duplicate Save requests and does not submit an unsaved draft with the toggle', async () => {
    let complete!: (value: typeof availability) => void;
    request.mockImplementation((_path: string, options?: { method?: string }) =>
      options?.method === 'PATCH' ? new Promise(resolve => { complete = resolve; }) : Promise.resolve(availability));
    const row = renderTable();
    await waitFor(() => expect(within(row).getByText('15')).toBeVisible());
    fireEvent.change(within(row).getByRole('spinbutton'), { target: { value: '25' } });
    expect(within(row).getByRole('checkbox', { name: 'Accept new learners for G1' })).toBeDisabled();
    const save = within(row).getByRole('button', { name: 'Save maximum capacity for G1' });
    fireEvent.click(save); fireEvent.click(save);
    expect(request.mock.calls.filter(([, options]) => options?.method === 'PATCH')).toHaveLength(1);
    complete({ ...availability, maximumCapacity: 25, available: 20 });
    await waitFor(() => expect(within(row).getByText('20')).toBeVisible());
  });
});
