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

  it('locks sourced master values, allows missing draft entry and preserves correction provenance', async () => {
    const api = new FixtureContractApi();
    await api.requestOtp('preview-invitation', 'preview-token');
    await api.verifyOtp('preview-invitation', 'preview-token', '123456');
    const draft = await api.loadDraft();
    await expect(api.saveDraft({ organisation: { name: 'Changed Ltd' } }, draft.revision)).rejects.toBeInstanceOf(ContractAccessError);
    await expect(api.saveDraft({ organisation: { size: 65 } }, draft.revision)).rejects.toBeInstanceOf(ContractAccessError);
    const correction = await api.requestCorrection('organisation.name', 'Changed Ltd', 'Legal name has changed');
    expect(correction.status).toBe('pending');
    expect(correction.source).toMatchObject({ source_entity: 'organisation', source_record_id: '201' });
    expect(correction.original).toBe('Example Engineering Ltd');
    expect((await api.loadDraft()).answers.organisation.name).toBe('Example Engineering Ltd');
    const missing = new FixtureContractApi('missing');
    await missing.requestOtp('preview-invitation', 'preview-token');
    await missing.verifyOtp('preview-invitation', 'preview-token', '123456');
    const open = await missing.loadDraft();
    expect(isReadOnlyField(definitions.find(field => field.section === 'learner' && field.key === 'phone')!, open.fields['learner.phone'])).toBe(false);
    expect((await missing.saveDraft({ learner: { phone: '07000 000123' } }, open.revision)).answers.learner.phone).toBe('07000 000123');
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

  it('allows missing organisation answers in the employer draft while preserving sourced-value corrections', async () => {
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
    await expect(api.saveDraft({ organisation: { name: 'Changed Ltd' } }, saved.revision)).rejects.toBeInstanceOf(ContractAccessError);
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
    await screen.findByText('Example Engineering Ltd');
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
    expect(await screen.findByText('Example Engineering Ltd')).toBeVisible();
    expect(window.location.hash).toBe('');

    api.expireSession();
    fireEvent.click(screen.getByLabelText(/I confirm the displayed/i));
    expect(await screen.findByRole('heading', { name: 'Your session has ended' })).toBeVisible();
    expect(screen.getByRole('alert')).toHaveTextContent('Any changes you saved will still be there.');
  });
  async function openPreview() {
    window.history.replaceState(null, '', '/contract-preview');
    render(<ContractPreviewPage />);
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByText('Example Engineering Ltd');
  }
  async function reachSection(target: number) {
    const headings = ['Learner details', 'Programme & Funding', 'Line Manager & preferences', 'Declarations & terms'];
    for (const heading of headings.slice(0, target)) {
      if (heading === 'Declarations & terms') {
        fireEvent.click(screen.getByLabelText(/I confirm this Line Manager nomination/));
      }
      if (heading !== 'Declarations & terms') {
        fireEvent.click(screen.getByLabelText(/I confirm the displayed/i));
        await waitFor(() => expect(screen.getByText('Section information confirmed in local preview memory.')).toBeInTheDocument());
      }
      fireEvent.click(screen.getByRole('button', { name: /^Continue/i }));
      await screen.findByRole('heading', { name: heading });
    }
  }
  it('renders and auto-saves a versioned custom question in the actual employer form', async () => {
    const layout = structuredClone(defaultFormLayout);
    const key = 'a'.repeat(32);
    layout[2].fields.push({ path: `custom.${key}`, label: 'Fictional training rhythm',
      description: 'For this fictional contract only.', kind: 'text', required: false,
      visible: true, options: [] });
    const api = new FixtureContractApi('approved', layout);
    window.history.replaceState(null, '', '/contract-preview');
    render(<ContractFormPage live={false} scenario="approved" createApi={() => api} />);
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByText('Example Engineering Ltd');
    await reachSection(2);
    expect(screen.getByText('For this fictional contract only.')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Fictional training rhythm'), { target: { value: 'One day a week' } });
    await waitFor(async () => expect((await api.loadDraft()).answers.custom[key]).toBe('One day a week'),
      { timeout: 4000 });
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
    await screen.findByText('Example Engineering Ltd');
    for (const heading of ['Learner details', 'Fictional workplace section']) {
      fireEvent.click(screen.getByLabelText(/I confirm the displayed/i));
      await screen.findByText('Section information confirmed in local preview memory.');
      fireEvent.click(screen.getByRole('button', { name: /^Continue/i }));
      await screen.findByRole('heading', { name: heading });
    }
    expect(document.querySelector('.contract-section-confirmation')).not.toBeInTheDocument();
    fireEvent.change(screen.getByRole('textbox', { name: 'Fictional location' }), { target: { value: 'Fictional site' } });
    await waitFor(async () => expect((await api.loadDraft()).answers.custom?.['c'.repeat(32)]).toBe('Fictional site'),
      { timeout: 4000 });
  });
  it('shows the five read-only programme details and auto-saves a funding radio choice', async () => {
    const api = new FixtureContractApi('approved');
    window.history.replaceState(null, '', '/contract-preview');
    render(<ContractFormPage live={false} scenario="approved" createApi={() => api} />);
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByText('Example Engineering Ltd');
    await reachSection(2);
    expect(screen.getByText('February 2027')).toBeInTheDocument();
    expect(screen.getByText('June 2028')).toBeInTheDocument();
    expect(screen.getByText('£6,000.00')).toBeInTheDocument();
    expect(document.querySelector('[data-field="programme.programme_ref"]')).toBeNull();
    expect(document.querySelector('[data-field="programme.delivery_model"]')).toBeNull();
    expect(screen.getAllByRole('radio')).toHaveLength(3);
    fireEvent.click(screen.getByRole('radio', { name: /Levy Transfer/ }));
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
    await waitFor(() => expect(screen.getByText('Example Engineering Ltd')).toBeInTheDocument());
    const organisation = document.querySelector('[data-field="organisation.name"]') as HTMLElement;
    expect(within(organisation).queryByText('Prefilled')).not.toBeInTheDocument();
    expect(within(organisation).getByLabelText('Read only')).toBeInTheDocument();
    expect(within(organisation).getByRole('textbox')).toHaveAttribute('aria-readonly','true');
    expect(screen.queryByText('Correction required')).not.toBeInTheDocument();
    expect(screen.queryByText(/Source:/)).not.toBeInTheDocument();
    await reachTerms();
    fireEvent.click(screen.getByRole('button', { name: /Review draft without signing/i }));
    await screen.findByRole('heading', { name: 'Review & Sign' });
    expect(screen.getByRole('button', { name: /Sign and submit/i })).toBeDisabled();
    expect(screen.getByRole('button', { name: /Preview final PDF/i })).toBeDisabled();
  });

  it('records a correction request and shows it as pending', async () => {
    window.history.replaceState(null, '', '/contract-preview');
    render(<ContractPreviewPage />);
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByText('Example Engineering Ltd');
    const organisation = document.querySelector('[data-field="organisation.name"]')!;
    fireEvent.click(screen.getByRole('button', { name: 'Request correction for Organisation name (Employer)' }));
    const dialog = screen.getByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Proposed value'), { target: { value: 'Example Holdings Ltd' } });
    fireEvent.change(within(dialog).getByLabelText('Reason for change'), { target: { value: 'Registered name updated' } });
    fireEvent.click(within(dialog).getByRole('button', { name: /Submit request/i }));
    await waitFor(() => expect(screen.getByText(/Registered name updated/)).toBeInTheDocument());
    expect(screen.getAllByText('Example Engineering Ltd').length).toBeGreaterThan(0);
  });

  it('allows a missing learner value to be entered without changing a prefilled source', async () => {
    window.history.replaceState(null, '', '/contract-preview?scenario=missing');
    render(<ContractPreviewPage />);
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByText('Example Engineering Ltd');
    fireEvent.click(screen.getByLabelText(/I confirm the displayed employer and organisation information/));
    await screen.findByText('Section information confirmed in local preview memory.');
    fireEvent.click(screen.getByRole('button', { name: /^Continue/i }));
    await screen.findByRole('heading', { name: 'Learner details' });
    const phone = screen.getByLabelText(/Phone/);
    expect(phone).toHaveValue('');
    expect(phone).not.toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: /^Continue/i }));
    expect(phone).toHaveAttribute('aria-invalid','true');
    fireEvent.change(phone, { target: { value: '07000 000123' } });
    fireEvent.click(screen.getByLabelText(/I confirm the displayed learner information/));
    await screen.findByText('Section information confirmed in local preview memory.');
    fireEvent.click(screen.getByRole('button', { name: /^Continue/i }));
    await screen.findByRole('heading', { name: 'Programme & Funding' });
  });

  it('reverifies after simulated session expiry and reloads the saved draft', async () => {
    window.history.replaceState(null, '', '/contract-preview');
    render(<ContractPreviewPage />);
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByText('Example Engineering Ltd');
    fireEvent.click(screen.getByRole('button', { name: /Simulate session expiry/i }));
    expect(screen.queryByText('Example Engineering Ltd')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByText('Example Engineering Ltd');
  });

  it('warns about incomplete terms and keeps mandatory acceptance separate', async () => {
    window.history.replaceState(null, '', '/contract-preview');
    render(<ContractPreviewPage />);
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByText('Example Engineering Ltd');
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
    await screen.findByText('Example Engineering Ltd');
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
    await screen.findByText('Example Engineering Ltd');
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
    await screen.findByText('Example Engineering Ltd');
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
    await screen.findByText('Example Engineering Ltd');
    fireEvent.change(screen.getByLabelText(/Company Registration Number/), { target: { value: '01234567' } });
    fireEvent.click(screen.getByRole('button', { name: /Save & Exit/i }));
    await screen.findByText('Resume your saved draft');
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByText('Example Engineering Ltd');
    expect(screen.getByLabelText(/Company Registration Number/)).toHaveValue('01234567');
  });

  it('debounces text auto-save, shows saved state and warns while changes remain', async () => {
    const saveDraft = vi.spyOn(FixtureContractApi.prototype, 'saveDraft');
    await openPreview();
    fireEvent.change(screen.getByLabelText(/Company Registration Number/), { target: { value: '12345678' } });
    expect(screen.getByRole('status')).toHaveTextContent('Saving');
    const departure = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(departure);
    expect(departure.defaultPrevented).toBe(true);
    expect(saveDraft).not.toHaveBeenCalled();
    await waitFor(() => expect(saveDraft).toHaveBeenCalledTimes(1), { timeout: 2500 });
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('All changes saved'));
    expect(saveDraft.mock.calls[0][0]).toEqual({ organisation: { company_registration_number: '12345678' } });
    const savedDeparture = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(savedDeparture);
    expect(savedDeparture.defaultPrevented).toBe(false);
  });

  it('auto-saves unfinished correction text and restores it after re-verification', async () => {
    await openPreview();
    const organisation = document.querySelector('[data-field="organisation.name"]') as HTMLElement;
    fireEvent.click(screen.getByRole('button', { name: 'Request correction for Organisation name (Employer)' }));
    fireEvent.change(within(screen.getByRole('dialog')).getByLabelText('Proposed value'), { target: { value: 'Updated Example Ltd' } });
    fireEvent.change(within(screen.getByRole('dialog')).getByLabelText('Reason for change'), { target: { value: 'Registered name changed' } });
    await waitFor(() => expect(document.querySelector('.contract-save-status')).toHaveTextContent('All changes saved'), { timeout: 2500 });
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancel' }));
    fireEvent.click(screen.getByRole('button', { name: /Save & Exit/i }));
    await screen.findByText('Resume your saved draft');
    fireEvent.click(screen.getByRole('button', { name: /Send verification code/i }));
    fireEvent.change(await screen.findByLabelText('Six-digit verification code'), { target: { value: '123456' } });
    fireEvent.click(screen.getByRole('button', { name: /Verify and open draft/i }));
    await screen.findByText('Example Engineering Ltd');
    fireEvent.click(screen.getByRole('button', { name: 'Request correction for Organisation name (Employer)' }));
    expect(within(screen.getByRole('dialog')).getByLabelText('Proposed value')).toHaveValue('Updated Example Ltd');
    expect(within(screen.getByRole('dialog')).getByLabelText('Reason for change')).toHaveValue('Registered name changed');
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
      .mockImplementation(function (answers, revision, progress) { return original.call(this, answers, revision, progress); });
    await openPreview();
    fireEvent.change(screen.getByLabelText(/Company Registration Number/), { target: { value: '12345678' } });
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Unable to save'), { timeout: 2500 });
    expect(screen.getByRole('button', { name: 'Retry save' })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('All changes saved'), { timeout: 4500 });
    expect(saveDraft).toHaveBeenCalledTimes(2);
    saveDraft.mockImplementationOnce(async () => { throw new ContractAccessError('revision_conflict', 'Draft changed elsewhere.'); });
    fireEvent.change(screen.getByLabelText(/Company Registration Number/), { target: { value: '87654321' } });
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
