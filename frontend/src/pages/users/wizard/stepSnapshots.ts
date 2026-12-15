import { createCachedResource } from '@/api/cachedRequest';
import { fetchCvDocuments } from '@/api/cvJobDocuments';
import { fetchPlrEvidence } from '@/api/plrEvidence';
import { fetchIlrEvidence, type LearnerKind } from '@/api/extendedIlr';
import { fetchIlrLearnerRecord } from '@/api/ilrLearnerRecord';
import { fetchCustomUploads } from '@/api/wizardLayout';
import { fetchEvidence } from '@/api/evidence';

/** Short-lived, identity-scoped snapshots for step panels that remount on Back/Next.
 * The shared cache clears on an account change; writes invalidate only their list. */
function learnerRead<T>(name: string, fetcher: (kind: LearnerKind, id: string, detail: string) => Promise<T>) {
  const resource = createCachedResource<T>(name, key => {
    const [kind, id, detail] = JSON.parse(key) as [LearnerKind, string, string];
    return fetcher(kind, id, detail);
  });
  const key = (kind: LearnerKind, id: string, detail = '') => JSON.stringify([kind, id, detail]);
  return {
    read: (kind: LearnerKind, id: string, detail = '', revalidate = false) =>
      resource.read(key(kind, id, detail), { revalidate }),
    peek: (kind: LearnerKind, id: string, detail = '') => resource.peek(key(kind, id, detail)),
    invalidate: (kind: LearnerKind, id: string, detail = '') => resource.invalidate(key(kind, id, detail)),
  };
}

export const cvDocumentsSnapshot = learnerRead('wizard-cv-documents', (kind, id) => fetchCvDocuments(kind, id));
export const plrEvidenceSnapshot = learnerRead('wizard-plr-evidence', (kind, id) => fetchPlrEvidence(kind, id));
export const ilrEvidenceSnapshot = learnerRead('wizard-ilr-evidence', (kind, id) => fetchIlrEvidence(kind, id));
export const ilrRecordSnapshot = learnerRead('wizard-ilr-record', (kind, id) => fetchIlrLearnerRecord(kind, id));
export const customUploadsSnapshot = learnerRead('wizard-custom-uploads', (kind, id, field) => fetchCustomUploads(kind, id, field));
export const functionalEvidenceSnapshot = learnerRead('wizard-functional-evidence', (kind, id, sectionRef) =>
  fetchEvidence(kind, id, { sectionRef }));
