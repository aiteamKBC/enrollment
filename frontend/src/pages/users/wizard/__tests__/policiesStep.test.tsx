/**
 * The Policies step: the Kent Business College policies, each opened from
 * storage and acknowledged by the learner — and no IBIS documents.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { AppIcon } from '@/components/feature/AppIcon';
import { POLICY_DOCS_KBC } from '@/mocks/enrolment-console';
import { WIZARD_STEPS, type WizardDraft } from '../../types';
import { missingForStep } from '../validation';
import { LearnerEnrolmentVisualContext } from '@/features/learner-enrolment/enrolmentPresentation';
import { StepErrorsContext } from '../stepErrors.helpers';

const wizard = vi.hoisted(() => ({ acknowledged: {} as Record<string, boolean>, setSection: vi.fn() }));
vi.mock("../WizardContext.helpers", () => ({
  useWizard: () => ({ draft: { policies: { acknowledged: wizard.acknowledged } }, setSection: wizard.setSection }),
}));

import Policies from '../steps/Policies';

const POLICIES_STEP = WIZARD_STEPS.findIndex((s) => s.slug === 'policies');
const missing = (acknowledged: Record<string, boolean>) =>
  missingForStep(POLICIES_STEP, { policies: { acknowledged } } as WizardDraft);

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal('AppIcon', AppIcon);
  wizard.acknowledged = {};
});
afterEach(() => vi.unstubAllGlobals());

describe('Policies step', () => {
  const learner = (show = false) => <LearnerEnrolmentVisualContext.Provider value={true}><StepErrorsContext.Provider value={{ show, missing: show ? missing(wizard.acknowledged) : [] }}><Policies /></StepErrorsContext.Provider></LearnerEnrolmentVisualContext.Provider>;

  it('keeps every learner policy name, order and acknowledgement statement unchanged', () => {
    render(learner());
    expect(screen.getByRole('heading', { name: 'Documents' })).toBeInTheDocument();
    const previews = POLICY_DOCS_KBC.map(doc => screen.getByRole('button', { name: doc.label }));
    expect(previews.map(button => button.textContent)).toEqual(POLICY_DOCS_KBC.map(doc => doc.label));
    expect(screen.getAllByRole('checkbox', { name: 'I have read and understood this document' })).toHaveLength(POLICY_DOCS_KBC.length);
    expect(screen.getAllByRole('checkbox').every(box => !(box as HTMLInputElement).checked)).toBe(true);
    expect(wizard.setSection).not.toHaveBeenCalled();
  });

  it('preserves saved ticks, updates only the selected document, and derives the learner counter from real values', async () => {
    const [first, second, third] = POLICY_DOCS_KBC;
    wizard.acknowledged = { [first.id]: true, [second.id]: true };
    const view = render(learner());
    expect(screen.getByText(`2 of ${POLICY_DOCS_KBC.length} acknowledged`)).toBeInTheDocument();
    expect(screen.getAllByRole('checkbox').filter(box => (box as HTMLInputElement).checked)).toHaveLength(2);
    const row = screen.getByRole('button', { name: third.label }).parentElement!;
    await userEvent.click(within(row).getByRole('checkbox'));
    expect(wizard.setSection).toHaveBeenCalledWith('policies', { acknowledged: { [first.id]: true, [second.id]: true, [third.id]: true } });
    wizard.acknowledged = Object.fromEntries(POLICY_DOCS_KBC.map(doc => [doc.id, true]));
    view.rerender(learner());
    expect(screen.getByText(`${POLICY_DOCS_KBC.length} of ${POLICY_DOCS_KBC.length} acknowledged`)).toBeInTheDocument();
    expect(screen.getAllByRole('checkbox').every(box => (box as HTMLInputElement).checked)).toBe(true);
  });

  it('confirms only the displayed policies in one explicit update and retains historical document acknowledgements', async () => {
    wizard.acknowledged = { [POLICY_DOCS_KBC[0].id]: true, 'previous-document': true, 'other-document': false };
    const view = render(learner(true));
    const button = screen.getByRole('button', { name: 'Read and Confirm All' });
    expect(button).toBeEnabled();
    expect(button).toHaveAttribute('type', 'button');
    expect(wizard.setSection).not.toHaveBeenCalled();

    await userEvent.click(button);

    const expected = { ...wizard.acknowledged, ...Object.fromEntries(POLICY_DOCS_KBC.map(doc => [doc.id, true])) };
    expect(wizard.setSection).toHaveBeenCalledExactlyOnceWith('policies', { acknowledged: expected });
    wizard.acknowledged = expected;
    view.rerender(learner(true));
    expect(screen.getByText('15 of 15 acknowledged')).toBeInTheDocument();
    expect(screen.getAllByRole('checkbox').every(box => (box as HTMLInputElement).checked)).toBe(true);
    expect(screen.queryAllByText('Please acknowledge this document.')).toHaveLength(0);
    expect(button).toBeDisabled();
    expect(missing(expected)).toEqual([]);

    // Bulk confirmation never locks individual choices or bypasses validation.
    await userEvent.click(screen.getAllByRole('checkbox')[0]);
    wizard.acknowledged = wizard.setSection.mock.lastCall![1].acknowledged;
    view.rerender(learner());
    expect(screen.getByText('14 of 15 acknowledged')).toBeInTheDocument();
    expect(button).toBeEnabled();
    expect(missing(wizard.acknowledged)).toEqual(['1 document not acknowledged']);
  });

  it('disables bulk confirmation for a fully acknowledged saved list without writing on mount or click', async () => {
    wizard.acknowledged = Object.fromEntries(POLICY_DOCS_KBC.map(doc => [doc.id, true]));
    render(learner());
    const button = screen.getByRole('button', { name: 'Read and Confirm All' });
    expect(button).toBeDisabled();
    await userEvent.click(button);
    expect(wizard.setSection).not.toHaveBeenCalled();
  });

  it('retains validation highlights only on outstanding learner acknowledgements', () => {
    wizard.acknowledged = { [POLICY_DOCS_KBC[0].id]: true };
    render(learner(true));
    const boxes = screen.getAllByRole('checkbox');
    expect(boxes[0]).not.toHaveAttribute('aria-invalid');
    boxes.slice(1).forEach(box => expect(box).toHaveAttribute('aria-invalid', 'true'));
  });
  it('lists every KBC policy with a preview action', () => {
    render(<Policies />);

    expect(POLICY_DOCS_KBC).toHaveLength(15);
    expect(screen.getByRole('button', { name: 'A1_-_Library_Policy.pdf' })).toBeInTheDocument();
    expect(screen.getAllByRole('checkbox')).toHaveLength(15);
    expect(screen.getByText('0 of 15 acknowledged')).toBeInTheDocument();
  });

  it('previews inline without acknowledging and only downloads on explicit action', async () => {
    vi.stubGlobal('fetch', vi.fn(() => new Promise(() => {})));
    render(<MemoryRouter>{learner()}</MemoryRouter>);
    await userEvent.click(screen.getByRole('button', { name: 'A1_-_Library_Policy.pdf' }));
    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByRole('status')).toHaveTextContent('Loading and rendering PDF');
    expect(within(dialog).queryByTitle('A1_-_Library_Policy.pdf PDF preview')).not.toBeInTheDocument();
    expect(within(dialog).getByRole('link', { name: 'Download PDF' }))
      .toHaveAttribute('href', '/enrolment_api/policy-documents/kbc-policy-library/?download=1');
    expect(wizard.setSection).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Close preview' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'A1_-_Library_Policy.pdf' })).toBeInTheDocument();
  });


  it('no longer shows any IBIS document', () => {
    render(<Policies />);

    expect(screen.queryByText('IBIS')).not.toBeInTheDocument();
    expect(screen.queryByText(/IBIS\.pdf/)).not.toBeInTheDocument();
  });

  it('records a tick against the document’s own id', async () => {
    render(<Policies />);

    const row = screen.getByRole('button', { name: 'A1_-_Library_Policy.pdf' }).parentElement!;
    await userEvent.click(within(row).getByRole('checkbox'));

    expect(wizard.setSection).toHaveBeenCalledWith('policies', { acknowledged: { 'kbc-policy-library': true } });
  });

  it('is complete only once all fifteen are acknowledged', () => {
    const all = Object.fromEntries(POLICY_DOCS_KBC.map((d) => [d.id, true]));
    expect(missing(all)).toEqual([]);
    expect(missing({ ...all, 'kbc-policy-library': false })).toEqual(['1 document not acknowledged']);
  });

  it('does not count a tick given to a document from the previous set', () => {
    const oldSet = Object.fromEntries(Array.from({ length: 11 }, (_, i) => [`kbc-${i}`, true]));
    expect(missing(oldSet)).toEqual(['15 documents not acknowledged']);
  });
});
