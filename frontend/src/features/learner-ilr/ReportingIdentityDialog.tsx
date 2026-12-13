import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Pencil, ShieldCheck, UsersRound, X } from 'lucide-react';
import { fetchReportingBatchPreview, fetchReportingUlnSource } from './reportingAdminApi';
import styles from './ReportingIdentityDialog.module.css';

export type IdentityChanges = {
  postcode: string;
  uln: string;
  excluded: boolean;
  exclusionChanged: boolean;
  verification: { verified: boolean; verification_date: string | null; details: string };
  verificationChanged: boolean;
  reason: string;
};

export function ReportingIdentityDialog({ learnerId, year, reference, ukprn, postcode, uln, verification, canEditVerification,
  onClose, onSave, busy, error }: {
  learnerId: string; year: string; reference: string; ukprn: number | null;
  postcode: string; uln: string; verification: { verified: boolean; verification_date: string | null; details: string };
  canEditVerification: boolean; onClose: () => void;
  onSave: (changes: IdentityChanges) => Promise<void>; busy: boolean; error: string;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [deliveryPostcode, setDeliveryPostcode] = useState(postcode);
  const [editedUln, setEditedUln] = useState(uln);
  const [excluded, setExcluded] = useState(false);
  const [initialExcluded, setInitialExcluded] = useState(false);
  const [batchReady, setBatchReady] = useState(false);
  const [batchError, setBatchError] = useState('');
  const [sourceCanEdit, setSourceCanEdit] = useState(false);
  const [sourceError, setSourceError] = useState('');
  const [needsReason, setNeedsReason] = useState(false);
  const [reason, setReason] = useState('');
  const [idVerified, setIdVerified] = useState(verification.verified);
  const [verificationDate, setVerificationDate] = useState(verification.verification_date || '');
  const [verificationDetails, setVerificationDetails] = useState(verification.details);
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => { if (element?.open) element.close(); };
  }, []);
  useEffect(() => {
    let live = true;
    void fetchReportingBatchPreview(learnerId, year).then(preview => {
      if (!live) return;
      const decisions = preview.items.map(item => item.decision);
      if (decisions.some(item => item !== decisions[0]) ||
          preview.items.some(item => item.decision_scope === 'aim' || item.decision_scope === 'episode')) {
        setBatchError('Aim-specific inclusion decisions are in place. Review them in ILR Management.');
      } else {
        const current = decisions.length > 0 && decisions[0] === 'exclude';
        setExcluded(current); setInitialExcluded(current); setBatchReady(true);
      }
    }).catch(value => { if (live) setBatchError(value instanceof Error ? value.message : 'Batch inclusion is unavailable.'); });
    void fetchReportingUlnSource(learnerId).then(source => {
      if (!live) return;
      if (source.draft?.plr?.loadError) setSourceError('The authoritative PLR is unavailable.');
      else if ((source.draft?.plr?.uln || '') !== uln) setSourceError('The source ULN differs from this reporting revision. Review source changes first.');
      else if (source.meta?.canEditUln === true) setSourceCanEdit(true);
      else setSourceError('Only an authorized enrolment Admin can edit the ULN.');
    }).catch(() => { if (live) setSourceError('The authoritative ULN source is unavailable.'); });
    return () => { live = false; };
  }, [learnerId, year, uln]);

  const verificationChanged = idVerified !== verification.verified
    || (idVerified ? verificationDate : '') !== (verification.verification_date || '')
    || verificationDetails.trim() !== verification.details;
  const hasChanges = deliveryPostcode.trim().toUpperCase() !== postcode.trim().toUpperCase()
    || editedUln !== uln || excluded !== initialExcluded || verificationChanged;
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!hasChanges) { onClose(); return; }
    if (!needsReason) { setNeedsReason(true); return; }
    if (!reason.trim()) return;
    void onSave({ postcode: deliveryPostcode.trim().toUpperCase(), uln: editedUln,
      excluded, exclusionChanged: excluded !== initialExcluded,
      verification: { verified: idVerified, verification_date: idVerified ? verificationDate : null,
        details: verificationDetails.trim() }, verificationChanged, reason: reason.trim() });
  }
  return <dialog ref={dialog} aria-label="Edit Learner Admin identity" onCancel={onClose} className={styles.dialog}>
    <form onSubmit={submit}>
      <header className={styles.header}>
        <Pencil size={27} aria-hidden />
        <div><h2>Edit Learner Admin identity</h2>
          <p>Update administrative references and ID verification. Each saved change is recorded with its reason.</p></div>
        <button type="button" aria-label="Close" onClick={onClose}><X size={22} aria-hidden /></button>
      </header>
      <div className={styles.content}>
        <section className={styles.section}>
          <h3><UsersRound size={23} aria-hidden /> Learner reporting identity</h3>
          <div className={styles.sectionBody}>
            <div className={styles.grid}>
              <label>Qualification delivery location postcode <b>*</b>
                <input required maxLength={8} autoComplete="postal-code" value={deliveryPostcode}
                  onChange={event => setDeliveryPostcode(event.target.value)} /></label>
              <label>Learner reference number <b>*</b>
                <input readOnly aria-readonly="true" className={styles.readonly} value={reference} /></label>
              <label>ULN <b>*</b>
                <input required inputMode="numeric" pattern="[0-9]{10}" maxLength={10} value={editedUln}
                  readOnly={!sourceCanEdit} aria-readonly={!sourceCanEdit}
                  onChange={event => setEditedUln(event.target.value.replace(/[^0-9]/g, '').slice(0, 10))} /></label>
              <label>UKPRN <b>*</b>
                <input readOnly aria-readonly="true" className={styles.readonly} value={ukprn || ''} /></label>
            </div>
            {sourceError && <p role="status" className={styles.note}>{sourceError}</p>}
            <label className={styles.checkboxRow}><input type="checkbox" checked={excluded}
              disabled={!batchReady} onChange={event => setExcluded(event.target.checked)} />
              <span><strong>Exclude from batch</strong><small>Exclude this learner from diagnostic batches until an audited include decision is recorded.</small></span></label>
            {batchError && <p role="status" className={styles.note}>{batchError}</p>}
          </div>
        </section>
        <section className={styles.section}>
          <h3><ShieldCheck size={23} aria-hidden /> ID verification</h3>
          <div className={styles.sectionBody}>
            <div className={styles.grid}>
              <label className={styles.verificationCheck}>ID verified
                <span><input type="checkbox" disabled={!canEditVerification} checked={idVerified}
                  onChange={event => { setIdVerified(event.target.checked); if (!event.target.checked) setVerificationDate(''); }} /> Yes, the learner’s identity has been verified.</span></label>
              <label>ID verification date
                <input type="date" required={idVerified} disabled={!canEditVerification || !idVerified}
                  value={verificationDate} onChange={event => setVerificationDate(event.target.value)} /></label>
            </div>
            <label className={styles.details}>ID verification details
              <textarea required={idVerified} disabled={!canEditVerification} value={verificationDetails}
                onChange={event => setVerificationDetails(event.target.value)} /></label>
            {!canEditVerification && <p className={styles.note}>Only an authorised enrolment administrator can record an ID verification decision.</p>}
          </div>
        </section>
        {needsReason && <label className={styles.reason}>Reason and supporting evidence <b>*</b>
          <textarea required rows={2} value={reason} onChange={event => setReason(event.target.value)}
            placeholder="Explain the change and supporting evidence" /></label>}
        {error && <p role="alert" className={styles.error}>{error}</p>}
      </div>
      <footer className={styles.footer}><button type="button" onClick={onClose}>Cancel</button>
        <button type="submit" disabled={busy || (editedUln !== uln && !sourceCanEdit) || (excluded !== initialExcluded && !batchReady)}>
          {busy ? 'Saving…' : 'Save changes'}</button></footer>
    </form>
  </dialog>;
}
