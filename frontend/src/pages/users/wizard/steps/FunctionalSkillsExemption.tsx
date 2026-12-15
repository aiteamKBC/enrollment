import { useEffect, useState } from 'react';
import { Check, Download, Eye, FileText, Loader2, Trash2, Upload, X } from 'lucide-react';
import { RowsSkeleton } from '@/components/feature/Skeletons';
import { deleteEvidence, fetchEvidence, getEvidenceDownloadUrl, uploadEvidence, type EvidenceRecord } from '@/api/evidence';
import { functionalEvidenceSnapshot } from '../stepSnapshots';
import { updateFunctionalSkillsStatus, type FunctionalSkillsStatus } from '@/api/enrolmentUsers';
import type { LearnerKind } from '@/api/extendedIlr';
import { formatSystemTimestamp } from '@/lib/format';

interface Props {
  subject: 'english' | 'maths';
  persistedStatus: FunctionalSkillsStatus;
  learnerId: string;
  kind: LearnerKind;
  onSaved: (subject: Props['subject'], status: FunctionalSkillsStatus) => void;
}

export function FunctionalSkillsExemption({ subject, persistedStatus, learnerId, kind, onSaved }: Props) {
  const [statusSelection, setStatusSelection] = useState<FunctionalSkillsStatus | null>(null);
  const [savingStatus, setSavingStatus] = useState(false);
  const [uploading, setUploading] = useState(false);
  const sectionRef = `functional-skills:${subject}`;
  const [loadingFiles, setLoadingFiles] = useState(() => !functionalEvidenceSnapshot.peek(kind, learnerId, sectionRef));
  const [files, setFiles] = useState<EvidenceRecord[]>(() => functionalEvidenceSnapshot.peek(kind, learnerId, sectionRef) ?? []);
  const [verifiedEvidence, setVerifiedEvidence] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const draftStatus = statusSelection ?? persistedStatus;
  const statusRequiresEvidence = draftStatus === 'EXEMPT' || draftStatus === 'OPT_OUT';
  const approvedFiles = files.filter((file) => file.status === 'approved');
  const hasUnsavedStatus = draftStatus !== persistedStatus;

  useEffect(() => {
    let active = true;
    setLoadingFiles(!functionalEvidenceSnapshot.peek(kind, learnerId, sectionRef));
    setVerifiedEvidence(false);
    functionalEvidenceSnapshot.read(kind, learnerId, sectionRef, true)
      .then((next) => { if (active) { setFiles(next); setVerifiedEvidence(true); } })
      .catch(() => { if (active) setError('Could not load evidence.'); })
      .finally(() => { if (active) setLoadingFiles(false); });
    return () => { active = false; };
  }, [kind, learnerId, sectionRef]);

  const saveStatus = async () => {
    setError('');
    setSuccess('');
    if (!hasUnsavedStatus || !verifiedEvidence) return;
    if (statusRequiresEvidence && approvedFiles.length === 0) {
      setError(files.length > 0
        ? 'Evidence is still awaiting approval. Save this status after at least one file is approved.'
        : 'Upload at least one approved evidence file before saving this status.');
      return;
    }
    setSavingStatus(true);
    try {
      const evidenceIds = statusRequiresEvidence ? approvedFiles.map((file) => file.id) : [];
      await updateFunctionalSkillsStatus(learnerId, subject, draftStatus, evidenceIds);
      onSaved(subject, draftStatus);
      setStatusSelection(null);
      setSuccess('Status saved.');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save exemption status.');
    } finally {
      setSavingStatus(false);
    }
  };
  const onFile = async (file?: File) => {
    if (!file) return;
    setError('');
    setSuccess('');
    setUploading(true);
    try {
      await uploadEvidence(kind, learnerId, file, sectionRef);
      functionalEvidenceSnapshot.invalidate(kind, learnerId, sectionRef);
      setFiles(await fetchEvidence(kind, learnerId, { sectionRef }));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Upload failed.');
    } finally {
      setUploading(false);
    }
  };
  const onDelete = async (file: EvidenceRecord) => {
    if ((persistedStatus === 'EXEMPT' || persistedStatus === 'OPT_OUT') && approvedFiles.length === 1 && file.status === 'approved') {
      setError('Change the exemption status to Not Exempt or upload replacement evidence before deleting the last file.');
      return;
    }
    if (!window.confirm(`Delete ${file.filename}?`)) return;
    setError('');
    setSuccess('');
    setUploading(true);
    try {
      await deleteEvidence(kind, learnerId, file.id);
      functionalEvidenceSnapshot.invalidate(kind, learnerId, sectionRef);
      setFiles(await fetchEvidence(kind, learnerId, { sectionRef }));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not delete evidence.');
    } finally {
      setUploading(false);
    }
  };
  const openEvidence = async (file: EvidenceRecord, download: boolean) => {
    setError('');
    try {
      const url = await getEvidenceDownloadUrl(kind, learnerId, file.id);
      if (download) {
        const link = document.createElement('a');
        link.href = url;
        link.download = file.filename;
        link.click();
      } else {
        window.open(url, '_blank', 'noopener,noreferrer');
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not open evidence.');
    }
  };
  const formatDate = (value?: string | null) => value ? formatSystemTimestamp(value, { day: '2-digit', month: '2-digit', year: 'numeric' }) : '—';
  return (
    <div className="mt-4 border-t border-foreground-200/70 pt-3">
      <label className="block text-[11px] font-semibold uppercase tracking-wider text-foreground-400">Exemption status
        <select value={draftStatus} disabled={savingStatus} onChange={(e) => { setStatusSelection(e.target.value as FunctionalSkillsStatus); setError(''); setSuccess(''); }} className="mt-1 block rounded-lg border border-foreground-200 bg-background-50 px-2 py-1.5 text-[12px] normal-case tracking-normal text-foreground-800">
          <option value="EXEMPT">Exempt</option>
          <option value="NOT_EXEMPT">Not Exempt</option>
          <option value="OPT_OUT">Opt out</option>
        </select>
      </label>
      {hasUnsavedStatus && statusRequiresEvidence && approvedFiles.length === 0 && (
        <p className="mt-2 text-[11px] text-amber-700">{files.length > 0 ? 'Evidence is awaiting approval before this status can be saved.' : 'Add approved evidence before saving this status.'}</p>
      )}
      <div className="mt-4 border-t border-foreground-100 pt-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-[12px] font-semibold text-foreground-800">Supporting evidence {files.length > 1 && <span className="font-normal text-foreground-500">({files.length} files)</span>}</p>
          {statusRequiresEvidence && (
            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-primary-200 px-3 py-1.5 text-[12px] font-semibold text-primary-700 focus-within:ring-2 focus-within:ring-primary-500">
              <Upload size={13} aria-hidden="true" />{uploading ? 'Uploading…' : 'Add file'}
              <input type="file" className="sr-only" disabled={uploading || savingStatus}
                onChange={(e) => { void onFile(e.target.files?.[0]); e.currentTarget.value = ''; }} />
            </label>
          )}
        </div>
        {loadingFiles && <RowsSkeleton rows={2} avatar={false} className="mt-2" />}
        {!loadingFiles && !error && files.length === 0 && <p className="mt-2 text-[12px] text-foreground-500">No evidence uploaded</p>}
        {!loadingFiles && files.length > 0 && (
          <ul className="mt-2 space-y-2">
            {files.map((file) => (
              <li key={file.id} className="flex items-start gap-2 rounded-lg bg-background-100 px-2.5 py-2 text-[12px]">
                <FileText size={16} className="mt-0.5 shrink-0 text-primary-600" aria-hidden="true" />
                <div className="min-w-0 flex-1">
                  <p className="break-words font-medium text-foreground-800">{file.filename}</p>
                  <p className="text-[11px] text-foreground-500">Uploaded {formatDate(file.uploadedAt)}</p>
                </div>
                <div className="flex shrink-0 items-center gap-1">
                  <button type="button" title="View evidence" aria-label={`View ${file.filename}`}
                    className="rounded p-1 text-primary-600 hover:bg-primary-50" onClick={() => void openEvidence(file, false)}>
                    <Eye size={14} aria-hidden="true" />
                  </button>
                  <button type="button" title="Download evidence" aria-label={`Download ${file.filename}`}
                    className="rounded p-1 text-primary-600 hover:bg-primary-50" onClick={() => void openEvidence(file, true)}>
                    <Download size={14} aria-hidden="true" />
                  </button>
                  {file.canDelete !== false && (
                    <button type="button" title="Delete evidence" aria-label={`Delete ${file.filename}`} disabled={uploading || savingStatus || !verifiedEvidence}
                      className="rounded p-1 text-red-600 hover:bg-red-50 disabled:opacity-50" onClick={() => void onDelete(file)}>
                      <Trash2 size={14} aria-hidden="true" />
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
      {hasUnsavedStatus && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button type="button" className="inline-flex items-center gap-1.5 rounded-lg bg-primary-600 px-3 py-1.5 text-[12px] font-semibold text-white hover:bg-primary-700 disabled:cursor-not-allowed disabled:opacity-50"
            onClick={() => void saveStatus()} disabled={savingStatus || uploading || !verifiedEvidence || (statusRequiresEvidence && approvedFiles.length === 0)}>
            {savingStatus ? <Loader2 size={13} className="animate-spin" aria-hidden="true" /> : <Check size={13} aria-hidden="true" />}
            Save changes
          </button>
          <button type="button" className="inline-flex items-center gap-1.5 rounded-lg border border-foreground-200 px-3 py-1.5 text-[12px] font-semibold text-foreground-600 hover:bg-background-100"
            onClick={() => { setStatusSelection(null); setError(''); setSuccess(''); }} disabled={savingStatus}>
            <X size={13} aria-hidden="true" />Cancel
          </button>
        </div>
      )}
      {success && <p role="status" className="mt-2 text-[11px] text-emerald-700">{success}</p>}
      {error && <p role="alert" className="mt-2 text-[11px] text-red-700">{error}</p>}
    </div>
  );
}
