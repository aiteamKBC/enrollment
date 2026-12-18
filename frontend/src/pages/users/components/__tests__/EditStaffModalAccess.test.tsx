import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { StaffUserRow } from '@/api/staffUsers';

const updateStaffUser = vi.fn();
vi.mock('@/api/staffUsers', async () => {
  const actual = await vi.importActual<typeof import('@/api/staffUsers')>('@/api/staffUsers');
  return { ...actual, updateStaffUser: (...args: unknown[]) => updateStaffUser(...args) };
});
vi.mock('@/hooks/useToast.helpers', () => ({
  useToast: () => ({ success: vi.fn(), error: vi.fn() }),
}));

const { EditStaffModal } = await import('../EditStaffModal');
const row = {
  id: '69', name: 'Gamal Ahmed', email: 'gamal@example.test',
  position: 'Admin', type: 'Admin', subscriptionStatus: 'FullUser',
  access: 'super-admin', accesses: ['super-admin'],
} as StaffUserRow;

beforeEach(() => {
  updateStaffUser.mockReset();
  updateStaffUser.mockResolvedValue({ ...row, accesses: ['super-admin', 'coach'] });
});

describe('EditStaffModal access grants', () => {
  it('adds Coach while preserving Super Admin through the staff API', async () => {
    render(<EditStaffModal row={row} canManageAccess onClose={vi.fn()} onSaved={vi.fn()} />);
    fireEvent.click(screen.getByRole('checkbox', { name: 'Coach access' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(updateStaffUser).toHaveBeenCalledWith('69', {
      accesses: ['super-admin', 'coach'],
    }));
  });

  it('does not offer access editing to non-admin staff', () => {
    render(<EditStaffModal row={row} canManageAccess={false} onClose={vi.fn()} onSaved={vi.fn()} />);
    expect(screen.queryByRole('checkbox', { name: 'Coach access' })).not.toBeInTheDocument();
  });
});
