import { useEffect, useState, type ReactNode } from 'react';
import { AppIcon } from '@/components/feature/AppIcon';
import { DatePickerField } from '@/components/feature/DatePickerField';
import { useWizard } from "../WizardContext.helpers";
import { useToast } from "@/hooks/useToast.helpers";
import type { LearnerKind } from '@/api/extendedIlr';
import {
  deletePlrEvidence,
  getPlrEvidenceUrl,
  uploadPlrEvidence,
  type PlrEvidenceFile,
} from '@/api/plrEvidence';
import { plrEvidenceSnapshot } from '../stepSnapshots';
import type { PlrRecord } from '../../types';
import { Modal } from '../../components/Modal';
import { Pagination, inputClass, btnPrimary, btnSecondary, iconBtn } from '../../components/ui';
import { StepHeading } from './fields';
import { useText } from '../layout/textsContext';
import { PlrPdfPreview } from './PlrPdfPreview';
import { FieldError, invalidClass } from '../stepErrors';
import { OTHER, QUALIFICATION_TYPE_OPTIONS, SUBJECT_OPTIONS, joinChoice, splitChoice } from './plrText';
import styles from './Plr.module.css';

const ACCEPT = '.pdf,.png,.jpg,.jpeg,.doc,.docx';
const PAGE_SIZES = [5, 10, 20];

const newId = () =>
  typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `plr-${Date.now()}`;

const fmtDate = (iso?: string) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso ?? '');
  return m ? `${m[3]}/${m[2]}/${m[1]}` : '—';
};

/** Every entry's certificate/evidence files, loaded once for the step. */
function usePlrEvidence(kind: LearnerKind, learnerId: string) {
  const { error } = useToast();
  const [files, setFiles] = useState<PlrEvidenceFile[]>(() => plrEvidenceSnapshot.peek(kind, learnerId) ?? []);
  const [uploading, setUploading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    plrEvidenceSnapshot.read(kind, learnerId)
      .then((res) => { if (!cancelled) setFiles(res); })
      .catch((e) => { if (!cancelled) error('Could not load certificates', e instanceof Error ? e.message : 'Unexpected error'); });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, learnerId]);

  const upload = async (recordRef: string, picked: File[]): Promise<PlrEvidenceFile[]> => {
    const saved: PlrEvidenceFile[] = [];
    setUploading(true);
    try {
      for (const file of picked) {
        try {
          const f = await uploadPlrEvidence(kind, learnerId, recordRef, file);
          plrEvidenceSnapshot.invalidate(kind, learnerId);
          saved.push(f);
          setFiles((prev) => [...prev, f]);
        } catch (e) {
          error(`Could not upload ${file.name}`, e instanceof Error ? e.message : 'Unexpected error');
        }
      }
    } finally {
      setUploading(false);
    }
    return saved;
  };

  const remove = async (file: PlrEvidenceFile) => {
    try {
      await deletePlrEvidence(kind, learnerId, file.id);
      plrEvidenceSnapshot.invalidate(kind, learnerId);
      setFiles((prev) => prev.filter((f) => f.id !== file.id));
    } catch (e) {
      error(`Could not remove ${file.filename}`, e instanceof Error ? e.message : 'Unexpected error');
    }
  };

  const open = async (file: PlrEvidenceFile) => {
    try {
      window.open(await getPlrEvidenceUrl(kind, learnerId, file.id), '_blank', 'noopener');
    } catch (e) {
      error(`Could not open ${file.filename}`, e instanceof Error ? e.message : 'Unexpected error');
    }
  };

  return { files, uploading, upload, remove, open };
}

type Evidence = ReturnType<typeof usePlrEvidence>;

function Field({ label, required, error, children }: { label: string; required?: boolean; error?: string; children: ReactNode }) {
  return (
    <label className="block mb-3">
      <span className="block text-[12px] font-medium text-foreground-700 mb-1">
        {label}
        {required && <span aria-hidden="true" className="text-red-500 ml-0.5">*</span>}
      </span>
      {children}
      {error && <FieldError message={error} />}
    </label>
  );
}

interface FormState {
  qualificationType: string;
  qualificationTypeOther: string;
  placeOfStudy: string;
  subject: string;
  subjectOther: string;
  level: string;
  startDate: string;
  endDate: string;
  awardDate: string;
  credits: string;
  grade: string;
}

function toForm(r: PlrRecord): FormState {
  const q = splitChoice(r.qualificationType, QUALIFICATION_TYPE_OPTIONS);
  const s = splitChoice(r.subject, SUBJECT_OPTIONS);
  return {
    qualificationType: q.choice, qualificationTypeOther: q.other,
    placeOfStudy: r.placeOfStudy, subject: s.choice, subjectOther: s.other,
    level: r.level ?? '', startDate: r.startDate ?? '', endDate: r.endDate ?? '', awardDate: r.awardDate ?? '',
    credits: r.credits != null ? String(r.credits) : '', grade: r.grade,
  };
}

/** What still has to be filled in, keyed by form field. */
function formErrors(f: FormState, allowMissing = false): Partial<Record<keyof FormState, string>> {
  const out: Partial<Record<keyof FormState, string>> = {};
  const blank = (v: string) => v.trim() === '';
  if (!allowMissing && blank(f.qualificationType)) out.qualificationType = 'Please choose a qualification type.';
  else if (f.qualificationType === OTHER && blank(f.qualificationTypeOther)) out.qualificationTypeOther = 'Please specify the qualification type.';
  if (!allowMissing && blank(f.placeOfStudy)) out.placeOfStudy = 'Please enter the place of study.';
  if (!allowMissing && blank(f.subject)) out.subject = 'Please choose a subject.';
  else if (f.subject === OTHER && blank(f.subjectOther)) out.subjectOther = 'Please specify the subject.';
  if (!allowMissing && blank(f.level)) out.level = 'Please enter the level.';
  if (!allowMissing && blank(f.awardDate)) out.awardDate = 'Please enter the award date.';
  if (!allowMissing && blank(f.grade)) out.grade = 'Please enter the grade.';
  if (f.credits.trim() !== '' && !/^\d+$/.test(f.credits.trim())) out.credits = 'Credits must be a whole number.';
  return out;
}

function PlrForm({
  record,
  isNew,
  evidence,
  onSave,
  onClose,
}: {
  record: PlrRecord;
  isNew: boolean;
  evidence: Evidence;
  onSave: (r: PlrRecord) => void | Promise<void>;
  onClose: () => void;
}) {
  const { getStepState, setStepState, clearStepState } = useWizard();
  const formKey = `plr.form.${record.id}`;
  const [form, setForm] = useState<FormState>(() => getStepState<FormState>(formKey) ?? toForm(record));
  const [tried, setTried] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');
  // Files go to storage as soon as they are picked. Cancelling a new entry
  // takes back the ones picked for it, so nothing is left behind for an entry
  // that was never added.
  const [pickedHere, setPickedHere] = useState<PlrEvidenceFile[]>([]);
  const set = (patch: Partial<FormState>) => setForm((f) => {
    const next = { ...f, ...patch };
    setStepState(formKey, next);
    return next;
  });
  const allowMissing = !isNew && record.recordType === 'Imported';
  const errors = tried ? formErrors(form, allowMissing) : {};
  const files = evidence.files.filter((f) => f.recordRef === record.id);
  const control = (key: keyof FormState) => `${inputClass}${errors[key] ? invalidClass : ''}`;

  const cancel = () => {
    if (isNew) pickedHere.forEach((f) => void evidence.remove(f));
    clearStepState(formKey);
    onClose();
  };

  const save = async () => {
    setTried(true);
    if (Object.keys(formErrors(form, allowMissing)).length > 0 || saving) return;
    setSaving(true); setSaveError('');
    try { await onSave({
      ...record,
      qualificationType: joinChoice(form.qualificationType, form.qualificationTypeOther),
      placeOfStudy: form.placeOfStudy.trim(),
      subject: joinChoice(form.subject, form.subjectOther),
      level: form.level.trim(),
      startDate: form.startDate,
      endDate: form.endDate,
      awardDate: form.awardDate,
      credits: form.credits.trim() ? Number(form.credits.trim()) : record.recordType === 'Imported' ? null : 0,
      grade: form.grade.trim(),
    }); clearStepState(formKey); } catch (e) { setSaveError(e instanceof Error ? e.message : 'Could not save this record.'); }
    finally { setSaving(false); }
  };

  return (
    <Modal
      title={isNew ? 'Add PLR' : 'Edit PLR'}
      onClose={() => { if (!saving) cancel(); }}
      size="max-w-lg"
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" className={btnSecondary} onClick={cancel} disabled={saving}>Cancel</button>
          <button type="button" className={btnPrimary} onClick={() => void save()} disabled={evidence.uploading || saving}>Save</button>
        </div>
      }
    >
      {saveError && <p role="alert" className="mb-3 text-sm text-red-600">{saveError}</p>}
      <Field label="Qualification type" required={!allowMissing} error={errors.qualificationType}>
        <select value={form.qualificationType} onChange={(e) => set({ qualificationType: e.target.value })} aria-invalid={Boolean(errors.qualificationType) || undefined} className={`${control('qualificationType')} cursor-pointer`}>
          <option value="">Select…</option>
          {QUALIFICATION_TYPE_OPTIONS.map((o) => <option key={o} value={o}>{o}</option>)}
        </select>
      </Field>
      {form.qualificationType === OTHER && (
        <Field label="Please specify the qualification type" required error={errors.qualificationTypeOther}>
          <input value={form.qualificationTypeOther} onChange={(e) => set({ qualificationTypeOther: e.target.value })} className={control('qualificationTypeOther')} />
        </Field>
      )}
      <Field label="Place of Study" required={!allowMissing} error={errors.placeOfStudy}>
        <input value={form.placeOfStudy} onChange={(e) => set({ placeOfStudy: e.target.value })} className={control('placeOfStudy')} />
      </Field>
      <Field label="Subject" required={!allowMissing} error={errors.subject}>
        <select value={form.subject} onChange={(e) => set({ subject: e.target.value })} aria-invalid={Boolean(errors.subject) || undefined} className={`${control('subject')} cursor-pointer`}>
          <option value="">Select…</option>
          {SUBJECT_OPTIONS.map((o) => <option key={o} value={o}>{o}</option>)}
        </select>
      </Field>
      {form.subject === OTHER && (
        <Field label="Please specify the subject" required error={errors.subjectOther}>
          <input value={form.subjectOther} onChange={(e) => set({ subjectOther: e.target.value })} className={control('subjectOther')} />
        </Field>
      )}
      <Field label="Level" required={!allowMissing} error={errors.level}>
        <input value={form.level} onChange={(e) => set({ level: e.target.value })} className={control('level')} />
      </Field>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-x-3">
        <div className="mb-3"><DatePickerField label="Start date" value={form.startDate} onChange={value => set({ startDate: value })} /></div>
        <div className="mb-3"><DatePickerField label="End date" value={form.endDate} onChange={value => set({ endDate: value })} /></div>
        <div className="mb-3"><DatePickerField label="Award date" required={!allowMissing} error={errors.awardDate} value={form.awardDate} onChange={value => set({ awardDate: value })} /></div>
      </div>
      <Field label="Credits" error={errors.credits}>
        <input inputMode="numeric" value={form.credits} onChange={(e) => set({ credits: e.target.value })} className={control('credits')} />
      </Field>
      <Field label="Grade" required={!allowMissing} error={errors.grade}>
        <input value={form.grade} onChange={(e) => set({ grade: e.target.value })} className={control('grade')} />
      </Field>

      <div className="mb-1">
        <span className="block text-[12px] font-medium text-foreground-700 mb-1">Certificate/Evidence</span>
        {files.length > 0 && (
          <div className="divide-y divide-foreground-100 border border-foreground-100 rounded-lg mb-2">
            {files.map((f) => (
              <div key={f.id} className="flex items-center justify-between gap-3 px-3 py-2">
                <button type="button" onClick={() => void evidence.open(f)} className="text-[12px] text-primary-600 hover:underline inline-flex items-center gap-1.5 min-w-0 cursor-pointer">
                  <AppIcon className="ri-file-text-line shrink-0" /><span className="truncate">{f.filename}</span>
                </button>
                <button type="button" onClick={() => void evidence.remove(f)} aria-label={`Delete ${f.filename}`} className="text-red-500 hover:text-red-600 transition-smooth cursor-pointer shrink-0">
                  <AppIcon className="ri-delete-bin-line text-sm" />
                </button>
              </div>
            ))}
          </div>
        )}
        <label className={`relative inline-flex items-center gap-2 px-3 py-1.5 text-[12px] bg-background-100 text-foreground-600 rounded-lg border border-background-200 hover:bg-background-200 transition-smooth ${evidence.uploading ? 'opacity-60 pointer-events-none' : 'cursor-pointer'}`}>
          <AppIcon className={evidence.uploading ? 'ri-loader-4-line animate-spin' : 'ri-upload-2-line'} />
          {evidence.uploading ? 'Uploading…' : 'Select file…'}
          <input
            type="file"
            accept={ACCEPT}
            aria-label="Certificate/Evidence"
            disabled={evidence.uploading}
            className="sr-only"
            onChange={(e) => {
              const picked = Array.from(e.target.files ?? []);
              // Cleared so picking the same file again still fires onChange.
              e.target.value = '';
              void evidence.upload(record.id, picked).then((saved) => setPickedHere((prev) => [...prev, ...saved]));
            }}
          />
        </label>
      </div>
    </Modal>
  );
}

export default function Plr() {
  const { draft, setSection, userId, isCommercial, plrCheck, canEditUln, saveIlr, importPlrPdf,
    getStepState, setStepState, clearStepState, registerStepLeaveGuard, syncCvQualifications, cvQualificationsStatus } = useWizard();
  const t = useText();
  const plr = draft.plr;
  const kind: LearnerKind = isCommercial ? 'commercial' : 'apprenticeship';
  const evidence = usePlrEvidence(kind, userId);
  useEffect(() => {
    if (!plr.loadError) syncCvQualifications?.();
  }, [plr.loadError, syncCvQualifications]);
  const [page, setPage] = useState(1);
  const [perPage, setPerPage] = useState(PAGE_SIZES[0]);
  type Editing = { record: PlrRecord; isNew: boolean } | null;
  const [editing, setEditingState] = useState<Editing>(() => getStepState<Editing>('plr.editing') ?? null);
  const setEditing = (next: Editing) => {
    if (next) setStepState('plr.editing', next);
    else clearStepState('plr.editing');
    setEditingState(next);
  };
  const [removing, setRemoving] = useState<PlrRecord | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState('');
  useEffect(() => {
    if (!editing && !evidence.uploading && !deleting) return;
    return registerStepLeaveGuard('Save or cancel the open PLR record and wait for file operations before leaving.');
  }, [editing, evidence.uploading, deleting, registerStepLeaveGuard]);
  useEffect(() => {
    if (!editing && !evidence.uploading && !deleting) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [editing, evidence.uploading, deleting]);

  const setRecords = (records: PlrRecord[]) => { if (!plr.loadError) setSection('plr', { ...plr, records }); };
  const add = () =>
    setEditing({
      isNew: true,
      record: { id: newId(), placeOfStudy: '', qualificationType: '', subject: '', level: '', startDate: '', endDate: '', awardDate: '', credits: 0, grade: '', recordType: 'Manual' },
    });
  const save = async (r: PlrRecord) => {
    if (editing?.isNew) setRecords([...plr.records, r]);
    else if (canEditUln && editing) await saveIlr({ plrRecordChange: { action: 'edit', id: r.id, expected: editing.record, record: r } });
    else return;
    setEditing(null);
  };
  const remove = async () => {
    if (!removing || deleting || !canEditUln) return;
    setDeleting(true); setDeleteError('');
    try { await saveIlr({ plrRecordChange: { action: 'delete', id: removing.id, expected: removing } }); setRemoving(null); }
    catch (e) { setDeleteError(e instanceof Error ? e.message : 'Could not delete this record.'); }
    finally { setDeleting(false); }
  };

  if (plr.loadError) return (
    <div>
      <StepHeading title={t('block.plr.title')} />
      <p role="alert" className="mb-3 text-sm text-red-600">{plr.loadError}</p>
      <button type="button" className={btnSecondary} disabled={plrCheck?.checking} onClick={() => plrCheck?.refresh()}>
        {plrCheck?.checking ? 'Retrying…' : 'Retry'}
      </button>
    </div>
  );

  const total = plr.records.length;
  const totalPages = Math.max(1, Math.ceil(total / perPage));
  const current = Math.min(page, totalPages);
  const rows = plr.records.slice((current - 1) * perPage, current * perPage);
  const first = total === 0 ? 0 : (current - 1) * perPage + 1;
  const last = Math.min(current * perPage, total);

  return (
    <div className={styles.plr}>
      <StepHeading title={t('block.plr.title')} />
      <div className={styles.toolbar}>
        {canEditUln && <div className="flex min-w-0 items-center gap-3">
          <label htmlFor="plr-uln" className="text-sm font-medium">ULN</label>
          <input id="plr-uln" className={`${inputClass} max-w-44`} placeholder="Enter ULN" type="text"
            inputMode="numeric" maxLength={10} value={plr.uln} autoComplete="off"
            aria-invalid={Boolean(plr.uln && !/^[0-9]{10}$/.test(plr.uln)) || undefined}
            aria-describedby={plr.uln && !/^[0-9]{10}$/.test(plr.uln) ? 'plr-uln-error' : undefined}
            onChange={(e) => setSection('plr', { ...plr, uln: e.target.value.replace(/[^0-9]/g, '').slice(0, 10) })} />
        </div>}
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className={btnSecondary} onClick={add}>
            <AppIcon className="ri-add-line" />Add
          </button>
          {canEditUln && <PlrPdfPreview kind={kind} learnerId={userId} enteredUln={plr.uln} onImport={importPlrPdf} />}
        </div>
      </div>
      {cvQualificationsStatus === 'checking' && rows.length > 0 && <p role="status" className="mb-3 text-xs text-foreground-600">Checking your CV for qualifications…</p>}
      {cvQualificationsStatus === 'unreadable' && <p className="mb-3 text-xs text-foreground-600">CV qualifications could not be read. Upload a PDF or DOCX with selectable text, or add them manually.</p>}
      {cvQualificationsStatus === 'locked' && <p role="status" className="mb-3 text-xs text-foreground-600">The enrolment team can import qualifications from your CV after submission.</p>}
      {cvQualificationsStatus === 'name_unconfirmed' && <p role="status" className="mb-3 text-xs text-foreground-600">
        Name couldn’t be confirmed. {canEditUln ? 'Review the name in CV / Job Description before importing the qualifications.' : 'The enrolment team needs to confirm the name before the CV qualifications can be added.'}
      </p>}
      {cvQualificationsStatus === 'empty' && !plr.records.some(record => record.source === 'CV') &&
        <p role="status" className="mb-3 text-xs text-foreground-600">No qualifications were found in the current CV. You can add them manually.</p>}
      {cvQualificationsStatus === 'failed' && <div className="mb-3 flex flex-wrap items-center gap-2 text-xs text-foreground-600">
        <span role="status">CV qualifications could not be checked.</span>
        <button type="button" className={btnSecondary} onClick={() => syncCvQualifications?.()}>Retry CV check</button>
      </div>}
      {canEditUln && plr.uln && !/^[0-9]{10}$/.test(plr.uln) && <p id="plr-uln-error" className="mb-3 text-xs text-red-600">ULN must contain exactly 10 digits, or be left empty.</p>}

      <div className="overflow-hidden rounded-xl border border-foreground-200/70">
        <table role="table" aria-label={t('block.plr.title')} className={styles.table}>
          <thead role="rowgroup"><tr role="row">
            <th role="columnheader" scope="col" className={styles.subject}>Subject / Qualification Title</th>
            <th role="columnheader" scope="col" className={styles.institution}>Place of Study</th>
            <th role="columnheader" scope="col">Level</th>
            <th role="columnheader" scope="col">Award Date</th>
            <th role="columnheader" scope="col">Credits</th>
            <th role="columnheader" scope="col">Grade</th>
            <th role="columnheader" scope="col" className={styles.source}>Source</th>
            {canEditUln && <th role="columnheader" scope="col" className={styles.actionColumn}>Actions</th>}
          </tr></thead>
          <tbody role="rowgroup">
          {rows.length === 0 ? (
            <tr role="row">
              <td role="cell" colSpan={canEditUln ? 8 : 7} className={styles.empty}>
                {cvQualificationsStatus === 'checking' ? <span role="status">Checking your CV for qualifications…</span> : t('block.plr.empty')}
              </td>
            </tr>
          ) : (
            rows.map((r) => (
              <tr key={r.id} role="row">
                <td role="cell" className={styles.subject}>
                  <span className="font-semibold text-foreground-900">{r.subject?.trim() || '—'}</span>
                  {(r.source !== 'CV' || r.qualificationType?.trim()) &&
                    <span className={styles.detail}>{r.qualificationType?.trim() || '—'} · {r.recordType?.trim() || '—'}</span>}
                  {[r.sourceSection, r.completionStatus, r.outcomeStatus].some(Boolean) &&
                    <span className={styles.detail}>{[r.sourceSection, r.completionStatus, r.outcomeStatus].filter(Boolean).join(' · ')}</span>}
                </td>
                <td role="cell" className={styles.institution}><span className={styles.label} aria-hidden="true">Place of Study</span>{r.placeOfStudy?.trim() || '—'}</td>
                <td role="cell"><span className={styles.label} aria-hidden="true">Level</span>{r.level?.trim() || '—'}</td>
                <td role="cell" className={styles.awardDate}><span className={styles.label} aria-hidden="true">Award Date</span>{fmtDate(r.awardDate)}</td>
                <td role="cell" className="tabular-nums"><span className={styles.label} aria-hidden="true">Credits</span>{r.credits ?? '—'}</td>
                <td role="cell"><span className={styles.label} aria-hidden="true">Grade</span>{r.grade?.trim() || '—'}</td>
                <td role="cell" className={styles.source}>
                  <span className={styles.label} aria-hidden="true">Source</span>
                  {r.source || (r.recordType === 'Imported' ? 'PLR PDF' : r.recordType === 'Manual' ? 'Manual' : '—')}
                  {r.source === 'CV' && r.sourceFilename && <span className={styles.detail}>{r.sourceFilename}</span>}
                </td>
                {canEditUln && <td role="cell" className={styles.actionColumn}>
                  <div className={styles.actions}>
                    <button type="button" className={iconBtn} aria-label={`Edit ${r.subject || 'record'}`} onClick={() => setEditing({ record: r, isNew: false })}>
                      <AppIcon className="ri-pencil-line text-sm" />
                    </button>
                    <button type="button" className={`${iconBtn} !text-red-600`} aria-label={`Delete ${r.subject || 'record'}`} onClick={() => { setRemoving(r); setDeleteError(''); }}>
                      <AppIcon className="ri-delete-bin-line text-sm" />
                    </button>
                  </div>
                </td>}
              </tr>
            ))
          )}
          </tbody>
        </table>
        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-0 border-t border-foreground-100 px-3 pb-1">
          <div className="flex flex-wrap items-center gap-2">
            <Pagination page={current} totalPages={totalPages} onChange={setPage} />
            <select
              aria-label="Items per page"
              value={perPage}
              onChange={(e) => { setPerPage(Number(e.target.value)); setPage(1); }}
              className={`${inputClass} !w-auto !py-1 cursor-pointer`}
            >
              {PAGE_SIZES.map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
            <span className="text-[12px] text-foreground-500">items per page</span>
          </div>
          <span className="text-[12px] text-foreground-500">{first} - {last} of {total} items</span>
        </div>
      </div>

      {removing && <Modal title="Delete personal learning record" onClose={() => { if (!deleting) setRemoving(null); }} footer={<div className="flex justify-end gap-2">
        <button type="button" className={btnSecondary} disabled={deleting} onClick={() => setRemoving(null)}>Cancel</button>
        <button type="button" className={`${btnPrimary} !bg-red-600`} disabled={deleting} onClick={() => void remove()}>Delete</button>
      </div>}>
        <p>Are you sure you want to delete this personal learning record?</p>
        {deleteError && <p role="alert" className="mt-3 text-sm text-red-600">{deleteError}</p>}
      </Modal>}
      {editing && (
        <PlrForm
          key={editing.record.id}
          record={editing.record}
          isNew={editing.isNew}
          evidence={evidence}
          onSave={save}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  );
}
