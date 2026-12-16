import { beforeEach, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { SignatureField } from '../steps/fields';
const api = vi.hoisted(() => ({ save: vi.fn(), prepare: vi.fn(), change: vi.fn() }));
vi.mock('@/hooks/useAuth.helpers', () => ({ useAuth: () => ({ auth: {
  user: { fullName: 'Synthetic Learner' }, account: { role: 'learner', subjectType: 'learner', subjectId: 991 },
} }) }));
vi.mock('@/api/savedSignature', () => ({ fetchSavedSignature: async () => ({ signature: '' }), saveSignature: api.save }));
vi.mock('@/lib/typedSignature', async original => ({ ...await original<typeof import('@/lib/typedSignature')>(),
  createTypedSignature: async (_name: string, style: string) => `data:image/png;base64,${style}`,
}));
beforeEach(() => { vi.clearAllMocks(); api.save.mockResolvedValue({ signature: 'saved' }); api.prepare.mockResolvedValue(undefined); });
it('previews and selects templates without signing, then explicitly commits through existing consent preparation', async () => {
  render(<SignatureField showTemplates signatoryName="Synthetic Learner" onChange={api.change} beforeSign={api.prepare} />);
  await userEvent.click(screen.getByRole('button', { name: 'Signature Templates' }));
  expect(await screen.findByRole('img', { name: 'Slanted signature preview' })).toBeInTheDocument();
  await userEvent.click(screen.getByRole('button', { name: /Slanted/ }));
  expect(api.prepare).not.toHaveBeenCalled(); expect(api.change).not.toHaveBeenCalled(); expect(api.save).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole('button', { name: 'Sign with selected template' }));
  await waitFor(() => expect(api.change).toHaveBeenCalledWith('data:image/png;base64,slanted'));
  expect(api.prepare).toHaveBeenCalledTimes(1);
});
it('does not apply a template or save a sample while required answers are missing', async () => {
  render(<SignatureField showTemplates signatoryName="Synthetic Learner" missingBeforeSign={['Title']} onChange={api.change} />);
  await userEvent.click(screen.getByRole('button', { name: 'Signature Templates' }));
  await screen.findByRole('img', { name: 'Classic signature preview' });
  await userEvent.click(screen.getByRole('button', { name: 'Sign with selected template' }));
  expect(await screen.findByText(/Please complete the required answers before signing/)).toBeInTheDocument();
  expect(api.change).not.toHaveBeenCalled(); expect(api.save).not.toHaveBeenCalled();
});
