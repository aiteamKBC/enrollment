import catalogue from './catalogue.generated.json';
import type { ContractAnswers, ContractApi, ContractDraft, ContractProgress, Correction, FieldDefinition, FieldSource } from './types';
import { ContractAccessError } from './types';
import type { FormSection } from './formLayout';
import { fictionalDeclarations, fictionalSections, fictionalTemplateContent } from './fictionalLegal';
import originalTerms from './originalTerms.generated.json';
import phase8Fixture from './phase8Fixture.generated.json';
import { fieldError, levyStatuses, ordinaryFields } from './employerFields';

const fields = catalogue as FieldDefinition[];
const clone = <T,>(value: T): T => structuredClone(value);

function initialDraft(scenario: string): ContractDraft {
  const approved = scenario === 'approved';
  const answers: ContractAnswers = {
    representative: { name: 'Rita Morgan', email: 'rita@example.test', phone: '020 7000 0200', position: 'Operations Director', authority_declared: false },
    organisation: { name: 'Example Engineering Ltd', address_1: '10 Sample Road', address_2: '', city: 'London', county: '', postcode: 'E1 1AA', company_registration_number: '', size: 48, levy_status: 'Non Levy', agreement_type: 'fixed', agreement_expires_at: '2029-08-31' },
    learner: { name: 'Alex Taylor', email: 'alex@example.test', phone: '07000 000010' },
    programme: { programme_ref: 'ME_L4', title: 'Marketing Executive Level 4', schedule: { id: 'example-cohort', name: 'February 2027', startDate: '2027-02-01', endDate: '2028-06-01' }, schedule_version: 7, delivery_model: 'Online workshops with workplace learning', planned_start_date: '2027-02-01', planned_end_date: '2028-06-01', duration_months: 16, total_cost: '6000.00' },
    funding: { option: 'non_levy' },
    functional_skills: { opt_in: false, english: false, maths: false, preferences: '' },
    line_manager: { same_as_representative: false, first_name: 'Mina', surname: 'Lee', name: 'Mina Lee', email: 'mina@example.test', phone: '07000 000011', confirmed: false, change_reviewed: false },
    declarations: { employer: false, terms_accepted: false, terms_version: approved ? fictionalTemplateContent.termsVersion : '', logo_consent: false },
  };
  const prefilledAt = '2026-11-29T12:00:00Z';
  const source: Record<string, FieldSource> = {};
  for (const definition of fields) {
    const value = answers[definition.section]?.[definition.key];
    if (value === undefined || value === null || value === '') continue;
    if (!definition.sources.length) continue;
    const entity = definition.section === 'line_manager' ? 'employer' : definition.section === 'programme' ? 'published_structure' : definition.section;
    const id = definition.section === 'learner' ? '101' : definition.section === 'line_manager' ? '301' : definition.section === 'programme' ? 'ME_L4' : '201';
    source[`${definition.section}.${definition.key}`] = {
      field_key: `${definition.section}.${definition.key}`, value: clone(value), source_entity: entity,
      source_field: definition.sources[0], source_record_id: id, prefilled_at: prefilledAt,
      requirement: definition.mode, confirmation_status: 'not_applicable',
      correction_required: false,
    };
  }
  const original = scenario === 'original';
  return {
    id: 'preview-contract-101', revision: 1, answers, fields: source, conflicts: [],
    fieldRules: {levyStatuses,inlineCorrections:[...ordinaryFields]},
    existingManager: { id: '301', source: 'active_manager_assignment' }, corrections: [], sectionConfirmations: {},
    progress: { lastSection: 0, maxReached: 0, correctionDrafts: {} },
    legal: original ? {
      status: 'incomplete', version: originalTerms.termsVersion,
      sections: originalTerms.termsParts,
      declarations: originalTerms.contractDeclarations as ContractDraft['legal']['declarations'],
      acceptanceStatement: originalTerms.sourceStatements.acceptance,
      missingClauses: originalTerms.missingClauses,
    } : approved ? {
      status: 'approved', version: fictionalTemplateContent.termsVersion,
      sections: fictionalSections, declarations: fictionalDeclarations,
    } : { status: 'incomplete', version: null, sections: [] },
  };
}

export class FixtureContractApi implements ContractApi {
  private draft: ContractDraft;
  private spent = false;
  private challenge = false;
  private verifiedUntil = 0;
  private scenario: string;
  private openedPdf = false;
  private reviewedPdf = false;

  constructor(scenario = 'incomplete', formLayout?: FormSection[]) {
    this.scenario = scenario;
    this.draft = scenario === 'phase8-fictional' ? clone(phase8Fixture as ContractDraft) : initialDraft(scenario);
    if (formLayout) this.draft.legal.formLayout = clone(formLayout);
    if (scenario === 'missing') {
      this.draft.answers.learner.phone = null;
      delete this.draft.fields['learner.phone'];
    }
    if (scenario === 'missing-organisation') {
      for (const key of ['size', 'levy_status']) {
        this.draft.answers.organisation[key] = null;
        delete this.draft.fields[`organisation.${key}`];
      }
    }
    if (scenario === 'consumed') this.spent = true;
  }

  private linkState(): void {
    if (this.scenario === 'invalid') throw new ContractAccessError('invalid', 'This invitation link is invalid.');
    if (this.scenario === 'expired') throw new ContractAccessError('expired', 'This invitation has expired.');
    if (this.scenario === 'revoked') throw new ContractAccessError('revoked', 'This invitation has been revoked.');
  }

  private session(): void {
    this.linkState();
    if (Date.now() >= this.verifiedUntil) throw new ContractAccessError('session_expired', 'Your verified session has ended.');
  }

  async openLink(invitationId: string, linkToken: string): Promise<void> {
    this.linkState();
    if (invitationId !== 'preview-invitation' || linkToken !== 'preview-token' || this.spent)
      throw new ContractAccessError('invalid', 'This invitation link is invalid.');
    this.verifiedUntil = Date.now() + 15 * 60_000;
  }

  async requestOtp(invitationId: string, linkToken: string): Promise<void> {
    this.linkState();
    if (invitationId !== 'preview-invitation' || linkToken !== 'preview-token') throw new ContractAccessError('invalid', 'This invitation link is invalid.');
    if (this.spent) throw new ContractAccessError('consumed', 'This link has already been used. Request a new code to resume.');
    this.challenge = true;
  }

  async verifyOtp(invitationId: string, linkToken: string, code: string): Promise<void> {
    await this.assertChallenge(invitationId, code);
    if (linkToken !== 'preview-token' || this.spent) throw new ContractAccessError('consumed', 'This link has already been used.');
    this.spent = true;
    this.challenge = false;
    this.verifiedUntil = Date.now() + 15 * 60_000;
  }

  async requestResumeOtp(invitationId: string): Promise<void> {
    this.linkState();
    if (invitationId !== 'preview-invitation' || !this.spent) throw new ContractAccessError('invalid', 'This invitation cannot be resumed.');
    this.verifiedUntil = 0;
    this.challenge = true;
  }

  async verifyResumeOtp(invitationId: string, code: string): Promise<void> {
    await this.assertChallenge(invitationId, code);
    if (!this.spent) throw new ContractAccessError('invalid', 'This invitation cannot be resumed.');
    this.challenge = false;
    this.verifiedUntil = Date.now() + 15 * 60_000;
  }

  private async assertChallenge(invitationId: string, code: string): Promise<void> {
    this.linkState();
    if (invitationId !== 'preview-invitation' || !this.challenge || code !== '123456') {
      throw new ContractAccessError('invalid', 'The code is incorrect. In this local preview, use 123456.');
    }
  }

  async loadDraft(): Promise<ContractDraft> {
    this.session();
    return clone(this.draft);
  }

  async openIssuedPdf(): Promise<{ url: string; sha256: string; issueId: string; termsVersion: string }> {
    this.session();
    if (this.scenario !== 'phase8-fictional' || !this.draft.document) throw new Error('No fictional issued PDF is available.');
    const response = await fetch('/contract-phase8-fictional-unsigned.pdf');
    if (!response.ok) throw new Error('The fictional preview PDF is unavailable.');
    this.openedPdf = true; this.reviewedPdf = false;
    return { url: URL.createObjectURL(await response.blob()), sha256: this.draft.document.sha256,
      issueId: this.draft.document.issueId, termsVersion: this.draft.document.termsVersion };
  }

  async reviewIssuedPdf(issueId: string, sha256: string): Promise<{ reviewed: boolean }> {
    this.session();
    if (!this.openedPdf || issueId !== this.draft.document?.issueId || sha256 !== this.draft.document.sha256) {
      throw new Error('Open the exact fictional PDF before confirming review.');
    }
    this.reviewedPdf = true;
    return { reviewed: true };
  }

  async signIssuedPdf(payload: { issueId: string; sha256: string; termsVersion: string; signerName: string; signature: string; acceptedTerms: boolean; authorityDeclared: boolean }): Promise<{ status: string }> {
    this.session();
    if (this.scenario !== 'phase8-fictional' || !this.draft.document
        || payload.issueId !== this.draft.document.issueId || payload.sha256 !== this.draft.document.sha256
        || payload.termsVersion !== this.draft.document.termsVersion
        || payload.signerName !== this.draft.answers.representative?.name
        || !payload.signature.startsWith('data:image/png;base64,') || !payload.acceptedTerms || !payload.authorityDeclared) {
      throw new Error('The fictional signing review is incomplete.');
    }
    this.draft.status = 'awaiting_provider_signature';
    return { status: 'awaiting_provider_signature' };
  }

  async saveDraft(answers: ContractAnswers, expectedRevision: number, progress?: ContractProgress): Promise<ContractDraft> {
    this.session();
    if (expectedRevision !== this.draft.revision) throw new ContractAccessError('revision_conflict', 'A newer draft was saved. Reload before continuing.');
    if (this.draft.document) throw new ContractAccessError('revision_conflict', 'The issued document cannot be edited.');
    const merged = clone(this.draft.answers);
    for (const [section, values] of Object.entries(answers)) {
      for (const [key,value] of Object.entries(values)) {
        const field=fields.find(item=>item.section===section && item.key===key);
        if (field && fieldError(field,value)) throw new ContractAccessError('invalid',fieldError(field,value)!);
      }
      merged[section] = { ...(merged[section] || {}), ...values };
    }
    for (const definition of fields) {
      const previous = this.draft.answers[definition.section]?.[definition.key];
      const next = merged[definition.section]?.[definition.key];
      const changed = JSON.stringify(previous) !== JSON.stringify(next);
      if (definition.mode === 'system' && changed) {
        throw new ContractAccessError('invalid', `${definition.section}.${definition.key} is system controlled.`);
      }
      if (changed && definition.section === 'declarations' && definition.key === 'data_processing_consent') {
        throw new ContractAccessError('invalid', 'Unspecified data processing consent is unavailable.');
      }
      if (changed && definition.section === 'declarations' && ['employer', 'terms_accepted'].includes(definition.key)
          && next === true && this.draft.legal.status !== 'approved') {
        throw new ContractAccessError('invalid', 'Approved Terms and Conditions are required for contractual acceptance.');
      }
      if (['representative', 'organisation', 'learner', 'programme'].includes(definition.section)
          && this.draft.fields[`${definition.section}.${definition.key}`] && changed) {
        throw new ContractAccessError('invalid', `${definition.section}.${definition.key} needs a controlled correction.`);
      }
      if (changed) {
        const section = this.draft.legal.formLayout?.find(row=>row.fields.some(field=>field.path===`${definition.section}.${definition.key}`))?.key ||
          (definition.section === 'organisation' || definition.section === 'representative' ? 'employer' : definition.section);
        delete this.draft.sectionConfirmations[section];
        if (definition.section === 'line_manager' && this.draft.fields[`${definition.section}.${definition.key}`]) {
          const source = this.draft.fields[`${definition.section}.${definition.key}`];
          source.initial_value ??= clone(source.value);
          source.value = clone(next);
        }
      }
    }
    if (merged.line_manager?.first_name && merged.line_manager?.surname) {
      merged.line_manager.name = `${merged.line_manager.first_name} ${merged.line_manager.surname}`;
    }
    this.draft.answers = merged;
    if (progress) this.draft.progress = clone(progress);
    this.draft.revision += 1;
    return clone(this.draft);
  }

  async confirmSection(section: 'employer' | 'learner' | 'programme' | 'agreement', expectedRevision: number): Promise<ContractDraft> {
    this.session();
    if (expectedRevision !== this.draft.revision) throw new ContractAccessError('revision_conflict', 'A newer draft was saved. Reload before continuing.');
    this.draft.sectionConfirmations[section] = true;
    this.draft.revision += 1;
    return clone(this.draft);
  }

  async requestCorrection(field: string, proposed: string, reason: string): Promise<Correction> {
    this.session();
    if(this.draft.corrections.some(item=>item.field===field && ['pending','approved','stale'].includes(item.status)))
      throw new ContractAccessError('revision_conflict','Changes to this information are already being reviewed.');
    if (!fields.some(item => `${item.section}.${item.key}` === field && ['representative', 'organisation', 'learner', 'programme'].includes(item.section))
        || !this.draft.fields[field] || (!proposed.trim() && fields.find(item=>`${item.section}.${item.key}`===field)?.required) || !reason.trim()) {
      throw new ContractAccessError('invalid', 'Provide a proposed value and a reason.');
    }
    const [section, key] = field.split('.');
    const correction: Correction = { id: `preview-correction-${this.draft.corrections.length + 1}`, field,
      original: this.draft.answers[section]?.[key] ?? '', proposed: proposed.trim(), reason: reason.trim(), status: 'pending',
      source: { source_entity: this.draft.fields[field].source_entity, source_field: this.draft.fields[field].source_field,
        source_record_id: this.draft.fields[field].source_record_id } };
    this.draft.corrections.push(correction);
    delete this.draft.progress?.correctionDrafts[field];
    const confirmation=this.draft.legal.formLayout?.find(row=>row.fields.some(item=>item.path===field))?.key ||
      (section === 'organisation' || section === 'representative' ? 'employer' : section);
    delete this.draft.sectionConfirmations[confirmation];
    this.draft.revision += 1;
    return clone(correction);
  }

  async requestCorrections(changes: {field:string;proposed:string;reason:string}[], expectedRevision:number): Promise<ContractDraft> {
    this.session();
    if (this.draft.document || expectedRevision!==this.draft.revision) throw new ContractAccessError('revision_conflict','The agreement has changed. Reload before sending changes.');
    const before=clone(this.draft);
    try {
      if (!changes.length || changes.length>ordinaryFields.size || new Set(changes.map(item=>item.field)).size!==changes.length) throw new Error('Choose valid changes.');
      for (const change of changes) {
        const field=fields.find(item=>`${item.section}.${item.key}`===change.field);
        const proposed=change.field==='organisation.size' ? Number(change.proposed) : change.proposed;
        if (!ordinaryFields.has(change.field) || !field || fieldError(field,proposed,field.required) || !change.reason.trim()) throw new Error('Check your updated details.');
        if (this.draft.corrections.some(item=>item.field===change.field && ['pending','approved','stale'].includes(item.status))) throw new Error('These changes are already being reviewed.');
        await this.requestCorrection(change.field,change.proposed,change.reason);
      }
      return clone(this.draft);
    } catch(error) {this.draft=before;throw error;}
  }

  expireSession(): void { this.verifiedUntil = 0; }
  isSpent(): boolean { return this.spent; }
}
