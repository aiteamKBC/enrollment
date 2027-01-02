import { beforeEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
const mocks = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock('../httpClient', () => ({ contractRequest: mocks.request }));
vi.mock('@/pages/admin/_shared/AdminPage', () => ({ AdminPage: ({ children }: any) => <div data-testid="full-admin-page">{children}</div>, StatusBadge: () => null }));
vi.mock('./ContractBuilderWorkspace', () => ({ ContractBuilderWorkspace: ({ templates, content, onChange, onAction }: any) =>
  <section aria-label="Existing Contract Builder"><p>{content?.title}</p>
    <button onClick={() => onChange({ ...content, title: 'Edited synthetic contract' })}>Edit synthetic contract</button>
    <button onClick={() => onAction('/admin/templates/', { content, revision: templates.draft.revision, baseVersion: templates.draft.baseVersion }, 'Template draft saved.', 'PUT')}>Save synthetic contract</button>
    {templates.draft && <button onClick={() => onAction('/admin/templates/', { revision: templates.draft.revision }, 'Template draft discarded.', 'DELETE')}>Discard synthetic contract</button>}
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
    if (options?.method === 'DELETE') {
      overview = { ...overview, draft: null };
      return { discarded: true };
    }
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
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
  expect(await screen.findByText('Saved synthetic contract')).toBeVisible();
  expect(mocks.request.mock.calls.every(call => !call[1]?.method)).toBe(true);
});

it('clears the draft editor and dirty state after a successful discard', async () => {
  const dirty = vi.fn();
  render(<ContractAdminPage templateOnly onDirtyChange={dirty} />);
  await screen.findByText('Saved synthetic contract');
  fireEvent.click(screen.getByRole('button', { name: 'Edit synthetic contract' }));
  await waitFor(() => expect(dirty).toHaveBeenLastCalledWith(true));
  fireEvent.click(screen.getByRole('button', { name: 'Discard synthetic contract' }));
  expect(await screen.findByRole('status')).toHaveTextContent('Template draft discarded.');
  await waitFor(() => expect(dirty).toHaveBeenLastCalledWith(false));
  expect(screen.queryByText('Edited synthetic contract')).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Discard synthetic contract' })).not.toBeInTheDocument();
});

it('updates only the contract results while a search is pending', async () => {
  window.history.replaceState(null, '', '/users/contracts');
  let completeSearch: (result: { results: [] }) => void = () => {};
  const pending = new Promise<{ results: [] }>(resolve => { completeSearch = resolve; });
  mocks.request.mockImplementation(async (path: string) => {
    if (path === '/admin/templates/') return overview;
    if (path.includes('q=Example')) return pending;
    if (path.startsWith('/admin/?')) return { results: [] };
    throw new Error(`Unexpected request: ${path}`);
  });
  render(<MemoryRouter><ContractAdminPage /></MemoryRouter>);
  await screen.findByText('No contracts match the search.');
  const input = screen.getByRole('textbox', { name: 'Search contracts' });
  input.focus();
  fireEvent.change(input, { target: { value: 'Example' } });
  await screen.findByText('Loading contracts…');
  expect(input).toHaveFocus();
  expect(screen.getByRole('button', { name: 'Create draft' })).toBeVisible();
  expect(mocks.request.mock.calls.filter(([path]) => path === '/admin/templates/')).toHaveLength(1);
  completeSearch({ results: [] });
  await screen.findByText('No contracts match the search.');
});

it('opens a selected contract when its document list fails and retries on the next click', async () => {
  window.history.replaceState(null, '', '/users/contracts');
  const row = {
    id: '11111111-1111-4111-8111-111111111111', status: 'awaiting_provider_signature', revision: 1,
    learner: { id: 1, name: 'Test Learner' }, organisation: { id: 1, name: 'Test Organisation' },
    programmeRef: 'Test Programme', updatedAt: '2026-12-26T00:00:00Z',
  };
  const detailPath = `/admin/${row.id}/`;
  const documentsPath = `${detailPath}documents/`;
  let documentsAvailable = false;
  mocks.request.mockImplementation(async (path: string) => {
    if (path.startsWith('/admin/?')) return { results: [row] };
    if (path === '/admin/templates/') return overview;
    if (path === detailPath) return { ...row, programme: { ref: row.programmeRef }, corrections: [], invitations: [], outstanding: [], audit: [] };
    if (path === documentsPath) {
      if (!documentsAvailable) throw new TypeError('Failed to fetch');
      return { documents: [{ kind: 'employer', issueId: 'issue-id', current: true }] };
    }
    throw new Error(`Unexpected request: ${path}`);
  });

  render(<MemoryRouter><ContractAdminPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole('button', { name: 'Versions (1) for Test Learner' }));
  expect(mocks.request.mock.calls.some(([path]) => path === documentsPath)).toBe(false);
  fireEvent.click(screen.getByRole('button', { name: /Version 1/ }));

  expect(await screen.findByRole('heading', { name: 'Contract Overview' })).toBeVisible();
  expect(await screen.findByRole('alert')).toHaveTextContent('Could not load contract documents. Failed to fetch');
  expect(mocks.request.mock.calls.map(([path]) => path)).toEqual(expect.arrayContaining([
    '/admin/?page=1&pageSize=20&groupByLearner=true', '/admin/templates/', detailPath, documentsPath,
  ]));

  documentsAvailable = true;
  fireEvent.click(screen.getByRole('button', { name: /Version 1/ }));

  expect(await screen.findByText('Employer Signed Copy')).toBeVisible();
  expect(screen.getByRole('link', { name: 'Download' })).toHaveAttribute('download');
  expect(screen.queryByRole('button', { name: 'Preview' })).toBeNull();
  expect(screen.queryByRole('alert')).toBeNull();
});

it('opens draft creation next to Refresh and lets staff retry a failed submission in the dialog', async () => {
  window.history.replaceState(null, '', '/users/contracts');
  const learner = { id: 42, name: 'Test Learner', reference: 'ABC42', organisation: 'Test Employer', programme: 'Test Programme' };
  const template = { id: 'approved-template', number: 1, termsVersion: '1', publishedAt: '2026-12-26T00:00:00Z' };
  const created = {
    id: '11111111-1111-4111-8111-111111111111', status: 'draft', revision: 1,
    learner: { id: learner.id, name: learner.name }, organisation: { id: 1, name: learner.organisation },
    programme: { ref: learner.programme }, corrections: [], invitations: [], outstanding: [], audit: [],
  };
  let failCreate = true;
  mocks.request.mockImplementation(async (path: string, options?: RequestInit) => {
    if (path.startsWith('/admin/?')) return { results: [] };
    if (path === '/admin/templates/') return { ...overview, current: template };
    if (path === '/admin/learners/?q=ABC42') return { results: [learner] };
    if (path === `/admin/learners/${learner.id}/`) return { ...learner, ready: true, reason: null };
    if (path === `/admin/${created.id}/documents/`) return { documents: [] };
    if (path === `/admin/${created.id}/`) return created;
    if (path === '/admin/' && options?.method === 'POST') {
      if (failCreate) throw new Error('Draft creation is temporarily unavailable.');
      return created;
    }
    throw new Error(`Unexpected request: ${path}`);
  });

  render(<MemoryRouter><ContractAdminPage /></MemoryRouter>);
  const trigger = await screen.findByRole('button', { name: 'Create draft' });
  expect(trigger.parentElement).toContainElement(screen.getByRole('button', { name: 'Refresh' }));
  expect(screen.queryByRole('searchbox', { name: 'Search learner for new contract' })).toBeNull();
  trigger.focus();
  fireEvent.click(trigger);
  const dialog = within(screen.getByRole('dialog', { name: 'Create a draft contract' }));
  expect(dialog.getByRole('button', { name: 'Create draft' })).toBeDisabled();
  const search = dialog.getByRole('searchbox', { name: 'Search learner for new contract' });
  expect(search).toHaveFocus();
  fireEvent.change(search, { target: { value: learner.reference } });
  fireEvent.click(await dialog.findByRole('button', { name: /Test Learner/ }));
  expect(await dialog.findByText(learner.programme)).toBeVisible();

  fireEvent.click(dialog.getByRole('button', { name: 'Create draft' }));
  expect(await dialog.findByRole('alert')).toHaveTextContent('Draft creation is temporarily unavailable.');
  failCreate = false;
  fireEvent.click(dialog.getByRole('button', { name: 'Create draft' }));

  expect(await screen.findByRole('heading', { name: 'Contract Overview' })).toBeVisible();
  await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Create a draft contract' })).toBeNull());
  expect(screen.getByText('Draft created from linked learner and organisation records.')).toBeVisible();
  const posts = mocks.request.mock.calls.filter(([path, options]) => path === '/admin/' && options?.method === 'POST');
  expect(posts.map(([, options]) => JSON.parse(options.body))).toEqual([
    { learnerId: learner.id, templateVersionId: template.id },
    { learnerId: learner.id, templateVersionId: template.id },
  ]);
});

it('starts a linked amendment from the signed contract after staff confirm a reason', async () => {
  const originalId = '11111111-1111-4111-8111-111111111111';
  const amendmentId = '22222222-2222-4222-8222-222222222222';
  const detail = {
    id: originalId, status: 'completed', revision: 7,
    learner: { id: 42, name: 'Test Learner' }, organisation: { id: 1, name: 'Test Employer' },
    programme: { ref: 'Test Programme' }, corrections: [], invitations: [], outstanding: [], audit: [],
  };
  const amendmentPath = `/admin/${originalId}/amendment/`;
  let failAmendment = true;
  mocks.request.mockImplementation(async (path: string) => {
    if (path.startsWith('/admin/?')) return { results: [] };
    if (path === '/admin/templates/') return overview;
    if (path.endsWith('/documents/')) return { documents: [] };
    if (path === `/admin/${originalId}/`) return detail;
    if (path === `/admin/${amendmentId}/`) return { ...detail, id: amendmentId, status: 'draft', revision: 1 };
    if (path === amendmentPath) {
      if (failAmendment) throw new Error('Could not prepare the amendment.');
      return { originalContractId: originalId, amendmentContractId: amendmentId };
    }
    throw new Error(`Unexpected request: ${path}`);
  });

  render(<MemoryRouter><ContractAdminPage /></MemoryRouter>);
  const trigger = await screen.findByRole('button', { name: 'Amend signed contract' });
  expect(screen.queryByLabelText('Amendment reason')).toBeNull();
  fireEvent.click(trigger);
  const dialog = within(screen.getByRole('dialog', { name: 'Amend signed contract' }));
  const submit = dialog.getByRole('button', { name: 'Start amendment' });
  expect(submit).toBeDisabled();
  fireEvent.change(dialog.getByLabelText('Amendment reason'), { target: { value: '  Update the programme dates.  ' } });
  fireEvent.click(submit);

  expect(await dialog.findByRole('alert')).toHaveTextContent('Could not prepare the amendment.');
  failAmendment = false;
  fireEvent.click(submit);

  expect(await screen.findByText('Amendment draft created.')).toBeVisible();
  await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Amend signed contract' })).toBeNull());
  await waitFor(() => expect(mocks.request).toHaveBeenCalledWith(`/admin/${amendmentId}/`, expect.anything()));
  const writes = mocks.request.mock.calls.filter(([, options]) => options?.method === 'POST');
  expect(writes).toEqual(Array(2).fill([amendmentPath, {
    method: 'POST', body: JSON.stringify({ note: 'Update the programme dates.' }),
  }]));
});
