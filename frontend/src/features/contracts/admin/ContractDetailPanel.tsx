import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { FileText, History, LockKeyhole, Mail } from 'lucide-react';
import { StatusBadge } from '@/pages/admin/_shared/AdminPage';
import { Modal } from '@/pages/users/components/Modal';
import { contractSigningUiEnabled } from '../featureFlags';
import type { Detail } from './ContractAdminPage';

export type ContractDocument = { kind: string; issueId: string | null; version: number | null; termsVersion: string | null; issuedAt: string | null; current: boolean };
type Props = {
  detail: Detail; documents: ContractDocument[] | null; documentsError?: string; preview: boolean; link: string;
  onAction: (path: string, payload: unknown, success: string) => Promise<void>;
  onAmend: (reason: string) => Promise<void>;
  onPreview: (url: string, label: string) => void;
};
const fmt = (value: string) => new Date(value).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' });
const shown = (value: unknown) => value == null || value === '' ? '—' : typeof value === 'object' ? JSON.stringify(value) : String(value);
const label = (value: string) => ({ correction_pending: 'Correction Pending', awaiting_employer_signature: 'Awaiting Employer Signature', awaiting_provider_signature: 'Awaiting Provider Signature', ready_to_issue: 'Awaiting Issue', completed: 'Completed', invited: 'Awaiting Employer', organisation: 'Organisation', employer_representative: 'Employer Representative' } as Record<string, string>)[value] || value.replaceAll(/[._]/g, ' ').replace(/\b\w/g, char => char.toUpperCase());
const tone = (value: string): 'ok' | 'warn' | 'bad' | 'neutral' => ['completed', 'applied', 'verified'].includes(value) ? 'ok' : ['pending', 'approved', 'correction_pending', 'awaiting_provider_signature'].includes(value) ? 'warn' : ['rejected', 'stale', 'revoked'].includes(value) ? 'bad' : 'neutral';
const active = (value: string) => ['pending', 'approved', 'stale'].includes(value);
const documentLabel = (item: ContractDocument) => item.kind === 'draft' ? 'Draft Contract' : item.kind === 'issued' ? item.current ? 'Issued Contract' : 'Revised / Historical Contract' : item.kind === 'employer' ? 'Employer Signed Copy' : 'Completed Signed Contract';

function ContractAmendment({ learnerName, preview, onAmend }: Pick<Props, 'preview' | 'onAmend'> & { learnerName: string }) {
  const trigger = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const close = () => { setOpen(false); setReason(''); setError(''); };
  const submit = async () => {
    const note = reason.trim();
    if (saving || !note) return;
    setSaving(true);
    setError('');
    try { await onAmend(note); close(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not start the amendment.'); }
    finally { setSaving(false); }
  };

  return <>
    <button ref={trigger} type="button" className="cos-admin-soft" aria-haspopup="dialog" disabled={preview} onClick={() => setOpen(true)}>
      Amend signed contract
    </button>
    {open && <Modal title="Amend signed contract" onClose={close} returnFocusRef={trigger} dismissible={!saving}
      className="cos-admin-draft-dialog" size="max-w-xl" footer={<>
        <button type="button" className="cos-admin-soft" disabled={saving} onClick={close}>Cancel</button>
        <button type="button" className="cos-admin-primary" disabled={saving || !reason.trim()} onClick={() => void submit()}>
          {saving ? 'Starting amendment…' : 'Start amendment'}
        </button>
      </>}>
      <p className="cos-admin-muted">Create an amendment draft linked to the signed agreement for {learnerName}.</p>
      <label className="cos-admin-note">Amendment reason
        <textarea rows={3} maxLength={2000} required value={reason} readOnly={saving} onChange={event => setReason(event.target.value)} />
      </label>
      {error && <p className="cos-admin-alert error" role="alert">{error}</p>}
    </Modal>}
  </>;
}

export function ContractDetailPanel({ detail, documents, documentsError, preview, link, onAction, onAmend, onPreview }: Props) {
  const [note, setNote] = useState('');
  const [edited, setEdited] = useState('');
  useEffect(() => { setNote(''); setEdited(''); }, [detail.id]);
  const corrections = detail.corrections.filter(item => active(item.status)).sort((a, b) => ({ pending: 0, approved: 1, stale: 2 }[a.status] ?? 3) - ({ pending: 0, approved: 1, stale: 2 }[b.status] ?? 3));
  const previous = detail.corrections.filter(item => !active(item.status));
  const latest = detail.invitations[0];
  const needsSensitiveReview = detail.corrections.some(item => item.sensitive && active(item.status));
  const programmeReview = (detail.conflicts || []).filter(item => item.field.startsWith('programme.')
    && item.action.startsWith('staff_review'));
  const identityReview = (detail.conflicts || []).some(item =>
    ['review_company_identity', 'review_contact_identity'].includes(item.action));
  const canInvite = ['draft', 'invited', 'ready_to_issue', 'awaiting_employer_signature'].includes(detail.status);
  const action = async (path: string, payload: unknown, success: string) => { await onAction(path, payload, success); setNote(''); setEdited(''); };
  return <div className="cos-admin-detail-content">
    <div className="cos-admin-card-head cos-admin-detail-head">
      <h2>Contract Overview</h2>
      {(!preview || detail.status === 'completed') && <div className="cos-admin-detail-actions">
        {!preview && <Link className="cos-admin-soft" to={`/users/${detail.learner.id}?tab=contract-of-services`}>Open learner profile</Link>}
        {detail.status === 'completed' && <ContractAmendment key={detail.id} learnerName={detail.learner.name} preview={preview} onAmend={onAmend} />}
      </div>}
    </div>
    <dl className="cos-admin-overview"><div><dt>Learner</dt><dd>{detail.learner.name}</dd></div><div><dt>Organisation</dt><dd>{detail.organisation.name}</dd></div><div><dt>Programme</dt><dd>{detail.programme.name || detail.programme.ref || 'Pending'}</dd></div><div><dt>Revision</dt><dd>{detail.revision}</dd></div></dl>
    <div className="cos-admin-detail-status"><StatusBadge status={label(detail.status)} tone={tone(detail.status)} /></div>
    {programmeReview.length ? <div className="cos-admin-alert warning"><div><strong>Programme Structure review required</strong>
      <p>Missing or unassigned: {programmeReview.map(item => label(item.field)).join(', ')}. Update the authoritative programme or cohort data before issuing a revised contract.</p>
      {!preview ? <Link to="/users/programme-structure">Open Programme Structure</Link> : null}</div></div> : null}

    <section className="cos-admin-detail-section"><h3>Correction Review {corrections.length ? <span className="cos-admin-count">{corrections.length} requiring attention</span> : null}</h3>
      {corrections.length ? corrections.map(item => <article className="cos-admin-correction" key={item.id}>
        <div className="cos-admin-card-head"><div><span className="cos-admin-kicker">Requested by: Employer Representative · {item.requestedBy || 'Verified contact'} · {fmt(item.requestedAt)}</span><h4>{label(item.field)}</h4></div><StatusBadge status={item.status === 'pending' ? 'Pending Review' : label(item.status)} tone={tone(item.status)} /></div>
        <div className="cos-admin-correction-values"><div><strong>Before</strong><p>{shown(item.original)}</p></div><div><strong>After</strong><p>{shown(item.proposed)}</p></div></div>
        <p><strong>Reason:</strong> {item.reason}</p>
        {item.status === 'pending' ? <><label className="cos-admin-note">Decision note<textarea value={note} onChange={event => setNote(event.target.value)} placeholder="Required decision rationale" /></label><label className="cos-admin-note">Edited proposal (for Edit & Resend)<input value={edited} onChange={event => setEdited(event.target.value)} placeholder={shown(item.proposed)} /></label><p className="cos-admin-muted">Approval records the decision. Update the canonical source record through the controlled staff workflow before using Apply &amp; Send. No invitation is sent by approval alone.</p><div className="cos-admin-actions"><button disabled={preview || !note.trim()} onClick={() => void action(`/admin/${detail.id}/corrections/${item.id}/`, { action: 'approve', note }, 'Correction approved. Reconcile the source, then use Apply & Send.')}>Approve</button><button disabled={preview || !note.trim()} onClick={() => void action(`/admin/${detail.id}/corrections/${item.id}/`, { action: 'reject', note }, 'Correction rejected.')}>Reject</button><button disabled={preview || !note.trim() || !edited.trim()} onClick={() => void action(`/admin/${detail.id}/corrections/${item.id}/`, { action: 'edit-and-resend', proposed: edited, note }, 'Edited proposal recorded.')}>Edit &amp; Resend</button></div></> : null}
        {item.status === 'approved' ? <><p className="cos-admin-muted">Update the canonical source through the staff workflow, then apply this approved correction.</p>{item.field === 'organisation.legal_entity' ? <><label className="cos-admin-note">Replacement note<textarea value={note} onChange={event => setNote(event.target.value)} /></label><button disabled={preview || !note.trim()} onClick={() => void action(`/admin/${detail.id}/corrections/${item.id}/`, { action: 'replace-legal-employer', note }, 'Replacement contract created.')}>Create replacement draft after reassignment</button></> : <button disabled={preview} onClick={() => void action(`/admin/${detail.id}/corrections/${item.id}/`, { action: 'apply-and-send', note }, 'Approved correction reconciled and invitation submitted.')}>Apply &amp; Send after source update</button>}</> : null}
        {item.status === 'stale' ? <><p className="cos-admin-muted">This request no longer matches the source record. Review it before closure.</p><label className="cos-admin-note">Closure note<textarea value={note} onChange={event => setNote(event.target.value)} /></label><button disabled={preview || !note.trim()} onClick={() => void action(`/admin/${detail.id}/corrections/${item.id}/`, { action: 'close-stale', note }, 'Stale request closed.')}>Close stale request</button></> : null}
      </article>) : <p className="cos-admin-muted">No correction requests currently require review.</p>}
      {detail.status === 'correction_pending' && !needsSensitiveReview ? <div className="cos-admin-action-block"><strong>Correction review is complete</strong><p className="cos-admin-muted">Resume this contract after confirming the resolved requests.</p><label className="cos-admin-note">Review note<textarea value={note} onChange={event => setNote(event.target.value)} /></label><button disabled={preview || !note.trim()} onClick={() => void action(`/admin/${detail.id}/resume/`, { note }, 'Contract resumed after correction review.')}>Resume contract</button></div> : null}
    </section>

    <section className="cos-admin-detail-section"><h3>Contract Documents</h3>
      {preview ? <p className="cos-admin-muted">Documents are available in the authenticated portal.</p>
        : documentsError ? <p className="cos-admin-alert error" role="alert">Could not load contract documents. {documentsError}</p>
        : documents === null ? <p className="cos-admin-muted" role="status">Loading contract documents…</p>
        : documents.length ? documents.map(item => { const url = `/enrolment_api/contracts/admin/${detail.id}/pdf/?kind=${item.kind}${item.issueId ? `&issueId=${item.issueId}` : ''}`; const name = documentLabel(item); return <div className="cos-admin-document" key={`${item.issueId}-${item.kind}`}><div><strong>{name}</strong><small>{item.issueId ? `Template v${item.version ?? '?'} · ${item.issuedAt ? fmt(item.issuedAt) : ''}` : 'Preview only · not issued'}</small></div><button type="button" onClick={() => onPreview(url, name)}>Preview</button><a href={url} download={`contract-${detail.id}-${item.kind}.pdf`}>Download</a></div>; })
        : <p className="cos-admin-muted">No PDF is available yet.</p>}
      {contractSigningUiEnabled && !preview && !detail.document && ['draft', 'invited', 'ready_to_issue'].includes(detail.status) ? <div className="cos-admin-action-block"><strong>Issue contract PDF</strong><p className="cos-admin-muted">The verified representative must review the issued PDF before signing. {detail.outstanding.length ? `${detail.outstanding.length} contract requirement${detail.outstanding.length === 1 ? '' : 's'} remain unresolved.` : !detail.invitations.some(item => item.status === 'verified') ? 'Employer representative verification is incomplete.' : ''}</p><button className="cos-admin-primary" disabled={detail.outstanding.length > 0 || !detail.invitations.some(item => item.status === 'verified')} onClick={() => void action(`/admin/${detail.id}/issue/`, { revision: detail.revision, invitationId: detail.invitations.find(item => item.status === 'verified')?.id }, 'Contract PDF issued and frozen.')}>Issue contract</button></div> : null}
    </section>

    <section className="cos-admin-detail-section"><h3>Invitation Management</h3><p className="cos-admin-muted">Signing stage: {label(detail.status)}</p>{latest ? <div className="cos-admin-history"><Mail size={16} /><div><strong>{latest.email}</strong><small>Latest invitation: {label(latest.status)} · {latest.lastSentAt ? `Sent ${fmt(latest.lastSentAt)}` : 'Not yet sent'}</small></div></div> : <p className="cos-admin-muted">No invitation has been created.</p>}
      {canInvite ? <div className="cos-admin-actions">{!latest || latest.delivery !== 'sent' ? <button disabled={preview} onClick={() => void action(`/admin/${detail.id}/invitation/`, { action: 'send' }, 'Invitation ready.')}>Send Invitation</button> : <button disabled={preview} onClick={() => void action(`/admin/${detail.id}/invitation/`, { action: 'resend' }, 'Invitation resent.')}>Resend Invitation</button>}</div> : null}
      {detail.status === 'awaiting_provider_signature' ? <Link className="cos-admin-inline" to={`/contract-provider/${detail.id}`}>Open provider countersignature →</Link> : null}
      {detail.signatures?.length ? <p className="cos-admin-muted">Signatures recorded: {detail.signatures.map(item => label(item.party)).join(', ')}.</p> : null}
      {link ? <div className="cos-admin-alert"><LockKeyhole size={16} /> One-time local review link: <a href={link} rel="noreferrer">Open invitation</a></div> : null}
    </section>

    <div className="cos-admin-additional"><h3>Additional Information</h3>
      <details><summary>Outstanding Requirements <span>{detail.outstanding.length}</span></summary>{detail.outstanding.length ? <ul>{detail.outstanding.map(value => <li key={value}>{label(value)}</li>)}</ul> : <p>No outstanding contract requirements.</p>}</details>
      <details><summary>Previous Correction Requests <span>{previous.length}</span></summary>{previous.length ? previous.map(item => <div className="cos-admin-history" key={item.id}><div><strong>{label(item.field)} · {label(item.status)}</strong><small>{shown(item.original)} → {shown(item.proposed)} · {fmt(item.requestedAt)}</small><small>{item.reason}{item.decisionNote ? ` · ${item.decisionNote}` : ''}</small></div></div>) : <p>No previous requests.</p>}</details>
      <details><summary>Invitation History <span>{detail.invitations.length}</span></summary>{detail.invitations.map(item => <div className="cos-admin-history" key={item.id}><Mail size={16} /><div><strong>{item.email} · {label(item.status)}</strong><small>Created {fmt(item.createdAt)} · expires {fmt(item.expiresAt)} · {item.attempts ?? 0} attempts</small></div></div>)}</details>
      <details><summary>Audit History <span>{detail.audit.length}</span></summary>{detail.audit.map(item => <div className="cos-admin-history" key={item.id}><History size={16} /><div><strong>{label(item.type)}</strong><small>{fmt(item.at)} · {item.actorEmail || 'System / staff'}</small></div></div>)}</details>
      <details><summary>Technical Details</summary><dl className="cos-admin-facts"><div><dt>Contract ID</dt><dd>{detail.id}</dd></div><div><dt>Learner ID</dt><dd>{detail.learner.id}</dd></div><div><dt>Issue ID</dt><dd>{detail.document?.issueId || '—'}</dd></div><div><dt>Issued SHA-256</dt><dd>{detail.document?.sha256 || '—'}</dd></div><div><dt>Final SHA-256</dt><dd>{detail.finalSha256 || '—'}</dd></div></dl>{detail.existingManager || identityReview ? <div className="cos-admin-review"><h4>Controlled staff review</h4><label className="cos-admin-note">Review note<textarea value={note} onChange={event => setNote(event.target.value)} /></label><div className="cos-admin-actions">{detail.existingManager ? <button disabled={preview || !note.trim()} onClick={() => void action(`/admin/${detail.id}/manager-review/`, { revision: detail.revision, note }, 'Line Manager change reviewed.')}>Approve manager change</button> : null}{identityReview ? <button disabled={preview || !note.trim()} onClick={() => void action(`/admin/${detail.id}/source-review/`, { revision: detail.revision, note }, 'Source identity reviewed.')}>Review source identity</button> : null}</div></div> : null}{detail.signatures?.map(item => <div className="cos-admin-history" key={item.party}><FileText size={16} /><div><strong>{label(item.party)} · {item.name}</strong><small>{item.verifiedEmail} · {fmt(item.signedAt)} · Terms {item.termsVersion}</small></div></div>)}</details>
    </div>
  </div>;
}
