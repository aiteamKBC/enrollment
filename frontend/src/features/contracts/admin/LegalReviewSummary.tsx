export type ReviewFinding = { id: string; title: string; detail: string; followUp?: string;
  state: 'pending_review' | 'accepted_unchanged' | 'corrected' };
export type LegalReviewAssessment = { contractualHash: string; findings: ReviewFinding[];
  blockingNotices: string[]; completeText: boolean; unreviewedParts: number[]; canAcceptUnchanged: boolean };
export type LegalReviewDecision = { decision: 'accepted_unchanged'; reviewerEmail: string; reviewerAccountId: string;
  reviewedAt: string; approvalNote: string; sourceRevision: number; sourceSnapshotId: string;
  sourceRevisionHash: string; contractualHash: string; findings: ReviewFinding[] };
const labels = { pending_review: 'Pending review', accepted_unchanged: 'Accepted unchanged', corrected: 'Corrected' };

export function LegalReviewSummary({ findings, decision }: { findings: ReviewFinding[]; decision?: LegalReviewDecision }) {
  if (!findings.length) return null;
  return <details className="cos-admin-preview-part" aria-label="Documented legal review findings">
    <summary>Documented review findings ({findings.length})</summary>
    {decision ? <div className="cos-admin-muted"><p>{labels[decision.decision]} by {decision.reviewerEmail} · {new Date(decision.reviewedAt).toLocaleString('en-GB')}</p>
      <p>Source Draft Revision {decision.sourceRevision}</p><p>Revision SHA-256: <code style={{ overflowWrap: 'anywhere' }}>{decision.sourceRevisionHash}</code></p>
      <p>{decision.approvalNote}</p></div> : null}
    <ul>{findings.map(finding => <li key={finding.id}><strong>{finding.title}</strong> · {labels[finding.state]}<p>{finding.detail}</p>{finding.followUp ? <p>Retained follow-up: {finding.followUp}</p> : null}</li>)}</ul>
  </details>;
}
