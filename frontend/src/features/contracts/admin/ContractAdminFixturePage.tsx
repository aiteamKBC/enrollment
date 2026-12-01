import ContractAdminPage from './ContractAdminPage';
import type { Detail, Summary, TemplateOverview } from './ContractAdminPage';
import originalTerms from '../originalTerms.generated.json';

const rows: Summary[] = [
  { id: 'sample-a', status: 'correction_pending', revision: 4, learner: { id: 1001, name: 'Avery Morgan' }, organisation: { id: 301, name: 'Northfield Studio Ltd' }, programmeRef: 'ME_L4', updatedAt: '2026-11-28T10:15:00Z' },
  { id: 'sample-b', status: 'invited', revision: 2, learner: { id: 1002, name: 'Jordan Ellis' }, organisation: { id: 302, name: 'Riverside Workshop Ltd' }, programmeRef: 'BUS_ADMIN_L3', updatedAt: '2026-11-27T14:40:00Z' },
  { id: 'sample-c', status: 'draft', revision: 1, learner: { id: 1003, name: 'Taylor Reed' }, organisation: { id: 303, name: 'Harbour Design Ltd' }, programmeRef: 'ME_L4', updatedAt: '2026-11-26T09:05:00Z' },
];
const detail: Detail = {
  id: 'sample-a', status: 'correction_pending', revision: 4,
  learner: { id: 1001, name: 'Avery Morgan', email: 'avery@example.test' },
  organisation: { id: 301, name: 'Northfield Studio Ltd' }, programme: { ref: 'ME_L4' },
  outstanding: ['employer_section_confirmation', 'pending_corrections'], sectionConfirmations: { learner: true, programme: true },
  existingManager: { id: 'fictional-manager', source: 'existing_assignment' }, conflicts: [{ field: 'organisation.name', action: 'review_company_identity' }],
  invitations: [{ id: 'preview-invitation', email: 'representative@example.test', status: 'verified', createdAt: '2026-11-27T09:00:00Z', expiresAt: '2026-12-04T09:00:00Z' }],
  corrections: [{ id: 'sample-correction', field: 'organisation.address_1', original: '14 Market Street', proposed: '16 Market Street', reason: 'Our registered office moved.', status: 'pending', sensitive: true, requestedAt: '2026-11-28T10:15:00Z', requestedBy: 'representative@example.test', decisionNote: null, source: { source_entity: 'organisation', source_field: 'Address_1', source_record_id: '301' } },
    { id: 'sample-applied', field: 'organisation.postcode', original: 'AB1 2CD', proposed: 'AB1 2CE', reason: 'Postal correction.', status: 'applied', sensitive: true, requestedAt: '2026-11-25T09:00:00Z', requestedBy: 'representative@example.test', decisionNote: 'Reconciled', source: {} },
    { id: 'sample-rejected', field: 'learner.phone', original: '07000000001', proposed: '07000000002', reason: 'Incorrect number.', status: 'rejected', sensitive: false, requestedAt: '2026-11-24T09:00:00Z', requestedBy: 'representative@example.test', decisionNote: 'Not verified', source: {} }],
  audit: [{ id: 3, type: 'correction_requested', at: '2026-11-28T10:15:00Z', actorEmail: 'representative@example.test', details: {} }, { id: 2, type: 'otp_verified', at: '2026-11-27T09:12:00Z', actorEmail: 'representative@example.test', details: {} }, { id: 1, type: 'draft_created', at: '2026-11-26T09:05:00Z', actorEmail: null, details: {} }],
};
const templates: TemplateOverview = { draft: { revision: 1, baseVersion: 'new', content: originalTerms }, current: null, versions: [] };

/** Loaded only by the development-only admin preview route. */
export default function ContractAdminFixturePage() {
  return <ContractAdminPage previewData={{ rows, detail, templates }} />;
}
