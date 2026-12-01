import { contractRequest } from '@/features/contracts/httpClient';

export type ContractOnboardingState = 'not_required' | 'legal_unavailable' | 'not_sent' | 'awaiting_employer'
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
}

const base = (learnerId: string) => `/learner/apprenticeship/${encodeURIComponent(learnerId)}`;

export function fetchContractOnboarding(learnerId: string): Promise<ContractOnboardingStatus> {
  return contractRequest<ContractOnboardingStatus>(`${base(learnerId)}/`);
}

export function contractInvitationAction(learnerId: string, action: 'send' | 'resend' | 'copy'): Promise<ContractOnboardingStatus> {
  return contractRequest<ContractOnboardingStatus>(`${base(learnerId)}/invitation/`, {
    method: 'POST', body: JSON.stringify({ action }),
  });
}

export function completedContractUrl(learnerId: string): string {
  return `/enrolment_api/contracts${base(learnerId)}/pdf/`;
}
