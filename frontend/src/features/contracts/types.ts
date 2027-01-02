export type ContractAnswers = Record<string, Record<string, string | number | boolean | Record<string, unknown> | null>>;

export type ContractProgress = { lastSection: number; maxReached: number };

export type FieldDefinition = {
  section: string;
  key: string;
  mode: 'system' | 'editable' | 'confirm' | 'master' | 'locked';
  kind: 'text' | 'email' | 'phone' | 'integer' | 'date' | 'bool' | 'object' | 'select' | 'radio' | 'headline' | 'description' | 'divider';
  required: boolean;
  when: string;
  sources: string[];
  label?: string;
  description?: string;
  options?: { value: string; label: string; description?: string }[];
  condition?: { path: string; equals: string | boolean | number } | null;
  includeInPdf?: boolean;
};

export type FieldSource = {
  field_key: string;
  value: unknown;
  source_entity: string;
  source_field: string;
  source_record_id: string;
  prefilled_at: string;
  requirement: string;
  confirmation_status: 'pending' | 'confirmed' | 'not_applicable';
  initial_value?: unknown;
};

export type LegalTemplate = {
  status: 'approved' | 'incomplete' | 'unapproved';
  templateHash?: string;
  version: string | null;
  sections: { number: number; heading: string; body: string }[];
  declarations?: { key: 'authority' | 'employer' | 'terms' | 'logo' | 'marketing'; text: string; required: boolean }[];
  privacyStatement?: string;
  provider?: { label: string; value: string }[];
  acceptanceStatement?: string;
  missingClauses?: string[];
  formLayout?: import('./formLayout').FormSection[];
};

export type ContractDraft = {
  id: string;
  revision: number;
  fieldRules?: { levyStatuses: string[] };
  status?: string;
  outstanding?: string[];
  signedDocument?: { issueId: string; sha256: string; termsVersion: string; kind: 'employer_signed_pdf' | 'completed_signed_pdf' };
  document?: { issueId: string; sha256: string; issuedAt: string; termsVersion: string };
  answers: ContractAnswers;
  fields: Record<string, FieldSource>;
  conflicts: { field: string; action: string }[];
  existingManager: { id: string; source: string } | null;
  representativeHandover?: { email: string; delivery: string };
  sectionConfirmations: Record<string, boolean>;
  progress?: ContractProgress;
  legal: LegalTemplate;
};

export class ContractAccessError extends Error {
  blockers?: string[];
  code: 'invalid' | 'expired' | 'revoked' | 'consumed' | 'session_expired' | 'revision_conflict' | 'rate_limited';
  constructor(code: ContractAccessError['code'], message: string) {
    super(message);
    this.code = code;
  }
}

export interface ContractApi {
  openLink?(invitationId: string, linkToken: string): Promise<void>;
  prepareForSigning?(expectedRevision:number): Promise<ContractDraft>;
  renewSession?(signal?: AbortSignal): Promise<void>;
  endSession?(): Promise<void>;
  expireSession?(): void;
  requestOtp(invitationId: string, linkToken: string): Promise<void>;
  verifyOtp(invitationId: string, linkToken: string, code: string): Promise<void>;
  requestResumeOtp(invitationId: string): Promise<void>;
  verifyResumeOtp(invitationId: string, code: string): Promise<void>;
  loadDraft(): Promise<ContractDraft>;
  saveDraft(answers: ContractAnswers, expectedRevision: number, progress?: ContractProgress, advanceFrom?: number, commitContacts?: boolean, confirmSection?: boolean): Promise<ContractDraft>;
  confirmSection(section: 'employer' | 'learner' | 'programme' | 'agreement', expectedRevision: number): Promise<ContractDraft>;
  updateHandover?(resend: boolean, revision: number): Promise<ContractDraft>;
}
