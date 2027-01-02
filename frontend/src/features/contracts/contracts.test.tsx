import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import ContractPreviewPage from './ContractFixturePage';
import { ContractFormPage } from './ContractPreviewPage';
import { FixtureContractApi } from './fixtureApi';
import { defaultFormLayout } from './formLayout';
import { definitions, fieldsForStep, isReadOnlyField, programmeDisplayValue, validationForStep } from './fields';
import { ContractAccessError } from './types';

describe('contract field catalogue and fixture service', () => {
  it('keeps document metadata and unspecified consent out of the wizard', () => {
    const listed = Array.from({ length: 5 }, (_, index) => fieldsForStep(index)).flat();
    expect(listed).toHaveLength(40); // The nine successor fields stay out of the v1 form.
    expect(new Set(listed.map(field => `${field.section}.${field.key}`)).size).toBe(listed.length);
    expect(listed.some(field => field.key === 'terms_version' || field.key === 'data_processing_consent')).toBe(false);
    expect(isReadOnlyField(definitions.find(field => field.section === 'programme' && field.key === 'title')!)).toBe(true);
  });

  it('enforces OTP, expires sessions, then resumes the same saved revision', async () => {
    const api = new FixtureContractApi('approved');
    await api.requestOtp('preview-invitation', 'preview-token');
    await expect(api.verifyOtp('preview-invitation', 'preview-token', '000000')).rejects.toBeInstanceOf(ContractAccessError);
    await api.verifyOtp('preview-invitation', 'preview-token', '123456');
    await expect(api.requestOtp('preview-invitation', 'preview-token')).rejects.toMatchObject({ code: 'consumed' });
    const first = await api.loadDraft();
    const saved = await api.saveDraft({ organisation: { agreement_type: 'fixed' }, line_manager: { phone: '07000 000099' } }, first.revision);
    expect(saved.revision).toBe(2);
    await expect(api.saveDraft({}, first.revision)).rejects.toMatchObject({ code: 'revision_conflict' });
    api.expireSession();
    await expect(api.loadDraft()).rejects.toMatchObject({ code: 'session_expired' });
    await api.requestResumeOtp('preview-invitation');
    await api.verifyResumeOtp('preview-invitation', '123456');
    const resumed = await api.loadDraft();
    expect(resumed.revision).toBe(2);
    expect(resumed.answers.line_manager.phone).toBe('07000 000099');
  });

  it('accepts employer edits and keeps empty learner fields locked', async () => {
    const api = new FixtureContractApi('missing');
    await api.requestOtp('preview-invitation', 'preview-token');
    await api.verifyOtp('preview-invitation', 'preview-token', '123456');
    const draft = await api.loadDraft();
    await expect(api.saveDraft({ learner: { phone: '07000 000123' } }, draft.revision)).rejects.toBeInstanceOf(ContractAccessError);
    const saved = await api.saveDraft({ organisation: { name: 'Changed Ltd' } }, draft.revision);
    expect(saved.answers.organisation.name).toBe('Changed Ltd');
  });

  it('validates required fields, self nomination and legal approval', async () => {
    const api = new FixtureContractApi();
    await api.requestOtp('preview-invitation', 'preview-token');
    await api.verifyOtp('preview-invitation', 'preview-token', '123456');
    const draft = await api.loadDraft();
    expect(validationForStep(0, draft.answers, draft.sectionConfirmations, false)).toContain('Confirm the displayed employer information');
    expect(validationForStep(4, draft.answers, draft.sectionConfirmations, false)).toContain('Approved full Terms and Conditions are not available');
    draft.answers.line_manager.same_as_representative = true;
    draft.answers.line_manager.confirmed = true;
    expect(validationForStep(3, draft.answers, draft.sectionConfirmations, false).some(value => value.includes('First name'))).toBe(false);
    draft.answers.representative.email = draft.answers.learner.email;
    expect(validationForStep(3, draft.answers, draft.sectionConfirmations, false)).toContain('The learner cannot be their own Line Manager');
  });

  it('allows missing organisation answers in the employer draft and updates populated organisation fields', async () => {
    const api = new FixtureContractApi('missing-organisation');
    await api.requestOtp('preview-invitation', 'preview-token');
    await api.verifyOtp('preview-invitation', 'preview-token', '123456');
    const draft = await api.loadDraft();
    for (const key of ['size', 'levy_status']) {
      const field = definitions.find(item => item.section === 'organisation' && item.key === key)!;
      expect(isReadOnlyField(field, draft.fields[`organisation.${key}`])).toBe(false);
      expect(field.required).toBe(true);
    }
    const saved = await api.saveDraft({ organisation: { size: 12, levy_status: 'Non Levy' } }, draft.revision);
    expect((await api.loadDraft()).answers.organisation).toMatchObject({ size: 12, levy_status: 'Non Levy' });
    expect(saved.answers.funding.option).toBe(draft.answers.funding.option);
    expect((await api.saveDraft({ organisation: { name: 'Changed Ltd' } }, saved.revision)).answers.organisation.name).toBe('Changed Ltd');
  });

  it('formats programme dates and cost while preserving the full saved dates', async () => {
    const api = new FixtureContractApi('approved');
    await api.requestOtp('preview-invitation', 'preview-token');
    await api.verifyOtp('preview-invitation', 'preview-token', '123456');
    const draft = await api.loadDraft();
    expect(programmeDisplayValue('programme.planned_start_date', draft.answers.programme.planned_start_date)).toBe('February 2027');
    expect(programmeDisplayValue('programme.planned_end_date', draft.answers.programme.planned_end_date)).toBe('June 2028');
    expect(programmeDisplayValue('programme.total_cost', draft.answers.programme.total_cost)).toBe('£6,000.00');
    const saved = await api.saveDraft({ funding: { option: 'levy_transfer' } }, draft.revision);
    expect(saved.answers.funding.option).toBe('levy_transfer');
    expect(saved.answers.programme.planned_start_date).toBe('2027-02-01');
    api.expireSession();
    await api.requestResumeOtp('preview-invitation');
    await api.verifyResumeOtp('preview-invitation', '123456');
    expect((await api.loadDraft()).answers.funding.option).toBe('levy_transfer');
  });

  it.each(['invalid', 'expired', 'revoked'] as const)('rejects %s invitation links', async scenario => {
    const api = new FixtureContractApi(scenario);
    await expect(api.requestOtp('preview-invitation', 'preview-token')).rejects.toMatchObject({ code: scenario });
  });
});

describe('contract wizard preview', () => {
  vi.stubGlobal('scrollTo', vi.fn());
  afterEach(() => vi.restoreAllMocks());
  it('opens the live contract from its link without showing a verification-code screen', async () => {
    const api = new FixtureContractApi('approved');
    const openLink = vi.spyOn(api, 'openLink');
    window.history.replaceState(null, '', '/contract-invitation/preview-invitation#t=preview-token');
    render(<ContractFormPage live scenario="approved" createApi={() => api} />);
    await screen.findByDisplayValue('Example Engineering Ltd');
    expect(openLink).toHaveBeenCalledWith('preview-invitation', 'preview-token');
    expect(screen.queryByLabelText('Six-digit verification code')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Send verification code/i })).not.toBeInTheDocument();
    expect(window.location.hash).toBe('');
  });
  it('recovers an expired browser session by reopening the private link in the same tab', async () => {
    const api = new FixtureContractApi('approved');
    await api.openLink('preview-invitation', 'preview-token');
    api.expireSession();
    window.history.replaceState(null, '', '/contract-invitation/preview-invitation');
    render(<ContractFormPage live scenario="approved" createApi={() => api} />);

    expect(await screen.findByRole('alert')).toHaveTextContent('Open the same link from your invitation email to continue.');
    expect(screen.getByRole('heading', { name: 'Reopen your invitation' })).toBeVisible();
    expect(screen.queryByRole('button', { name: /code-verified invitation|verification code/i })).not.toBeInTheDocument();

    window.history.replaceState(null, '', '/contract-invitation/preview-invitation#t=preview-token');
    fireEvent(window, new HashChangeEvent('hashchange'));
    expect(await screen.findByDisplayValue('Example Engineering Ltd')).toBeVisible();
    expect(window.location.hash).toBe('');

    api.expireSession();
    fireEvent.click(screen.getByLabelText(/I confirm the displayed/i));
    fireEvent.click(screen.getByRole('button', { name: /^Continue/i }));
    expect(await screen.findByRole('heading', { name: 'Your session has ended' })).toBeVisible();
    expect(screen.getByRole('alert')).toHaveTextContent('Any changes you saved will still be there.');
  });
  async function openPreview() {
    window.history.replaceState(null, '', '/contract-preview');
    render(<ContractPreviewPage />);
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByDisplayValue('Example Engineering Ltd');
  }
  async function reachSection(target: number) {
    const headings = ['Learner details', 'Programme & Funding', 'Line Manager & preferences', 'Declarations & terms'];
    for (const heading of headings.slice(0, target)) {
      if (heading === 'Declarations & terms') {
        fireEvent.click(screen.getByLabelText(/I confirm this Line Manager nomination/));
      }
      if (heading !== 'Declarations & terms') {
        fireEvent.click(screen.getByLabelText(/I confirm the displayed/i));
      }
      fireEvent.click(screen.getByRole('button', { name: /^Continue/i }));
      await screen.findByRole('heading', { name: heading });
    }
  }
  it('saves when leaving a checkpoint and keeps edits made while the save is pending', async () => {
    const layout = structuredClone(defaultFormLayout);
    const key = 'a'.repeat(32);
    const notesKey = 'b'.repeat(32);
    layout[2].fields.push({ path: `custom.${key}`, label: 'Fictional training rhythm',
      description: 'For this fictional contract only.', kind: 'text', required: false,
      visible: true, options: [], saveCheckpoint: true }, { path: `custom.${notesKey}`, label: 'Fictional notes',
      description: '', kind: 'text', required: false, visible: true, options: [] });
    const api = new FixtureContractApi('approved', layout);
    window.history.replaceState(null, '', '/contract-preview');
    render(<ContractFormPage live={false} scenario="approved" createApi={() => api} />);
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByDisplayValue('Example Engineering Ltd');
    await reachSection(2);
    expect(screen.getByText('For this fictional contract only.')).toBeInTheDocument();
    const originalSave = api.saveDraft.bind(api);
    let finishSave!: () => void;
    const saveAllowed = new Promise<void>(resolve => { finishSave = resolve; });
    const saveDraft = vi.spyOn(api, 'saveDraft').mockImplementationOnce(async (...args) => {
      await saveAllowed;
      return originalSave(...args);
    });
    const rhythm = screen.getByLabelText('Fictional training rhythm');
    const notes = screen.getByLabelText('Fictional notes');
    fireEvent.change(rhythm, { target: { value: 'One day a week' } });
    expect((await api.loadDraft()).answers.custom?.[key]).toBeUndefined();
    expect(screen.queryByRole('button', { name: 'Save progress' })).not.toBeInTheDocument();
    fireEvent.blur(rhythm, { relatedTarget: notes });
    await screen.findByText('Saving…');
    expect(notes).toBeEnabled();
    fireEvent.change(notes, { target: { value: 'Still editing' } });
    finishSave();
    await screen.findByText('Unsaved changes');
    expect(saveDraft).toHaveBeenCalledTimes(1);
    const saved = await api.loadDraft();
    expect(saved.answers.custom[key]).toBe('One day a week');
    expect(saved.answers.custom[notesKey]).toBeUndefined();
    expect(notes).toHaveValue('Still editing');
    expect(screen.getByRole('heading', { name: 'Programme & Funding' })).toBeInTheDocument();
  });

  it('uses a custom form section without inventing a master-data confirmation step', async () => {
    const layout = structuredClone(defaultFormLayout);
    layout.splice(2, 0, { key: `custom-${'b'.repeat(32)}`, title: 'Fictional workplace section',
      description: 'Test-only section.', visible: true, fields: [{ path: `custom.${'c'.repeat(32)}`,
        label: 'Fictional location', description: '', kind: 'text', required: false,
        visible: true, options: [] }] });
    const api = new FixtureContractApi('approved', layout);
    window.history.replaceState(null, '', '/contract-preview');
    render(<ContractFormPage live={false} scenario="approved" createApi={() => api} />);
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByDisplayValue('Example Engineering Ltd');
    for (const heading of ['Learner details', 'Fictional workplace section']) {
      fireEvent.click(screen.getByLabelText(/I confirm the displayed/i));
      fireEvent.click(screen.getByRole('button', { name: /^Continue/i }));
      await screen.findByRole('heading', { name: heading });
    }
    expect(document.querySelector('.contract-section-confirmation')).not.toBeInTheDocument();
    fireEvent.change(screen.getByRole('textbox', { name: 'Fictional location' }), { target: { value: 'Fictional site' } });
    fireEvent.click(screen.getByRole('button', { name: /^Continue/i }));
    await waitFor(async () => expect((await api.loadDraft()).answers.custom?.['c'.repeat(32)]).toBe('Fictional site'),
      { timeout: 4000 });
  });
  it('shows the read-only programme details and saves funding at a checkpoint', async () => {
    const layout = structuredClone(defaultFormLayout);
    layout[2].fields.find(field => field.path === 'funding.option')!.saveCheckpoint = true;
    const api = new FixtureContractApi('approved', layout);
    window.history.replaceState(null, '', '/contract-preview');
    render(<ContractFormPage live={false} scenario="approved" createApi={() => api} />);
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByDisplayValue('Example Engineering Ltd');
    await reachSection(2);
    expect(screen.getByText('February 2027')).toBeInTheDocument();
    expect(screen.getByText('June 2028')).toBeInTheDocument();
    expect(screen.getByText('£6,000.00')).toBeInTheDocument();
    expect(document.querySelector('[data-field="programme.programme_ref"]')).toBeNull();
    expect(document.querySelector('[data-field="programme.delivery_model"]')).toBeNull();
    expect(screen.getAllByRole('radio')).toHaveLength(3);
    const transfer = screen.getByRole('radio', { name: /Levy Transfer/ });
    fireEvent.click(transfer);
    fireEvent.blur(transfer, { relatedTarget: screen.getAllByRole('radio').find(option => option !== transfer) });
    expect((await api.loadDraft()).answers.funding.option).not.toBe('levy_transfer');
    fireEvent.blur(transfer);
    await waitFor(async () => expect((await api.loadDraft()).answers.funding.option).toBe('levy_transfer'));
  });
  const reachTerms = () => reachSection(4);

  it('shows no contract data before OTP, then renders prefill and disabled signing', async () => {
    window.history.replaceState(null, '', '/contract-preview');
    render(<ContractPreviewPage />);
    expect(screen.queryByText('Example Engineering Ltd')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await waitFor(() => expect(screen.getByDisplayValue('Example Engineering Ltd')).toBeInTheDocument());
    const organisation = document.querySelector('[data-field="organisation.name"]') as HTMLElement;
    expect(within(organisation).queryByText('Prefilled')).not.toBeInTheDocument();
    expect(within(organisation).getByRole('textbox')).toBeEnabled();
    expect(screen.queryByText('Correction required')).not.toBeInTheDocument();
    expect(screen.queryByText(/Source:/)).not.toBeInTheDocument();
    await reachTerms();
    fireEvent.click(screen.getByRole('button', { name: /Review draft without signing/i }));
    await screen.findByRole('heading', { name: 'Review & Sign' });
    expect(screen.getByRole('button', { name: /Sign and submit/i })).toBeDisabled();
    expect(screen.getByRole('button', { name: /Preview final PDF/i })).toBeDisabled();
  });

  it('reverifies after simulated session expiry and reloads the saved draft', async () => {
    window.history.replaceState(null, '', '/contract-preview');
    render(<ContractPreviewPage />);
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByDisplayValue('Example Engineering Ltd');
    fireEvent.click(screen.getByRole('button', { name: /Simulate session expiry/i }));
    expect(screen.queryByText('Example Engineering Ltd')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByDisplayValue('Example Engineering Ltd');
  });

  it('warns about incomplete terms and keeps mandatory acceptance separate', async () => {
    window.history.replaceState(null, '', '/contract-preview');
    render(<ContractPreviewPage />);
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByDisplayValue('Example Engineering Ltd');
    await reachTerms();
    expect(screen.getByText('Terms unavailable for acceptance')).toBeInTheDocument();
    const mandatory = document.querySelector('[data-field="declarations.terms_accepted"] input') as HTMLInputElement;
    expect(mandatory).toBeDisabled();
    expect(document.querySelector('[data-field="declarations.employer"] input')).toBeDisabled();
    expect(document.querySelector('[data-field="declarations.logo_consent"]')).not.toBeInTheDocument();
    expect(document.querySelector('[data-field="declarations.terms_version"]')).not.toBeInTheDocument();
  });

  it('shows all five original parts and their acceptance statement without enabling approval', async () => {
    window.history.replaceState(null, '', '/contract-preview?scenario=original');
    render(<ContractPreviewPage />);
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByDisplayValue('Example Engineering Ltd');
    await reachTerms();
    expect(document.querySelectorAll('.contract-terms-part')).toHaveLength(5);
    expect(screen.getByText(/Agreement terms/)).toBeInTheDocument();
    fireEvent.click(document.querySelector('.contract-terms-part summary')!);
    expect(screen.getByRole('heading', { name: '1. Definitions and Interpretation' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Apprenticeship-funding-rules' })).toHaveAttribute('href', 'https://www.gov.uk/guidance/apprenticeship-funding-rules#the-latest-rules-2022-to-2023');
    expect(screen.queryByText(/Remainder of clause 17.1/)).not.toBeInTheDocument();
    expect(screen.getAllByText('I accept the Terms and Conditions.').length).toBeGreaterThanOrEqual(5);
    expect(screen.getByText(/17.1 The Employer acknowledges/)).toBeInTheDocument();
    expect(screen.getByLabelText(/I confirm the employer declaration above/)).toBeDisabled();
    expect(screen.getByLabelText(/^I accept the Terms and Conditions\./)).toBeDisabled();
    expect(screen.getByLabelText(/display our company’s logo/)).toBeDisabled();
    expect(document.querySelector('.contract-sidebar li:nth-child(5) .contract-step-number')).toHaveTextContent('05');
  });

  it('shows five expandable fictional parts and the declaration before acceptance, then completes only after mandatory choices', async () => {
    window.history.replaceState(null, '', '/contract-preview?scenario=approved');
    render(<ContractPreviewPage />);
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByDisplayValue('Example Engineering Ltd');
    await reachTerms();
    expect(screen.getAllByText(/FICTIONAL UI PREVIEW ONLY/).length).toBeGreaterThan(0);
    expect(document.querySelectorAll('.contract-terms-part')).toHaveLength(5);
    expect(screen.getByText(/Agreement terms/)).toBeInTheDocument();
    const declaration = screen.getByText(/FICTIONAL PREVIEW: I have reviewed the example employer details/);
    const employer = screen.getByLabelText(/I confirm the employer declaration above/);
    expect(declaration.compareDocumentPosition(employer) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByLabelText(/example company logo/)).not.toBeChecked();
    expect(screen.queryByText(/data processing consent/i)).not.toBeInTheDocument();
    expect(document.querySelector('.contract-sidebar li:nth-child(5) .contract-step-number')).toHaveTextContent('05');
    fireEvent.click(screen.getByRole('button', { name: /^Continue/i }));
    expect(document.querySelector('[data-field="declarations.employer"] input')).toHaveAttribute('aria-invalid','true');
    fireEvent.click(screen.getByLabelText(/I make the authorised signatory declaration above/));
    fireEvent.click(employer);
    fireEvent.click(screen.getByLabelText(/FICTIONAL PREVIEW: I have reviewed the five example parts/));
    fireEvent.click(screen.getByRole('button', { name: /^Continue/i }));
    expect(await screen.findByRole('heading', { name: 'Review & Sign' })).toBeInTheDocument();
    expect(document.querySelector('.contract-sidebar li:nth-child(5) .contract-step-number svg')).toBeInTheDocument();
  });

  it('supports existing manager confirmation, replacement details and representative self nomination', async () => {
    window.history.replaceState(null, '', '/contract-preview');
    render(<ContractPreviewPage />);
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByDisplayValue('Example Engineering Ltd');
    expect(screen.getByRole('button', { name: /Manager$/i })).toBeDisabled();
    await reachSection(3);
    expect(screen.getByText(/An existing Line Manager is on record/)).toBeInTheDocument();
    const email = screen.getByLabelText(/Work email/);
    expect(email).toHaveValue('mina@example.test');
    fireEvent.change(screen.getByLabelText(/First name/), { target: { value: 'Nora' } });
    fireEvent.change(screen.getByLabelText(/Surname/), { target: { value: 'Singh' } });
    fireEvent.change(email, { target: { value: 'new.manager@example.test' } });
    fireEvent.click(screen.getByLabelText(/I confirm this Line Manager nomination/));
    fireEvent.click(screen.getByRole('button', { name: /^Continue/i }));
    expect(await screen.findByRole('heading', { name: 'Declarations & terms' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Manager$/i }));
    await screen.findByRole('heading', { name: 'Line Manager & preferences' });
    expect(screen.getByLabelText(/Work email/)).toHaveValue('new.manager@example.test');
    expect(screen.getByLabelText(/First name/)).toHaveValue('Nora');
    expect(screen.getByLabelText(/Surname/)).toHaveValue('Singh');
    fireEvent.click(screen.getByLabelText(/I am also the learner's Line Manager/));
    expect(screen.queryByLabelText(/Work email/)).not.toBeInTheDocument();
    expect(screen.getByLabelText(/I am also the learner's Line Manager/)).toBeChecked();
  });

  it('saves changed answers and restores them after Save & Exit and re-verification', async () => {
    window.history.replaceState(null, '', '/contract-preview');
    render(<ContractPreviewPage />);
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByDisplayValue('Example Engineering Ltd');
    fireEvent.change(screen.getByLabelText(/Company Registration Number/), { target: { value: '01234567' } });
    fireEvent.click(screen.getByRole('button', { name: /Save & Exit/i }));
    await screen.findByText('Resume your saved draft');
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByDisplayValue('Example Engineering Ltd');
    expect(screen.getByLabelText(/Company Registration Number/)).toHaveValue('01234567');
  });

  it('saves answers and their confirmation together on Continue', async () => {
    const saveDraft = vi.spyOn(FixtureContractApi.prototype, 'saveDraft');
    const confirmSection = vi.spyOn(FixtureContractApi.prototype, 'confirmSection');
    await openPreview();
    fireEvent.change(screen.getByLabelText(/Company Registration Number/), { target: { value: '12345678' } });
    expect(screen.getByRole('status')).toHaveTextContent('Unsaved changes');
    const departure = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(departure);
    expect(departure.defaultPrevented).toBe(true);
    fireEvent.click(screen.getByLabelText(/I confirm the displayed/i));
    expect(saveDraft).not.toHaveBeenCalled();
    expect(confirmSection).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: /^Continue/i }));
    await screen.findByRole('heading', { name: 'Learner details' });
    expect(saveDraft).toHaveBeenCalledTimes(1);
    expect(saveDraft.mock.calls[0].slice(2)).toEqual([{ lastSection: 1, maxReached: 1 }, 0, undefined, true]);
    expect(screen.getByRole('status')).toHaveTextContent('All changes saved');
    expect(saveDraft.mock.calls[0][0]).toEqual({ organisation: { company_registration_number: '12345678' } });
    const savedDeparture = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(savedDeparture);
    expect(savedDeparture.defaultPrevented).toBe(false);
  });

  it('validates a checkpoint on blur and lets Continue handle a queued save in one request', async () => {
    const layout = structuredClone(defaultFormLayout);
    layout[0].fields.find(field => field.path === 'organisation.company_registration_number')!.saveCheckpoint = true;
    const api = new FixtureContractApi('approved', layout);
    const saveDraft = vi.spyOn(api, 'saveDraft');
    window.history.replaceState(null, '', '/contract-preview');
    render(<ContractFormPage live={false} scenario="approved" createApi={() => api} />);
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    const registration = await screen.findByLabelText(/Company Registration Number/);
    fireEvent.change(registration, { target: { value: '12' } });
    fireEvent.blur(registration);
    expect(screen.getByText(/Enter an 8-character company registration number/)).toBeInTheDocument();
    expect(saveDraft).not.toHaveBeenCalled();
    fireEvent.change(registration, { target: { value: '12345678' } });
    fireEvent.click(screen.getByLabelText(/I confirm the displayed/i));
    const continueButton = screen.getByRole('button', { name: /^Continue/i });
    fireEvent.blur(registration, { relatedTarget: continueButton });
    fireEvent.click(continueButton);
    await screen.findByRole('heading', { name: 'Learner details' });
    expect(saveDraft).toHaveBeenCalledTimes(1);
    expect(saveDraft).toHaveBeenCalledWith({ organisation: { company_registration_number: '12345678' } },
      expect.any(Number), { lastSection: 1, maxReached: 1 }, 0, undefined, true);
  });

  it('resumes at the last visited section after Save & Exit', async () => {
    await openPreview();
    await reachSection(1);
    expect(screen.getByRole('heading', { name: 'Learner details' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Save & Exit/i }));
    await screen.findByText('Resume your saved draft');
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    expect(await screen.findByRole('heading', { name: 'Learner details' })).toBeInTheDocument();
  });

  it('retries a network failure and blocks editing after a revision conflict', async () => {
    const original = FixtureContractApi.prototype.saveDraft;
    const saveDraft = vi.spyOn(FixtureContractApi.prototype, 'saveDraft')
      .mockImplementationOnce(async () => { throw new Error('Network unavailable'); })
      .mockImplementation(function (...args) { return original.apply(this, args); });
    await openPreview();
    fireEvent.change(screen.getByLabelText(/Company Registration Number/), { target: { value: '12345678' } });
    fireEvent.click(screen.getByLabelText(/I confirm the displayed/i));
    fireEvent.click(screen.getByRole('button', { name: /^Continue/i }));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Unable to save'), { timeout: 2500 });
    expect(saveDraft).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: /^Continue/i }));
    await screen.findByRole('heading', { name: 'Learner details' });
    expect(saveDraft).toHaveBeenCalledTimes(2);
    fireEvent.click(screen.getByRole('button', { name: /^Previous/i }));
    saveDraft.mockImplementationOnce(async () => { throw new ContractAccessError('revision_conflict', 'Draft changed elsewhere.'); });
    fireEvent.change(screen.getByLabelText(/Company Registration Number/), { target: { value: '87654321' } });
    fireEvent.click(screen.getByLabelText(/I confirm the displayed/i));
    fireEvent.click(screen.getByRole('button', { name: /^Continue/i }));
    await waitFor(() => expect(screen.getByText(/Draft changed elsewhere/)).toBeInTheDocument(), { timeout: 2500 });
    expect(screen.getByLabelText(/Company Registration Number/)).toBeDisabled();
    expect(screen.getByRole('button', { name: /Discard local changes and load latest draft/ })).toBeInTheDocument();
    expect(screen.getByLabelText(/Company Registration Number/)).toHaveValue('87654321');
  });

  it('routes a consumed invitation link to fresh email verification', async () => {
    vi.spyOn(FixtureContractApi.prototype, 'requestOtp').mockRejectedValueOnce(
      new ContractAccessError('revision_conflict', 'Contract invitation is invalid.'));
    window.history.replaceState(null, '', '/contract-preview#t=preview-token');
    render(<ContractPreviewPage />);
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    await screen.findByText('Resume your saved draft');
    expect(screen.getByText(/This invitation link can no longer be used/)).toBeInTheDocument();
  });
});
