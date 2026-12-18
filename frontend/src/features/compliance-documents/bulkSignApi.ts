import { request } from './api';
import { pendingSignaturesChanged } from '@/features/pending-signatures/events';

export type BulkDocument = {
  key: 'apprenticeship-agreement' | 'training-plan' | 'written-agreement' |
    'review-eligibility' | 'review-rpl' | 'review-health-safety' | 'review-uln';
  title: string;
  issueId: string;
  revisionId: string | null;
  version: number;
  eventKey?: string;
};

export type BulkSignManifest = {
  documents: BulkDocument[];
  declaration: string;
  manifest: string | null;
  signatureReady: boolean;
};

const path = (learnerId: string) => `/enrolment_api/document-revisions/learners/${encodeURIComponent(learnerId)}/bulk-sign/`;

export const fetchBulkSignManifest = (learnerId: string) => request<BulkSignManifest>(path(learnerId));
export const confirmAndSignAll = (learnerId: string, manifest: string) =>
  request<{ signed: { key: string; version: number }[]; count: number }>(path(learnerId), 'POST', { manifest, consent: true })
    .then(value => { pendingSignaturesChanged(); return value; });
