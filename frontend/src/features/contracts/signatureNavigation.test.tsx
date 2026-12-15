import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ContractFormPage } from './ContractPreviewPage';
import { ExternalSignaturePad } from './ExternalSignaturePad';
import { employerFixture } from './__tests__/employerFixture';
import { ContractAccessError, type ContractDraft } from './types';
const ink = vi.hoisted(() => ({ empty: true, end: () => {} }));
vi.mock('signature_pad', () => ({ default: class {
  addEventListener(_name: string, callback: () => void) { ink.end = callback; }
  removeEventListener() {} on() {} off() {} clear() { ink.empty = true; }
  isEmpty() { return ink.empty; } toData() { return []; } fromData() {}
  toDataURL() { return 'data:image/png;base64,fictional-drawn-mark'; }
} }));
beforeEach(() => {window.history.replaceState(null, '', '/contract-preview'); window.scrollTo = vi.fn(); ink.empty = true;
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({ scale: vi.fn() } as unknown as CanvasRenderingContext2D); });
afterEach(() => vi.restoreAllMocks());

function completeDraft() {
  const api = employerFixture(); const draft = (api as unknown as {draft: ContractDraft}).draft;
  for (const section of draft.legal.formLayout!) for (const field of section.fields)
    if (field.required && field.kind === 'bool' && field.path !== 'functional_skills.opt_in') {
      const [group,key] = field.path.split('.'); (draft.answers[group] ||= {})[key] = true;
    }
  draft.sectionConfirmations = { agreement: true, programme: true };
  draft.answers.declarations.terms_version = draft.legal.version;
  draft.progress = { lastSection: 3, maxReached: 6, correctionDrafts: {} };
  return api;
}
async function open(api: ReturnType<typeof employerFixture>) {
  render(<ContractFormPage live={false} scenario="approved" createApi={() => api} />);
  fireEvent.click(screen.getByRole('button', {name: 'Send verification code'}));
  fireEvent.change(await screen.findByLabelText('Six-digit verification code'), {target: {value: '123456'}});
  fireEvent.click(screen.getByRole('button', {name: /Verify and open draft/}));
  await screen.findByDisplayValue('mina@example.test');
}

describe('employer signature and section navigation', () => {
  it('keeps visible capture and submission locked until their prerequisites are satisfied', () => {
    const submit=vi.fn();
    const view=render(<ExternalSignaturePad signatoryName="Fictional Rep" onCommit={submit} disabled submissionDisabled />);
    expect(screen.getByLabelText('Draw your signature')).toHaveAttribute('aria-disabled','true');
    expect(screen.getByLabelText('Upload signature image')).toBeDisabled();
    act(()=>{ink.empty=false;ink.end();});
    fireEvent.click(screen.getByRole('button',{name:'Sign & Submit Agreement'}));
    expect(submit).not.toHaveBeenCalled();
    view.rerender(<ExternalSignaturePad signatoryName="Fictional Rep" onCommit={submit} submissionDisabled />);
    expect(screen.getByLabelText('Upload signature image')).toBeEnabled();
    expect(screen.getByRole('button',{name:'Sign & Submit Agreement'})).toBeDisabled();
    view.rerender(<ExternalSignaturePad signatoryName="Fictional Rep" onCommit={submit} />);
    expect(screen.getByRole('button',{name:'Sign & Submit Agreement'})).toBeEnabled();
    expect(submit).not.toHaveBeenCalled();
  });
  it('requires ink, clears/redraws and prevents simultaneous signature submissions', async () => {
    let finish!: () => void;
    const submit = vi.fn(() => new Promise<void>(resolve => {finish = resolve;}));
    render(<ExternalSignaturePad signatoryName="Fictional Rep" onCommit={submit} onCancel={() => {}} />);
    const button = screen.getByRole('button', {name: 'Sign & Submit Agreement'});
    expect(button).toBeDisabled();
    act(() => {ink.empty = false; ink.end();});
    expect(button).toBeEnabled();
    fireEvent.click(screen.getByRole('button', {name: 'Clear'})); expect(button).toBeDisabled();
    act(() => {ink.empty = false; ink.end();});
    fireEvent.click(screen.getByRole('button', {name: 'Redraw'})); expect(button).toBeDisabled();
    act(() => {ink.empty = false; ink.end();});
    fireEvent.click(button); fireEvent.click(button);
    expect(submit).toHaveBeenCalledTimes(1); expect(screen.getByRole('button', {name: 'Signing…'})).toBeDisabled();
    await act(async () => finish());
  });

  it('saves dirty answers and next-section progress once, and keeps the current section when saving fails', async () => {
    const api = completeDraft(), save = vi.spyOn(api, 'saveDraft');
    await open(api);
    const previousHeading = document.querySelector('.contract-section-heading h2')!.textContent;
    fireEvent.change(document.querySelector('input[name="line_manager.phone"]')!, {target: {value: '07700 900199'}});
    save.mockRejectedValueOnce(new ContractAccessError('invalid', 'Synthetic save validation failed.'));
    fireEvent.click(screen.getByRole('button', {name: 'Continue'}));
    await screen.findByText('Synthetic save validation failed.');
    expect(document.querySelector('.contract-section-heading h2')).toHaveTextContent(previousHeading!);
    expect((await api.loadDraft()).progress?.lastSection).toBe(3);
    fireEvent.click(screen.getByRole('button', {name: 'Continue'}));
    await waitFor(() => expect(document.querySelector('.contract-step-overline')).toHaveTextContent('SECTION 05'));
    expect(save).toHaveBeenCalledTimes(2);
    expect(save.mock.calls[1][2]).toMatchObject({lastSection:4});
    expect((save.mock.calls[1] as unknown[])[3]).toBe(3);
    expect((await api.loadDraft()).answers.line_manager.phone).toBe('07700 900199');
  });

  it('shows saving feedback immediately and accepts only one Continue while a save is pending', async () => {
    const api=completeDraft(), original=api.saveDraft.bind(api);
    let finish!: () => void;
    const save=vi.spyOn(api,'saveDraft').mockImplementation(async (...args) => {
      await new Promise<void>(resolve => {finish=resolve;}); return original(...args);
    });
    await open(api);
    const button=screen.getByRole('button',{name:'Continue'});
    fireEvent.click(button);fireEvent.click(button);
    await screen.findByRole('button',{name:'Saving…'});
    expect(save).toHaveBeenCalledTimes(1);
    await act(async () => finish());
    await waitFor(() => expect(document.querySelector('.contract-step-overline')).toHaveTextContent('SECTION 05'));
    expect(save).toHaveBeenCalledTimes(1);
  });
});
