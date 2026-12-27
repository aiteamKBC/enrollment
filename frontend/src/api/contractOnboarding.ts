import { contractRequest } from '@/features/contracts/httpClient';
import { createCachedResource, onCachedResourceScopeChange } from './cachedRequest';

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
  canCopyInvitation?: boolean;
  invitationId?: string | null;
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
  deliveryJob?: { id: string; state: 'queued' | 'running' | 'sent' | 'not_sent' | 'unconfirmed'; updatedAt: string };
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
    | 'available_independent_of_contract' | 'completed';
}

const base = (learnerId: string) => `/learner/apprenticeship/${encodeURIComponent(learnerId)}`;
type StatusRead = { invalidated: boolean };
const activeReads = new Map<string, StatusRead>();
const invitationWrites = new Map<string, Promise<ContractOnboardingStatus>>();
let sessionVersion = 0;
onCachedResourceScopeChange(() => {
  sessionVersion += 1;
  activeReads.clear();
  invitationWrites.clear();
});
export const getContractOnboardingSession = () => sessionVersion;

function checkSession(version: number) {
  if (version !== sessionVersion) throw new Error('The contract session changed. Refresh contract details.');
}

function statusSummary({ shareLink: _shareLink, ...summary }: ContractOnboardingStatus): ContractOnboardingStatus {
  return summary;
}

// Reuse simultaneous GETs and allow a bounded display snapshot. Reads always
// fetch a fresh result after the request in flight settles.
const statusReads = createCachedResource<ContractOnboardingStatus>('contract-onboarding', async learnerId => {
  const version = sessionVersion;
  const read = { invalidated: false };
  activeReads.set(learnerId, read);
  try {
    const signal = AbortSignal.timeout(25_000);
    const result = await contractRequest<ContractOnboardingStatus>(`${base(learnerId)}/`, { signal })
      .then(status => ({ status }), error => ({ error: signal.aborted ? new Error('Contract status check timed out.') : error }));
    checkSession(version);
    // An older GET can still resolve for callers after cache invalidation.
    if (read.invalidated) return fetchContractOnboarding(learnerId);
    if ('error' in result) throw result.error;
    return statusSummary(result.status);
  } finally {
    if (activeReads.get(learnerId) === read) activeReads.delete(learnerId);
  }
}, 0);

export const peekContractOnboarding = (learnerId: string) => statusReads.peek(learnerId, 5 * 60_000);
export function fetchContractOnboarding(learnerId: string): Promise<ContractOnboardingStatus> {
  const write = invitationWrites.get(learnerId);
  if (write) {
    const version = sessionVersion;
    return write.then(status => {
      checkSession(version);
      return statusSummary(status);
    }, () => {
      checkSession(version);
      return fetchContractOnboarding(learnerId);
    });
  }
  return statusReads.read(learnerId);
}

export function contractInvitationAction(learnerId: string, action: 'send' | 'resend' | 'copy'): Promise<ContractOnboardingStatus> {
  const version = sessionVersion;
  const read = activeReads.get(learnerId);
  if (read) read.invalidated = true;
  statusReads.invalidate(learnerId);
  const write = contractRequest<ContractOnboardingStatus>(`${base(learnerId)}/invitation/`, {
    method: 'POST', body: JSON.stringify({ action }),
  }).finally(() => {
    if (version !== sessionVersion || invitationWrites.get(learnerId) !== write) return;
    invitationWrites.delete(learnerId);
    statusReads.invalidate(learnerId);
  });
  invitationWrites.set(learnerId, write);
  return write.then(status => {
    checkSession(version);
    return status;
  });
}

export function completedContractUrl(learnerId: string): string {
  return `/enrolment_api/contracts${base(learnerId)}/pdf/`;
}
