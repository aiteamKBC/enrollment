import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { DraftRevisionHistory } from './DraftRevisionHistory';
import { ContractBuilderWorkspace } from './ContractBuilderWorkspace';
import { ContractAccessError } from '../types';
import originalTerms from '../originalTerms.generated.json';

const mocks = vi.hoisted(() => ({
  request: vi.fn(), pdf: vi.fn(), openPdf: vi.fn(), write: vi.fn(),
}));
vi.mock('../httpClient', () => ({
  contractRequest: mocks.request, contractTemplatePdfPreview: mocks.pdf,
}));

const first = { id: '11111111-1111-1111-1111-111111111111', draftSeriesId: 'series',
  revision: 1, contentHash: 'a'.repeat(64), createdAt: '2026-12-01T11:46:45Z',
  createdBy: 'Original editor', action: 'baseline', active: false };
const second = { ...first, id: '22222222-2222-2222-2222-222222222222',
  revision: 2, createdAt: '2026-12-06T12:00:00Z', createdBy: 'New editor',
  action: 'fork', active: true };
const draft = { revision: 2, baseVersion: 'new', content: { title: 'Contract of Services' },
  snapshotId: second.id, draftSeriesId: 'series', contentHash: second.contentHash,
  historyReady: true };

beforeEach(() => {
  vi.clearAllMocks();
  mocks.request.mockImplementation(async (path: string) => {
    if (path.startsWith('/admin/templates/revisions/compare/')) return {
      left: first, right: second, changedKeys: ['termsParts'],
    };
    if (path === `/admin/templates/revisions/${first.id}/`) return {
      revision: first, content: { title: 'Original draft' },
    };
    return { results: [second, first] };
  });
  mocks.pdf.mockResolvedValue({ url: 'blob:synthetic-preview', pages: 2 });
});

describe('Contract Builder draft history', () => {
  it('retains readable revision history after publication removes the active draft', async () => {
    render(<DraftRevisionHistory draft={null} preview={false} busy={false} dirty={false}
      onWrite={mocks.write} onOpenPdf={mocks.openPdf} />);
    expect(await screen.findByRole('button', { name: /Draft Revision 1/ })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Draft Revision 1/ }));
    expect(await screen.findByRole('dialog', { name: 'Draft Revision 1' })).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Restore as new revision' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('lists immutable revisions, compares them and previews a historical PDF', async () => {
    render(<DraftRevisionHistory draft={draft} preview={false} busy={false} dirty={false}
      onWrite={mocks.write} onOpenPdf={mocks.openPdf} />);
    expect(await screen.findByRole('button', { name: /Draft Revision 1/ })).toBeTruthy();
    expect(screen.getByText('Current working draft')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Compare revisions' }));
    expect(await screen.findByText(/Changed: termsParts/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Draft Revision 1/ }));
    expect(await screen.findByRole('dialog', { name: 'Draft Revision 1' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Preview historical PDF' }));
    await waitFor(() => expect(mocks.openPdf).toHaveBeenCalledWith(
      'blob:synthetic-preview', 'Draft revision 1 preview'));
    expect(mocks.write).not.toHaveBeenCalled();
  });

  it('keeps restore disabled while current edits are unsaved', async () => {
    render(<DraftRevisionHistory draft={draft} preview={false} busy={false} dirty
      onWrite={mocks.write} onOpenPdf={mocks.openPdf} />);
    fireEvent.click(await screen.findByRole('button', { name: /Draft Revision 1/ }));
    expect((await screen.findByRole('button', { name: 'Restore as new revision' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('keeps unsaved edits available after a stale save', async () => {
    const local = { ...originalTerms, termsVersion: 'LOCAL-UNSAVED' };
    const remote = { ...originalTerms, termsVersion: 'REMOTE-SAVED' };
    mocks.request.mockImplementation(async (path: string) => path === '/admin/templates/'
      ? { draft: { ...draft, content: remote, revision: 3 } }
      : path.includes('placeholders') ? { keys: [] } : { results: [second, first] });
    const action = vi.fn().mockRejectedValue(new ContractAccessError('revision_conflict', 'Reload before saving.'));
    const change = vi.fn();
    render(<ContractBuilderWorkspace templates={{ draft: { ...draft, content: originalTerms },
      current: null, versions: [] }} content={local} onChange={change} preview={false}
      onAction={action} onReload={vi.fn()} onOpenPdf={mocks.openPdf} />);
    fireEvent.click(screen.getByRole('button', { name: 'Save Draft' }));
    expect(await screen.findByText('A newer draft was saved elsewhere.')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Compare my edits with latest' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Compare my edits with latest' }));
    expect(screen.getByText('My unsaved edits')).toBeTruthy();
    expect(screen.getByText('Latest saved Draft Revision 3')).toBeTruthy();
    expect(change).not.toHaveBeenCalled();
  });
});
