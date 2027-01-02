import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ContractBuilderWorkspace } from './ContractBuilderWorkspace';
import { LegalReviewSummary } from './LegalReviewSummary';
import type { TemplateOverview } from './ContractAdminPage';
import { ContractAccessError } from '../types';

const { request } = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock('../httpClient', () => ({ contractRequest: request }));

const content = { schemaVersion: 1, title: 'Contract of Services', termsVersion: 'FICTIONAL-REVIEW',
  termsParts: [1, 2, 3, 4, 5].map(number => ({ number, heading: `Part ${number}`, body: `Fictional original text ${number}` })),
  completeParts: [1, 2, 3, 4], missingClauses: ['Fictional complete text; legal review pending'],
  builderSections: [], contractDeclarations: ['authority', 'employer', 'terms'].map(key => ({ key, text: `Fictional ${key}`, required: true })),
  signatureRequirements: { employerRepresentative: true, provider: true } };
const findings = [{ id: 'source-note', title: 'Fictional source finding', detail: 'Retain the original observation.', state: 'pending_review' as const }];
const overview: TemplateOverview = { current: null, versions: [], draft: { revision: 5, baseVersion: 'new', content,
  historyReady: true, contentHash: 'a'.repeat(64), legalReview: { contractualHash: 'b'.repeat(64), findings,
    blockingNotices: [], completeText: true, unreviewedParts: [5], canAcceptUnchanged: true } } };
let onAction = vi.fn<(path: string, payload: unknown, success: string, method?: string) => Promise<void>>();
const props = () => ({ templates: structuredClone(overview), content: structuredClone(content), onChange: vi.fn(),
  preview: false, onAction, onReload: vi.fn().mockResolvedValue(undefined) });
const open = () => { fireEvent.click(screen.getByRole('button', { name: /^Review & Publish$/ }));
  return screen.getByRole('dialog', { name: 'Legal publication approval' }); };

beforeEach(() => { request.mockReset(); request.mockResolvedValue({ keys: [] }); onAction = vi.fn<(path: string, payload: unknown, success: string, method?: string) => Promise<void>>().mockResolvedValue(undefined); });

describe('authorised acceptance in the existing publication modal', () => {
  it('uses one explicit confirmation with only Cancel and Confirm & Publish', async () => {
    render(<ContractBuilderWorkspace {...props()} />);
    const modal = open();
    fireEvent.click(within(modal).getByText('Documented review findings (1)'));
    expect(within(modal).getByText('Retain the original observation.')).toBeVisible();
    const approve = within(modal).getByRole('button', { name: 'Confirm & Publish' });
    expect(within(modal).getAllByRole('button', { name: /^(Cancel|Confirm & Publish)$/ }).map(button => button.textContent)).toEqual(['Cancel', 'Confirm & Publish']);
    expect(within(modal).queryByRole('checkbox')).not.toBeInTheDocument();
    expect(within(modal).queryByRole('textbox')).not.toBeInTheDocument();
    expect(modal.textContent).not.toContain('a'.repeat(64));
    expect(modal.textContent).not.toContain('SHA-256');
    expect(modal.textContent).toContain('accepts the documented findings unchanged');
    expect(within(modal).queryByRole('alert')).not.toBeInTheDocument();
    expect(approve).toBeEnabled();
    expect(onAction).not.toHaveBeenCalled();
    fireEvent.click(approve); fireEvent.click(approve);
    await waitFor(() => expect(onAction).toHaveBeenCalledTimes(1));
    expect(onAction).toHaveBeenCalledWith('/admin/templates/publish/', {
      revision: 5, contentHash: 'a'.repeat(64), publicationConfirmed: true,
    }, 'New immutable template version published.', 'POST');
    expect(content.completeParts).toEqual([1, 2, 3, 4]);
    expect(content.missingClauses).toHaveLength(1);
  });

  it('does not publish on opening or cancelling the confirmation', () => {
    render(<ContractBuilderWorkspace {...props()} />);
    const modal = open();
    fireEvent.click(within(modal).getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog', { name: 'Legal publication approval' })).not.toBeInTheDocument();
    expect(onAction).not.toHaveBeenCalled();
  });

  it('never offers acceptance for real missing clauses or trusts client-side wording edits', () => {
    const values = props();
    values.templates.draft!.legalReview = { ...values.templates.draft!.legalReview!,
      canAcceptUnchanged: false, blockingNotices: ['Clause 18 is missing'] };
    render(<ContractBuilderWorkspace {...values} />);
    const modal = open();
    expect(within(modal).getByRole('button', { name: 'Confirm & Publish' })).toBeDisabled();
    expect(within(modal).getByRole('alert').textContent).toContain('Clause 18 is missing');
    expect(onAction).not.toHaveBeenCalled();
  });

  it('requires a fresh confirmation when the saved revision changes and blocks unsaved changes', () => {
    const values = props(); const view = render(<ContractBuilderWorkspace {...values} />); open();
    const changed = { ...values, templates: { ...values.templates, draft: { ...values.templates.draft!, revision: 6, contentHash: 'c'.repeat(64) } } };
    view.rerender(<ContractBuilderWorkspace {...changed} />);
    expect(screen.queryByRole('dialog', { name: 'Legal publication approval' })).not.toBeInTheDocument();
    const modal = open();
    view.rerender(<ContractBuilderWorkspace {...changed} content={{ ...values.content, termsVersion: 'UNSAVED' }} />);
    expect(within(modal).getByRole('button', { name: 'Confirm & Publish' })).toBeDisabled();
    expect(within(modal).getByRole('alert').textContent).toContain('Save your draft changes');
    expect(onAction).not.toHaveBeenCalled();
  });

  it('explains genuine missing content and declarations without claiming findings were corrected', () => {
    const values = props();
    values.content.termsParts[4].body = '';
    values.templates.draft!.content = structuredClone(values.content);
    const view = render(<ContractBuilderWorkspace {...values} />); const modal = open();
    expect(within(modal).getByRole('alert').textContent).toContain('Complete all five Terms & Conditions parts');
    expect(within(modal).getByRole('button', { name: 'Confirm & Publish' })).toBeDisabled();
    const incomplete = props(); incomplete.content.contractDeclarations = [];
    incomplete.templates.draft!.content = structuredClone(incomplete.content);
    view.rerender(<ContractBuilderWorkspace {...incomplete} />);
    expect(within(modal).getByRole('alert').textContent).toContain('required contract declarations');
  });

  it('retains the confirmation and shows a backend publication blocker safely', async () => {
    onAction.mockRejectedValue(new Error('Contract Builder editing is temporarily paused.'));
    render(<ContractBuilderWorkspace {...props()} />); const modal = open();
    fireEvent.click(within(modal).getByRole('button', { name: 'Confirm & Publish' }));
    await waitFor(() => expect(within(modal).getByRole('alert').textContent).toContain('editing is temporarily paused'));
    expect(onAction).toHaveBeenCalledTimes(1);
    expect(within(modal).getByRole('button', { name: 'Cancel' })).toBeEnabled();
  });

  it('also confirms ordinary complete contracts without claiming findings exist', async () => {
    const values = props(); values.content.completeParts = [1, 2, 3, 4, 5]; values.content.missingClauses = [];
    values.templates.draft!.content = structuredClone(values.content); values.templates.draft!.legalReview = undefined;
    render(<ContractBuilderWorkspace {...values} />); const modal = open();
    expect(modal.textContent).not.toContain('accepts the documented findings');
    fireEvent.click(within(modal).getByRole('button', { name: 'Confirm & Publish' }));
    await waitFor(() => expect(onAction).toHaveBeenCalledTimes(1));
    expect(onAction.mock.calls[0][1]).toEqual({ revision: 5, contentHash: 'a'.repeat(64), publicationConfirmed: true });
  });

  it('keeps pending, accepted unchanged and corrected labels distinct', () => {
    render(<LegalReviewSummary findings={[
      findings[0], { ...findings[0], id: 'accepted', state: 'accepted_unchanged' },
      { ...findings[0], id: 'corrected', state: 'corrected' },
    ]} />);
    const list = screen.getByRole('list');
    expect(list.textContent).toContain('Pending review');
    expect(list.textContent).toContain('Accepted unchanged');
    expect(list.textContent).toContain('Corrected');
  });
});


describe('saved versions in the editor', () => {
  const current = { id: 'version-2', number: 2, termsVersion: 'V2', publishedAt: '2026-12-14T00:00:00Z' };
  const archived = { id: 'version-1', number: 1, termsVersion: 'V1', publishedAt: '2026-12-01T00:00:00Z' };
  const versions = [{ ...current, superseded: false }, { ...archived, superseded: true }];

  it('opens the selected version in the centre and starts a draft from that exact version', async () => {
    const values = props();
    request.mockResolvedValue({ content: { ...content, termsVersion: 'V1',
      builderSections: [{ key: 'parties', heading: 'Additional parties wording', clauses: [{ id: 'a', body: 'Saved wording from version one.' }] }] } });
    const view = render(<ContractBuilderWorkspace {...values} templates={{ current, versions, draft: null }} content={null} />);
    expect(request).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Edit published template' })).toBeEnabled();
    fireEvent.click(screen.getByRole('button', { name: 'Show archived versions' }));
    fireEvent.click(screen.getByRole('button', { name: /Archived Version 1/ }));
    expect(await screen.findByRole('heading', { name: 'Archived Version 1' })).toBeVisible();
    fireEvent.click(screen.getByText('Agreement wording & signatures', { selector: 'summary' }));
    fireEvent.click(screen.getByText('Additional parties wording'));
    expect(screen.getByText('Saved wording from version one.')).toBeVisible();
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Save Draft' })).toBeNull();
    expect(screen.queryByRole('button', { name: /Compare|Preview/ })).toBeNull();
    expect(request.mock.calls.map(([path]) => path)).toEqual(['/admin/templates/versions/version-1/']);
    fireEvent.click(screen.getByRole('button', { name: 'Create draft from this version' }));
    await waitFor(() => expect(onAction).toHaveBeenCalledWith('/admin/templates/versions/version-1/draft/', {}, 'Template draft created.', 'POST'));
    view.rerender(<ContractBuilderWorkspace {...values} templates={{ current, versions, draft: overview.draft }} />);
    expect(await screen.findByRole('heading', { name: 'Working draft' })).toBeVisible();
    expect(screen.queryByText('Draft revision history')).not.toBeInTheDocument();
  });

  it('keeps unsaved working edits when inspecting the published version', async () => {
    const values = props();
    request.mockResolvedValue({ content });
    render(<ContractBuilderWorkspace {...values} templates={{ ...values.templates, current, versions }}
      content={{ ...content, termsVersion: 'LOCAL-UNSAVED' }} />);
    fireEvent.click(screen.getByRole('button', { name: /Published Version 2/ }));
    expect(await screen.findByText(/Read only/)).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Create draft from this version' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Open working draft' }));
    expect(screen.getByRole('button', { name: 'Save Draft' })).toBeEnabled();
    expect(values.onChange).not.toHaveBeenCalled();
  });
});

it('discards the exact working draft only after confirmation, even with unsaved edits', async () => {
  const values = props();
  values.templates.draft!.snapshotId = 'saved-snapshot';
  render(<ContractBuilderWorkspace {...values} content={{ ...values.content, termsVersion: 'UNSAVED' }} />);
  const trigger = screen.getByRole('button', { name: 'Discard draft' });
  fireEvent.click(trigger);
  const dialog = screen.getByRole('dialog', { name: 'Discard template draft' });
  fireEvent.click(within(dialog).getByRole('button', { name: 'Keep draft' }));
  expect(onAction).not.toHaveBeenCalled();
  fireEvent.click(trigger);
  fireEvent.click(within(screen.getByRole('dialog', { name: 'Discard template draft' })).getByRole('button', { name: 'Discard draft' }));
  await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Discard template draft' })).toBeNull());
  expect(onAction).toHaveBeenCalledExactlyOnceWith('/admin/templates/', {
    revision: 5, snapshotId: 'saved-snapshot', contentHash: 'a'.repeat(64),
  }, 'Template draft discarded.', 'DELETE');
});

it('keeps local edits after a stale save until the user confirms a reload', async () => {
  vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
  const values = props();
  const remote = { ...values.templates.draft!, content: { ...content, termsVersion: 'REMOTE-SAVED' }, revision: 6 };
  values.onAction.mockRejectedValue(new ContractAccessError('revision_conflict', 'Reload before saving.'));
  values.onReload.mockResolvedValue({ ...values.templates, draft: remote });
  render(<ContractBuilderWorkspace {...values} content={{ ...values.content, termsVersion: 'LOCAL-UNSAVED' }} />);
  fireEvent.click(screen.getByRole('button', { name: 'Save Draft' }));
  expect(await screen.findByText(/A newer draft was saved elsewhere/)).toBeVisible();
  const load = screen.getByRole('button', { name: 'Load latest draft' });
  fireEvent.click(load);
  expect(values.onReload).not.toHaveBeenCalled();
  expect(values.onChange).not.toHaveBeenCalled();
  fireEvent.click(load);
  await waitFor(() => expect(values.onChange).toHaveBeenCalledWith(remote.content));
});
