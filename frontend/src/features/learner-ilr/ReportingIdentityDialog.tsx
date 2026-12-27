import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Database, Pencil, ShieldCheck, UsersRound, X } from 'lucide-react';
import { fetchIlrReleases } from '@/features/ilr-reference/api';
import { fetchReportingBatchPreview, fetchReportingUlnSource } from './reportingAdminApi';
import styles from './ReportingIdentityDialog.module.css';

export type IdentityChanges = {
  postcode: string;
  uln: string;
  batchDecision: 'include' | 'force' | 'exclude' | null;
  batchYear: string;
  inclusionChanged: boolean;
  verification: { verified: boolean; verification_date: string | null; details: string };
  verificationChanged: boolean;
  reason: string;
};

export function ReportingIdentityDialog({ entryUlnPermission, batchAvailable, learnerId, year, reference, ukprn, postcode, uln, verification, canEditVerification,
  onClose, onSave, busy, error }: {
  entryUlnPermission?: boolean; batchAvailable: boolean; learnerId: string; year: string; reference: string; ukprn: number | null;
  postcode: string; uln: string; verification: { verified: boolean; verification_date: string | null; details: string };
  canEditVerification: boolean; onClose: () => void;
  onSave: (changes: IdentityChanges) => Promise<void>; busy: boolean; error: string;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [deliveryPostcode, setDeliveryPostcode] = useState(postcode);
  const [editedUln, setEditedUln] = useState(uln);
  const [inclusion, setInclusion] = useState<'default' | 'force' | 'exclude'>('default');
  const [initialInclusion, setInitialInclusion] = useState<'default' | 'force' | 'exclude'>('default');
  const [selectedYear, setSelectedYear] = useState(year);
  const [initialYear, setInitialYear] = useState(year);
  const [supportedYears, setSupportedYears] = useState<string[]>([]);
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
    if (entryUlnPermission !== undefined) setSourceCanEdit(entryUlnPermission);
    let live = true;
    if (batchAvailable) void fetchReportingBatchPreview(learnerId, year).then(preview => {
      if (!live) return;
      const decisions = preview.items.map(item => item.decision);
      if (decisions.some(item => item !== decisions[0]) ||
          preview.items.some(item => item.decision_scope === 'aim' || item.decision_scope === 'episode')) {
        setBatchError('Aim-specific inclusion decisions are in place. Review them in ILR Management.');
      } else {
        const intent = preview.learner_intent ||
          (decisions.length > 0 && decisions[0] === 'exclude' ? 'exclude' : 'default');
        setInitialInclusion(intent);
        setInclusion(intent);
        const forceYear = intent === 'force' ? preview.force_collection_year || year : year;
        setSelectedYear(forceYear);
        setInitialYear(forceYear);
        setBatchReady(true);
      }
    }).catch(value => { if (live) setBatchError(value instanceof Error ? value.message : 'Batch inclusion is unavailable.'); });
    if (batchAvailable) void fetchIlrReleases().then(result => {
      if (live) setSupportedYears(result.releases.map(release => release.year));
    }).catch(() => { if (live) setBatchError('Supported collection years are unavailable.'); });
    if (entryUlnPermission === undefined) void fetchReportingUlnSource(learnerId).then(source => {
      if (!live) return;
      if (source.draft?.plr?.loadError) setSourceError('The authoritative PLR is unavailable.');
      else if ((source.draft?.plr?.uln || '') !== uln) setSourceError('The source ULN differs from this reporting revision. Review source changes first.');
      else if (source.meta?.canEditUln === true) setSourceCanEdit(true);
      else setSourceError('Only an authorized enrolment Admin can edit the ULN.');
    }).catch(() => { if (live) setSourceError('The authoritative ULN source is unavailable.'); });
    return () => { live = false; };
  }, [learnerId, year, uln, entryUlnPermission, batchAvailable]);

  const verificationChanged = idVerified !== verification.verified
    || (idVerified ? verificationDate : '') !== (verification.verification_date || '')
    || verificationDetails.trim() !== verification.details;
  const inclusionChanged = inclusion !== initialInclusion
    || (inclusion === 'force' && selectedYear !== initialYear);
  const hasChanges = deliveryPostcode.trim().toUpperCase() !== postcode.trim().toUpperCase()
    || editedUln !== uln || inclusionChanged || verificationChanged;
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!hasChanges) { onClose(); return; }
    if (!needsReason) { setNeedsReason(true); return; }
    if (!reason.trim()) return;
    if (inclusion === 'force' && !supportedYears.includes(selectedYear)) return;
    void onSave({ postcode: deliveryPostcode.trim().toUpperCase(), uln: editedUln,
      batchDecision: inclusionChanged ? (inclusion === 'default' ? 'include' : inclusion) : null,
      batchYear: inclusion === 'force' ? selectedYear : year,
      inclusionChanged,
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
              <label>Qualification delivery location postcode {entryUlnPermission === undefined && <b>*</b>}
                <input required={entryUlnPermission === undefined} maxLength={8} autoComplete="postal-code" value={deliveryPostcode}
                  onChange={event => setDeliveryPostcode(event.target.value)} /></label>
              <label>Learner reference number <b>*</b>
                <input readOnly aria-readonly="true" className={styles.readonly} value={reference} /></label>
              <label>ULN {entryUlnPermission === undefined && <b>*</b>}
                <input required={entryUlnPermission === undefined} inputMode="numeric" pattern="[0-9]{10}" maxLength={10} value={editedUln}
                  readOnly={!sourceCanEdit} aria-readonly={!sourceCanEdit}
                  onChange={event => setEditedUln(event.target.value.replace(/[^0-9]/g, '').slice(0, 10))} /></label>
              <label>UKPRN <b>*</b>
                <input readOnly aria-readonly="true" className={styles.readonly} value={ukprn || ''} /></label>
            </div>
            {sourceError && <p role="status" className={styles.note}>{sourceError}</p>}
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
        <section className={styles.section}>
          <h3><Database size={23} aria-hidden /> ILR Reporting &amp; Batch Settings</h3>
          <div className={styles.sectionBody}>
            <div className={styles.inclusionGroup}>
              <fieldset className={styles.inclusionChoices} disabled={!batchAvailable || !batchReady}>
                <legend>Batch inclusion</legend>
                <label className={styles.checkboxRow}><input type="radio" name="batch-inclusion" value="default"
                  checked={inclusion === 'default'}
                  onChange={() => setInclusion('default')} />
                  <span><strong>Normal Batch (default)</strong><small>Apply normal reporting eligibility.</small></span></label>
                <label className={styles.checkboxRow}><input type="radio" name="batch-inclusion" value="force"
                  checked={inclusion === 'force'} disabled={supportedYears.length === 0}
                  onChange={() => setInclusion('force')} />
                  <span><strong>Force Include in Batch</strong><small>Record explicit inclusion for this collection year. Validation and reporting obligations still apply.</small></span></label>
                {inclusion === 'force' && <label className={styles.yearLabel}>Schema Year
                  <select value={selectedYear} disabled={!batchReady} onChange={event => setSelectedYear(event.target.value)}>
                    {!supportedYears.includes(selectedYear) && <option value={selectedYear}>{selectedYear.replace('-', '–')}</option>}
                    {supportedYears.map(supported => <option key={supported} value={supported}>
                      {supported.replace('-', '–')}</option>)}
                  </select>
                </label>}
                <label className={styles.checkboxRow}><input type="radio" name="batch-inclusion" value="exclude"
                  checked={inclusion === 'exclude'}
                  onChange={() => setInclusion('exclude')} />
                  <span><strong>Exclude from Batch</strong><small>Exclude from every new batch; retain learner records and historical exports.</small></span></label>
              </fieldset>
              {inclusion !== 'force' && <p className={styles.currentYear}>Schema Year: <strong>{year.replace('-', '–')}</strong></p>}
              {inclusion === 'force' && <p className={styles.note}>This choice applies only to the selected reporting year. It does not move an episode or its records; a year without an eligible episode cannot be saved.</p>}
              {!batchAvailable && <p className={styles.note}>Open an editable ILR draft before changing batch selection.</p>}
              {batchAvailable && !supportedYears.includes(year) && <p className={styles.note}>This reporting profile has no supported collection-year schema for a batch decision.</p>}
            </div>
            {batchError && <p role="status" className={styles.note}>{batchError}</p>}
          </div>
        </section>
        {needsReason && <label className={styles.reason}>Reason and supporting evidence <b>*</b>
          <textarea required rows={2} value={reason} onChange={event => setReason(event.target.value)}
            placeholder="Explain the change and supporting evidence" /></label>}
        {error && <p role="alert" className={styles.error}>{error}</p>}
      </div>
      <footer className={styles.footer}><button type="button" onClick={onClose}>Cancel</button>
        <button type="submit" disabled={busy || (editedUln !== uln && !sourceCanEdit) || (inclusionChanged && !batchReady)}>
          {busy ? 'Saving…' : 'Save changes'}</button></footer>
    </form>
  </dialog>;
}
