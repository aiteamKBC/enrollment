import { contractRequest } from '@/features/contracts/httpClient';
import { createCachedResource } from './cachedRequest';

export type ContractOnboardingState = 'not_required' | 'organisation_missing' | 'organisation_incomplete'
  | 'representative_missing' | 'learner_incomplete' | 'programme_missing' | 'cohort_incomplete'
  | 'legal_unavailable' | 'not_sent' | 'awaiting_employer'
  | 'employer_completing' | 'correction_pending' | 'awaiting_employer_signature'
  | 'awaiting_provider_signature' | 'completed' | 'invitation_expired';

export interface ContractOnboardingStatus {
  required: boolean;
  state: ContractOnboardingState;
  complete: boolean;
  onboardingRequirementSatisfied?: boolean;
  fullyExecuted?: boolean;
  prerequisiteSatisfied?: boolean;
  assessmentAccess?: boolean;
  assessmentLaunchAllowed?: boolean;
  prerequisiteReason?: string;
  contractId?: string;
  canInvite?: boolean;
  missingInformation?: string[];
  legalAvailable?: boolean;
  organisationName?: string;
  representativeName?: string;
  representativeEmail?: string;
  programmeName?: string;
  programmeRef?: string;
  invitationStatus?: string;
  invitationExpiresAt?: string | null;
  deliveryStatus?: string | null;
  correctionPending?: boolean;
  providerApprovalPending?: boolean;
  employerSignedPdfAvailable?: boolean;
  completedPdfAvailable?: boolean;
  updatedAt?: string;
  shareLink?: string;
  message?: string;
  lifecycleStatus?: 'not_required' | 'setup_incomplete' | 'awaiting_legal_approval' | 'ready_to_send'
    | 'awaiting_employer' | 'employer_completing' | 'correction_requested'
    | 'awaiting_employer_signature' | 'employer_signed_awaiting_kbc' | 'fully_signed'
    | 'expired' | 'cancelled';
  readiness?: { key: string; complete: boolean; detail: string; source: string;
    action: string | null; owner: 'administrator' | 'employer' }[];
  invitationDelivery?: { invitation: string; delivery: string; expiresAt: string | null; note: string | null };
  signatureProgress?: { employer: string; kbc: string };
  assessmentStatus?: 'locked_contract_outstanding' | 'available_contract_not_required' | 'available_employer_requirements'
    | 'available_admin_exception' | 'completed';
}

const base = (learnerId: string) => `/learner/apprenticeship/${encodeURIComponent(learnerId)}`;

const statuses = createCachedResource<ContractOnboardingStatus>('wizard-contract-status', learnerId =>
  contractRequest<ContractOnboardingStatus>(`${base(learnerId)}/`), 0);
export const peekContractOnboarding = (learnerId: string) => statuses.peek(learnerId, 5 * 60_000);
export function fetchContractOnboarding(learnerId: string): Promise<ContractOnboardingStatus> {
  return statuses.read(learnerId);
}

export function contractInvitationAction(learnerId: string, action: 'send' | 'resend' | 'copy'): Promise<ContractOnboardingStatus> {
  return contractRequest<ContractOnboardingStatus>(`${base(learnerId)}/invitation/`, {
    method: 'POST', body: JSON.stringify({ action }),
  }).then(status => { statuses.prime(learnerId, status); return status; });
}

export function completedContractUrl(learnerId: string): string {
  return `/enrolment_api/contracts${base(learnerId)}/pdf/`;
}
