import { beforeEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
const mocks = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock('../httpClient', () => ({ contractRequest: mocks.request }));
vi.mock('@/pages/admin/_shared/AdminPage', () => ({ AdminPage: ({ children }: any) => <div data-testid="full-admin-page">{children}</div>, StatusBadge: () => null }));
vi.mock('./ContractBuilderWorkspace', () => ({ ContractBuilderWorkspace: ({ templates, content, onChange, onAction }: any) =>
  <section aria-label="Existing Contract Builder"><p>{content?.title}</p>
    <button onClick={() => onChange({ ...content, title: 'Edited synthetic contract' })}>Edit synthetic contract</button>
    <button onClick={() => onAction('/admin/templates/', { content, revision: templates.draft.revision, baseVersion: templates.draft.baseVersion }, 'Template draft saved.', 'PUT')}>Save synthetic contract</button>
  </section> }));
import ContractAdminPage, { type TemplateOverview } from './ContractAdminPage';

let overview: TemplateOverview;
beforeEach(() => {
  vi.clearAllMocks();
  window.history.replaceState(null, '', '/?contractId=11111111-1111-4111-8111-111111111111');
  overview = { current: null, versions: [], draft: { revision: 1, baseVersion: 'new',
    content: { documentKey: 'contract-of-services', title: 'Saved synthetic contract', legalStatus: 'draft' } } };
  mocks.request.mockImplementation(async (path: string, options?: RequestInit) => {
    if (path !== '/admin/templates/') throw new Error('Unexpected learner/contract-list request');
    if (options?.method === 'PUT') {
      const saved = JSON.parse(String(options.body));
      overview = { ...overview, draft: { ...overview.draft!, revision: 2, content: saved.content } };
      return { revision: 2, baseVersion: 'new', content: saved.content };
    }
    return structuredClone(overview);
  });
});

it('opens the saved contract template without loading learners or wrapping a second Admin page', async () => {
  render(<ContractAdminPage templateOnly />);
  expect(await screen.findByText('Saved synthetic contract')).toBeVisible();
  expect(mocks.request.mock.calls.map(call => call[0])).toEqual(['/admin/templates/']);
  expect(screen.queryByRole('tablist', { name: 'Contract management' })).not.toBeInTheDocument();
  expect(screen.queryByTestId('full-admin-page')).not.toBeInTheDocument();
});

it('uses the existing revision-checked contract save endpoint and reports dirty state', async () => {
  const dirty = vi.fn();
  render(<ContractAdminPage templateOnly onDirtyChange={dirty} />);
  await screen.findByText('Saved synthetic contract');
  fireEvent.click(screen.getByRole('button', { name: 'Edit synthetic contract' }));
  await waitFor(() => expect(dirty).toHaveBeenLastCalledWith(true));
  fireEvent.click(screen.getByRole('button', { name: 'Save synthetic contract' }));
  expect(await screen.findByRole('status')).toHaveTextContent('Template draft saved.');
  await waitFor(() => expect(dirty).toHaveBeenLastCalledWith(false));
  const writes = mocks.request.mock.calls.filter(call => call[1]?.method);
  expect(writes).toHaveLength(1);
  expect(writes[0][0]).toBe('/admin/templates/');
  expect(writes[0][1].method).toBe('PUT');
  expect(JSON.parse(writes[0][1].body)).toMatchObject({ revision: 1, baseVersion: 'new', content: { title: 'Edited synthetic contract' } });
});

it('shows a local error and Retry without creating or publishing a template', async () => {
  mocks.request.mockRejectedValueOnce(new Error('Synthetic template read failure'));
  render(<ContractAdminPage templateOnly />);
  expect(await screen.findByRole('alert')).toHaveTextContent('Synthetic template read failure');
  fireEvent.click(screen.getByRole('button', { name: 'Retry contract template' }));
  expect(await screen.findByText('Saved synthetic contract')).toBeVisible();
  expect(mocks.request.mock.calls.every(call => !call[1]?.method)).toBe(true);
});
