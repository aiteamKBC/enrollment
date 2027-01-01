import { useEffect, useRef, useState, type ReactNode } from 'react';
import { AppIcon } from '@/components/feature/AppIcon';
import { RowsSkeleton } from '@/components/feature/Skeletons';
import { useWizard } from "../WizardContext.helpers";
import { useToast } from "@/hooks/useToast.helpers";
import type { LearnerKind } from '@/api/extendedIlr';
import {
  checkGcseDocument,
  confirmGcseDocumentName,
  deleteCvDocument,
  getCvDocumentUrl,
  uploadCvDocument,
  type CvDocKind,
  type CvDocument,
  type DocumentNames,
  type GcseResult,
  type GcseSubject,
} from '@/api/cvJobDocuments';
import { cvDocumentsSnapshot } from '../stepSnapshots';
import { Modal } from '../../components/Modal';
import { EmptyState, FieldRow, YesNoRadio, btnPrimary, btnSecondary, inputClass } from '../../components/ui';
import { LabeledInput, LabeledSelect, LabeledTextarea, StepHeading } from './fields';
import { FieldError } from '../stepErrors';
import { requiredMessage, useMissingCheck } from "../stepErrors.helpers";
import { CvJobText, fieldQualificationLabels, programmeField, UPLOADED_GCSE_CERTIFICATES } from './cvJobText';
import { StepItems, type ItemRenderer } from '../layout/StepItems';
import { useStepTitle } from '../layout/useLayout';
import { useText } from '../layout/textsContext';
import { TEXT_SLOTS } from '../layout/texts';

const ACCEPT = '.pdf,.png,.jpg,.jpeg,.doc,.docx';
const GCSE_SUBJECTS: Record<GcseSubject, string> = { 'gcse-english': 'English', 'gcse-maths': 'Maths' };
const GCSE_GRADES = ['9', '8', '7', '6', '5', '4', '3', '2', '1', 'A*', 'A', 'B', 'C', 'D', 'E', 'F', 'G', 'U'];

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mb-6">
      <h3 className="text-[14px] font-heading font-semibold text-foreground-800 border-b border-foreground-100 pb-1.5 mb-2">{title}</h3>
      {children}
    </section>
  );
}

/**
 * The step's uploads, loaded once for all four fields.
 *
 * Each file is sent to Azure as soon as it is picked (quarantine -> scan ->
 * approved) and recorded, with its blob path, on the learner's Wizard_Cv_Job
 * row — independently of the step's answers, which travel with the draft.
 */
function useCvDocuments(kind: LearnerKind, learnerId: string, syncCvQualifications?: (fileId?: string, force?: boolean) => void) {
  const { error } = useToast();
  const [docs, setDocs] = useState<CvDocument[]>(() => cvDocumentsSnapshot.peek(kind, learnerId) ?? []);
  const [loading, setLoading] = useState(() => !cvDocumentsSnapshot.peek(kind, learnerId));
  const [ready, setReady] = useState(() => Boolean(cvDocumentsSnapshot.peek(kind, learnerId)));
  const [uploading, setUploading] = useState<CvDocKind[]>([]);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [checkingIds, setCheckingIds] = useState(() =>
    (cvDocumentsSnapshot.peek(kind, learnerId) ?? []).filter(doc => doc.gcseCheckPending).map(doc => doc.id));

  useEffect(() => {
    let cancelled = false;
    const cached = cvDocumentsSnapshot.peek(kind, learnerId);
    setDocs(cached ?? []);
    setReady(Boolean(cached));
    setLoading(!cached);
    setCheckingIds((cached ?? []).filter(doc => doc.gcseCheckPending).map(doc => doc.id));

    async function loadDocuments() {
      let saved: CvDocument[];
      try {
        saved = await cvDocumentsSnapshot.read(kind, learnerId);
      } catch (e) {
        if (!cancelled) {
          setLoading(false);
          setCheckingIds([]);
          error('Could not load your documents', e instanceof Error ? e.message : 'Unexpected error');
        }
        return;
      }
      if (cancelled) return;
      const pending = saved.filter((doc): doc is CvDocument & { docKind: GcseSubject } =>
        Boolean(doc.gcseCheckPending) && (doc.docKind === 'gcse-english' || doc.docKind === 'gcse-maths'));
      setCheckingIds(pending.map(doc => doc.id));
      setDocs(saved);
      setReady(true);
      setLoading(false);

      await Promise.all(pending.map(async doc => {
        try {
          const checked = await checkGcseDocument(kind, learnerId, doc.id);
          cvDocumentsSnapshot.invalidate(kind, learnerId);
          if (!cancelled) setDocs(items => items.map(item => item.id === checked.id ? checked : item));
        } catch {
          cvDocumentsSnapshot.invalidate(kind, learnerId);
          if (!cancelled) setDocs(items => items.map(item => item.id === doc.id ? {
            ...item, gcseCheckPending: false,
            gcseResults: { [doc.docKind]: { status: 'review', reason: 'ai_unavailable', method: 'ai' } },
          } : item));
        } finally {
          if (!cancelled) setCheckingIds(ids => ids.filter(id => id !== doc.id));
        }
      }));
    }

    void loadDocuments();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, learnerId]);

  const upload = async (docKind: CvDocKind, files: File[]) => {
    if (files.length === 0) return;
    setUploading(kinds => [...kinds, docKind]);
    try {
      // One at a time, so a refused file is reported by name and the rest still go.
      for (const file of files) {
        try {
          const saved = await uploadCvDocument(kind, learnerId, docKind, file);
          cvDocumentsSnapshot.invalidate(kind, learnerId);
          setDocs((prev) => [...prev, saved]);
          if (docKind === 'cv') syncCvQualifications?.(saved.id);
        } catch (e) {
          error(`Could not upload ${file.name}`, e instanceof Error ? e.message : 'Unexpected error');
        }
      }
    } finally {
      setUploading(kinds => kinds.filter(key => key !== docKind));
    }
  };

  const remove = async (doc: CvDocument, subject?: GcseSubject) => {
    setBusyId(doc.id);
    try {
      const remaining = await deleteCvDocument(kind, learnerId, doc.id, subject);
      cvDocumentsSnapshot.invalidate(kind, learnerId);
      setDocs(items => remaining ? items.map(item => item.id === doc.id ? remaining : item)
        : items.filter(item => item.id !== doc.id));
      if (doc.docKind === 'cv') syncCvQualifications?.(undefined, true);
    } finally {
      setBusyId(null);
    }
  };

  const open = async (doc: CvDocument) => {
    setBusyId(doc.id);
    try {
      window.open(await getCvDocumentUrl(kind, learnerId, doc.id), '_blank', 'noopener');
    } catch (e) {
      error(`Could not open ${doc.filename}`, e instanceof Error ? e.message : 'Unexpected error');
    } finally {
      setBusyId(null);
    }
  };

  const confirmName = async (doc: CvDocument, grades: Partial<Record<GcseSubject, string>>) => {
    setBusyId(doc.id);
    try {
      const confirmed = await confirmGcseDocumentName(kind, learnerId, doc.id, grades);
      cvDocumentsSnapshot.invalidate(kind, learnerId);
      setDocs(items => items.map(item => item.id === confirmed.id ? confirmed : item));
    } catch (e) {
      error('Could not confirm the GCSE result', e instanceof Error ? e.message : 'Unexpected error');
    } finally {
      setBusyId(null);
    }
  };

  return { docs, loading, ready, uploading, busyId, checkingIds, upload, remove, open, confirmName };
}

type CvDocs = ReturnType<typeof useCvDocuments>;

const GCSE_PRIORITY = { wrong_document: 0, below_grade: 1, review: 2, reported: 3, accepted: 4 } as const;

function gcseResult(doc: CvDocument, subject: GcseSubject): GcseResult | undefined {
  if (doc.approved === false) return undefined;
  return doc.gcseResults?.[subject] ?? (doc.docKind === subject ? { status: 'review' } : undefined);
}

function bestGcseResult(documents: CvDocument[], subject: GcseSubject): GcseResult | undefined {
  let best: GcseResult | undefined;
  for (const doc of documents) {
    const result = gcseResult(doc, subject);
    if (result && (!best || GCSE_PRIORITY[result.status] > GCSE_PRIORITY[best.status])) best = result;
  }
  return best;
}

function GcseResultMessage({ subject, result, canRetry }: { subject: GcseSubject; result: GcseResult; canRetry?: boolean }) {
  const name = GCSE_SUBJECTS[subject];
  const grade = `${result.subject ?? name} · Grade ${result.grade}${result.level != null ? ` · Level ${result.level}` : ''}`;
  if (result.status === 'accepted') return <p className="text-[12px] font-medium text-foreground-800">
    {result.subject ?? name}{result.level != null && ` · Level ${result.level}`}
  </p>;
  if (result.status === 'reported') return <p className="text-[12px] font-medium text-foreground-800">{grade}</p>;
  if (result.status === 'below_grade') return <FieldError message={`Grade ${result.grade} is below 4/C. Upload a qualifying result or choose No.`} />;
  if (result.status === 'wrong_document') return <FieldError message={`No ${name} GCSE found. Upload your ${name} certificate.`} />;
  if (result.reason === 'ai_unavailable') return <FieldError message={canRetry
    ? 'The check didn’t finish. Refresh to try again.' : 'The check didn’t finish. Upload the certificate again.'} />;
  if (result.reason === 'name_unconfirmed') return <FieldError message={result.grade
    ? `${grade}. Name couldn’t be confirmed.` : 'Name couldn’t be confirmed. Upload the correct document.'} />;
  if (result.reason === 'certificate_details_unclear' && result.grade) return <FieldError message={`${grade}. Certificate details unclear.`} />;
  return <FieldError message="Certificate details unclear. Upload a clearer copy." />;
}

function GcseChecking() {
  return <span className="inline-flex items-center gap-2 text-[12px] font-medium text-foreground-700" role="status">
    <AppIcon className="ri-loader-4-line text-primary-600 motion-safe:animate-spin" aria-hidden="true" />
    Checking certificate…
  </span>;
}

const nameConfirmButton = 'rounded-lg border border-primary-200 px-3 py-1.5 font-medium text-primary-700 hover:bg-primary-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-500';

function DocumentNameComparison({ names }: { names: DocumentNames }) {
  return <dl className="space-y-0.5 break-words">
    <div><dt className="inline text-foreground-600">Name read from document: </dt>
      <dd className="inline font-medium">{names.detectedName || 'Not readable'}</dd></div>
    <div><dt className="inline text-foreground-600">Name in learner record: </dt>
      <dd className="inline font-medium">{names.learnerName || 'No name on record'}</dd></div>
  </dl>;
}

function CvNameConfirmation({ doc }: { doc: CvDocument }) {
  const { cvNameChecks, confirmCvName } = useWizard();
  const check = cvNameChecks?.[doc.id] ?? doc;
  const names = check.cvNameReview;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  if (!check.cvNameUnconfirmed) return null;

  const confirm = async () => {
    if (!names || !confirmCvName || busy) return;
    setBusy(true);
    setError('');
    try {
      await confirmCvName(doc.id, names.reviewId);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not confirm the CV name.');
    } finally {
      setBusy(false);
    }
  };
  return <div className="space-y-2 text-[12px] text-foreground-800">
    <FieldError message="Name couldn’t be confirmed." />
    {names && confirmCvName && <>
      <DocumentNameComparison names={names} />
      <button type="button" className={nameConfirmButton} disabled={busy} onClick={() => void confirm()}>
        {busy ? 'Confirming…' : 'Confirm'}
      </button>
    </>}
    {error && <p role="alert" className="text-red-700">{error}</p>}
  </div>;
}

function GcseNameConfirmation({ doc, subject, store }: { doc: CvDocument; subject: GcseSubject; store: CvDocs }) {
  const [open, setOpen] = useState(false);
  const [grade, setGrade] = useState('');
  const names = doc.gcseNameReview;
  const result = doc.gcseResults?.[subject];
  if (!names || result?.status !== 'review' || result.reason !== 'name_unconfirmed' || !result.grade) return null;
  const busy = store.busyId === doc.id;
  const selectedGrade = grade || result.grade;

  return (
    <div className="space-y-2 text-[12px] text-foreground-800">
      <DocumentNameComparison names={names} />
      {!open && <button type="button" aria-expanded={false} disabled={busy} onClick={() => setOpen(true)}
        className={nameConfirmButton}>
        Confirm
      </button>}
      {open && <fieldset disabled={busy} className="space-y-2 rounded-lg border border-foreground-100 p-3">
        <legend className="px-1 font-medium">Confirm the name and grade</legend>
        <label className="block space-y-1">
          <span className="font-medium">{result.subject ?? GCSE_SUBJECTS[subject]} grade</span>
          <select className={`${inputClass} w-full`} value={selectedGrade} onChange={event => setGrade(event.target.value)}>
            {GCSE_GRADES.map(value => <option key={value} value={value}>{value}</option>)}
          </select>
        </label>
        <div className="flex flex-wrap items-center gap-3">
          <button type="button" className="rounded-lg bg-primary-700 px-3 py-1.5 font-medium text-white hover:bg-primary-800 disabled:opacity-60"
            onClick={() => void store.confirmName(doc, { [subject]: selectedGrade })}>
            {busy ? 'Confirming…' : 'Confirm grade'}
          </button>
          <button type="button" className="text-foreground-700 hover:underline" onClick={() => setOpen(false)}>Cancel</button>
        </div>
      </fieldset>}
    </div>
  );
}

function DocumentField({ label, docKind, store, required = false }: {
  label: string; docKind: CvDocKind; store: CvDocs; required?: boolean;
}) {
  const [pendingRemoval, setPendingRemoval] = useState<CvDocument | null>(null);
  const [removeError, setRemoveError] = useState('');
  const gcse = docKind === 'gcse-english' || docKind === 'gcse-maths' ? docKind : null;
  const files = store.docs.filter((d) => d.docKind === docKind || (gcse && gcseResult(d, gcse)));
  const uploading = store.uploading.includes(docKind);
  const disabled = store.loading || uploading;
  const removing = pendingRemoval !== null && store.busyId === pendingRemoval.id;
  const confirmRemoval = async () => {
    if (!pendingRemoval || removing) return;
    setRemoveError('');
    try {
      await store.remove(pendingRemoval, gcse ?? undefined);
      setPendingRemoval(null);
    } catch (e) {
      setRemoveError(e instanceof Error ? e.message : 'The file could not be removed. Please try again.');
    }
  };
  return (
    <FieldRow label={label} required={required}>
      <div className="space-y-2">
        {store.loading ? (
          <RowsSkeleton rows={2} avatar={false} />
        ) : files.length > 0 && (
          <div className="divide-y divide-foreground-100 border border-foreground-100 rounded-lg">
            {files.map((f) => {
              const result = gcse ? gcseResult(f, gcse) : undefined;
              const checking = store.checkingIds.includes(f.id);
              return (
              <div key={f.id} className="space-y-1 px-3 py-2">
                <div className="flex items-center justify-between gap-3">
                  <button type="button" onClick={() => void store.open(f)} disabled={store.busyId === f.id}
                    className="text-[12px] text-primary-600 hover:underline inline-flex items-center gap-1.5 min-w-0 cursor-pointer disabled:opacity-60">
                    <AppIcon className="ri-file-text-line shrink-0" />
                    <span className="truncate">{f.filename}</span>
                  </button>
                  <button type="button" onClick={() => { setRemoveError(''); setPendingRemoval(f); }} disabled={store.busyId === f.id || checking}
                    aria-label={gcse ? `Remove ${f.filename} from ${GCSE_SUBJECTS[gcse]} evidence` : `Delete ${f.filename}`}
                    className="text-red-500 hover:text-red-600 transition-smooth cursor-pointer shrink-0 disabled:opacity-60">
                    <AppIcon className="ri-delete-bin-line text-sm" />
                  </button>
                </div>
                {gcse && (checking ? <GcseChecking /> : result && <div role="status">
                  <GcseResultMessage subject={gcse} result={result} canRetry={f.gcseCheckPending} />
                </div>)}
                {gcse && !checking && f.gcseNameReview &&
                  <GcseNameConfirmation doc={f} subject={gcse} store={store} />}
                {docKind === 'cv' && <CvNameConfirmation doc={f} />}
              </div>
              );
            })}
          </div>
        )}
        {gcse && uploading ? <div className="px-3 py-2"><GcseChecking /></div> :
        <label className={`relative inline-flex items-center gap-2 px-3 py-1.5 text-[12px] bg-background-100 text-foreground-600 rounded-lg border border-background-200 hover:bg-background-200 transition-smooth ${disabled ? 'opacity-60 pointer-events-none' : 'cursor-pointer'}`}>
          <AppIcon className={uploading ? 'ri-loader-4-line animate-spin' : 'ri-upload-2-line'} />
          {uploading ? 'Uploading…' : 'Select file…'}
          <input
            type="file"
            accept={gcse ? '.pdf,.png,.jpg,.jpeg' : ACCEPT}
            disabled={disabled}
            aria-label={label}
            className="sr-only"
            onChange={(e) => {
              const picked = Array.from(e.target.files ?? []);
              // Cleared so picking the same file again still fires onChange.
              e.target.value = '';
              void store.upload(docKind, picked);
            }}
          />
        </label>}
        {pendingRemoval && <Modal title={gcse ? `Remove ${GCSE_SUBJECTS[gcse]} GCSE evidence?` : 'Delete document?'}
          size="max-w-md" dismissible={!removing} onClose={() => setPendingRemoval(null)}
          footer={<>
            <button type="button" className={btnSecondary} disabled={removing} onClick={() => setPendingRemoval(null)}>Cancel</button>
            <button type="button" className={`${btnPrimary} !bg-red-700 hover:!bg-red-800`} disabled={removing} onClick={() => void confirmRemoval()}>
              {removing ? 'Removing…' : gcse ? 'Remove evidence' : 'Delete file'}
            </button>
          </>}>
          <p className="break-words text-sm text-foreground-800">
            <strong className="font-semibold"><bdi>{pendingRemoval.filename}</bdi></strong>
            {gcse ? ` will be removed from the ${GCSE_SUBJECTS[gcse]} evidence field.` : ' will be deleted from this step.'}
          </p>
          {docKind === 'cv' && <p className="mt-2 text-sm text-foreground-700">The PLR will use the most recent CV still on file.</p>}
          {removeError && <p role="alert" className="mt-3 text-sm text-red-700">{removeError}</p>}
        </Modal>}
      </div>
    </FieldRow>
  );
}

export default function CvJob() {
  const { draft, setSection, board, userId, isCommercial, layout, suitability, readOnly, registerStepLeaveGuard, syncCvQualifications, cvAnswerFeedback, cvAnswersChecking, reviewCvAnswer } = useWizard();
  const cv = draft.cvJob;
  const set = (patch: Partial<typeof cv>) => setSection('cvJob', { ...cv, ...patch });
  const kind: LearnerKind = isCommercial ? 'commercial' : 'apprenticeship';
  const store = useCvDocuments(kind, userId, syncCvQualifications);
  const cvCheckedOnEntry = useRef('');
  useEffect(() => {
    const key = `${kind}/${userId}`;
    if (!store.ready || cvCheckedOnEntry.current === key) return;
    cvCheckedOnEntry.current = key;
    const latestCv = [...store.docs].reverse().find(doc => doc.docKind === 'cv');
    if (latestCv) syncCvQualifications?.(latestCv.id);
  }, [kind, userId, store.ready, store.docs, syncCvQualifications]);
  const has = (docKind: CvDocKind) => store.docs.some((d) => d.docKind === docKind && d.approved !== false);
  const english = bestGcseResult(store.docs, 'gcse-english');
  const maths = bestGcseResult(store.docs, 'gcse-maths');
  const englishEvidenceMissing = cv.gcseEnglish === true && !english;
  const mathsEvidenceMissing = cv.gcseMaths === true && !maths;
  const bothAccepted = cv.gcseEnglish === true && cv.gcseMaths === true &&
    english?.status === 'accepted' && maths?.status === 'accepted';
  const uploadingEnglish = store.uploading.includes('gcse-english');
  const uploadingMaths = store.uploading.includes('gcse-maths');
  const checkingGcse = store.checkingIds.length > 0 || uploadingEnglish || uploadingMaths;
  const currentChoice = cv.functionalSkillsEnrol ?? '';
  const certificateChoice = bothAccepted ? UPLOADED_GCSE_CERTIFICATES
    : currentChoice === UPLOADED_GCSE_CERTIFICATES ? '' : currentChoice;
  useEffect(() => {
    if (!readOnly && store.ready && !checkingGcse && currentChoice !== certificateChoice) {
      setSection('cvJob', { ...cv, functionalSkillsEnrol: certificateChoice });
    }
  }, [readOnly, store.ready, checkingGcse, currentChoice, certificateChoice, setSection, cv]);

  const gcseGuard = (subject: string, result: GcseResult | undefined) => {
    if (!result) return `Upload and save your ${subject} GCSE evidence before continuing.`;
    if (result.status === 'wrong_document') return `Upload your correct ${subject} GCSE evidence before continuing.`;
    if (result.status === 'below_grade') return `Upload a qualifying ${subject} GCSE result, or choose No for ${subject}.`;
    if (result.status === 'review') return `Upload a clear copy of your ${subject} GCSE certificate before continuing.`;
    return '';
  };
  const anyGcse = cv.gcseEnglish === true || cv.gcseMaths === true;
  const guardMessage = !anyGcse ? '' : checkingGcse || store.loading ? 'Wait while we check your GCSE evidence.'
    : !store.ready ? 'Refresh the page to check your saved GCSE evidence.'
    : [cv.gcseEnglish === true && gcseGuard('English', english), cv.gcseMaths === true && gcseGuard('Maths', maths)].filter(Boolean).join(' ');
  useEffect(() => {
    if (readOnly || !guardMessage || typeof registerStepLeaveGuard !== 'function') return;
    return registerStepLeaveGuard(guardMessage, false);
  }, [readOnly, guardMessage, registerStepLeaveGuard]);
  const t = useText();
  const gcseNote = t('cv.h.gcse.note');
  // The field questions name the learner's programme field. Edited wording
  // marks the spot with {field}; the standard wording keeps its own phrasing,
  // including the neutral one for programmes without a field.
  const standardField = fieldQualificationLabels(board.programme?.name);
  const field = programmeField(board.programme?.name) ?? 'your programme';
  const fieldText = (key: string, standard: string) => {
    const text = t(key);
    return text === TEXT_SLOTS[key]?.default ? standard : text.split('{field}').join(field);
  };
  const assessmentPathway = suitability?.status === 'SUBMITTED' ? suitability.state?.pathway : undefined;
  const assessmentQualificationLabel = assessmentPathway === 'marketing' ? 'Do you have any marketing qualifications?'
    : assessmentPathway === 'project-controls' ? 'Do you have any project management qualifications?' : undefined;
  const fieldLabels = {
    hasFieldQualification: assessmentQualificationLabel ?? (layout?.programmeSuitability?.enabled
      ? fieldQualificationLabels().hasFieldQualification : fieldText('cv.fieldQualification.label', standardField.hasFieldQualification)),
    highestFieldQualification: fieldText('cv.fieldQualification.named', standardField.highestFieldQualification),
  };

  // Red rows once Next is pressed with them unanswered.
  const missing = useMissingCheck();
  const yn = (key: string) => (missing(key) ? requiredMessage('', 'choose') : undefined);
  const title = useStepTitle('cv-job', 'CV/Job Description');
  const answerReviewProps = (key: keyof typeof cv) => ({
    onBlur: reviewCvAnswer ? () => reviewCvAnswer(key) : undefined,
    feedback: cvAnswerFeedback?.[key],
    checking: cvAnswersChecking?.has(key),
  });

  // One renderer per item in layout/registry.ts; the layout decides order,
  // which are shown and which are required.
  const renderers: Record<string, ItemRenderer> = {
    'cv.h.understanding': ({ children }) => <Section title={t('cv.h.understanding.title')}>{children}</Section>,
    'cv.programmeUnderstanding': ({ required }) => <LabeledTextarea required={required} layout="long" label={t('cv.programmeUnderstanding.label')} missingKey="Understanding of the programme" {...answerReviewProps('programmeUnderstanding')} value={cv.programmeUnderstanding ?? ''} onChange={(v) => set({ programmeUnderstanding: v })} />,
    'cv.careerProgression': ({ required }) => <LabeledTextarea required={required} layout="long" label={t('cv.careerProgression.label')} rows={5} missingKey="Career progression" {...answerReviewProps('careerProgression')} value={cv.careerProgression ?? ''} onChange={(v) => set({ careerProgression: v })} />,
    'cv.jobRoleRelevance': ({ required }) => <LabeledTextarea required={required} layout="long" label={t('cv.jobRoleRelevance.label')} rows={4} missingKey="Job role and the programme" {...answerReviewProps('jobRoleRelevance')} value={cv.jobRoleRelevance ?? ''} onChange={(v) => set({ jobRoleRelevance: v })} />,
    'cv.h.experience': ({ children }) => (
      <Section title={t('cv.h.experience.title')}>
        <p className="text-[12px] text-foreground-500 mb-3 leading-relaxed">{t('cv.h.experience.intro')}</p>
        {children}
      </Section>
    ),
    'cv.cvUpload': () => <DocumentField label={t('cv.cvUpload.label')} docKind="cv" store={store} />,
    'cv.experience': ({ required }) => (
      <LabeledTextarea label={t('cv.experience.label')} required={required && !has('cv')} rows={4}
        {...answerReviewProps('experienceText')} value={cv.experienceText ?? ''} onChange={(v) => set({ experienceText: v })} />
    ),
    'cv.highestQualification': ({ required }) => <LabeledInput label={t('cv.highestQualification.label')} required={required} missingKey="Highest-level qualification" {...answerReviewProps('highestQualification')} value={cv.highestQualification ?? ''} onChange={(v) => set({ highestQualification: v })} />,
    'cv.highestQualificationField': ({ required }) => <LabeledInput label={t('cv.highestQualificationField.label')} required={required} missingKey="Field of highest qualification" {...answerReviewProps('highestQualificationField')} value={cv.highestQualificationField ?? ''} onChange={(v) => set({ highestQualificationField: v })} />,
    'cv.fieldQualification': ({ required }) => (
      <>
        {/* Answering No clears the named qualification, so a hidden answer is never saved. */}
        <YesNoRadio
          legend={fieldLabels.hasFieldQualification}
          name="cv-field-qual"
          error={yn('Qualifications in your programme field')}
          value={cv.hasFieldQualification ?? null}
          onChange={(v) => set({ hasFieldQualification: v, ...(v ? {} : { highestFieldQualification: '' }) })}
        />
        {cv.hasFieldQualification === true && (
          <LabeledInput label={fieldLabels.highestFieldQualification} required={required} missingKey="Highest qualification in your programme field" {...answerReviewProps('highestFieldQualification')} value={cv.highestFieldQualification ?? ''} onChange={(v) => set({ highestFieldQualification: v })} />
        )}
        {/* Shown while it holds a file too, so an upload is never hidden by a changed answer. */}
        {(cv.hasFieldQualification === true || has('transcript')) && (
          <DocumentField label={t('cv.fieldQualification.transcript')} docKind="transcript" store={store} />
        )}
      </>
    ),

    'cv.h.gcse': ({ children }) => (
      <Section title={t('cv.h.gcse.title')}>
        <p className="text-[12px] text-foreground-500 mb-3 leading-relaxed">{
          gcseNote.includes('ensure the qualification is recorded within your PLR') ||
          gcseNote.startsWith('If you answer Yes for GCSE English or Maths, upload and save evidence for that subject')
            ? CvJobText.gcseNote : gcseNote
        }</p>
        {children}
      </Section>
    ),
    'cv.gcseEnglish': () => (
      <>
        <YesNoRadio legend={t('cv.gcseEnglish.label') === 'Do you have GCSE in English' ? CvJobText.gcseEnglish : t('cv.gcseEnglish.label')}
          name="cv-gcse-english" error={yn('GCSE in English')} value={cv.gcseEnglish ?? null} onChange={(v) => set({ gcseEnglish: v })} />
        {(cv.gcseEnglish === true || english) && (
          <DocumentField label={t('cv.gcseEnglish.upload')} docKind="gcse-english" store={store} required={cv.gcseEnglish === true} />
        )}
        {!store.loading && !uploadingEnglish && englishEvidenceMissing && <FieldError message="Upload and save your English GCSE evidence before continuing." />}
      </>
    ),
    'cv.gcseMaths': () => (
      <>
        <YesNoRadio legend={t('cv.gcseMaths.label') === 'Do you have GCSE in Maths' ? CvJobText.gcseMaths : t('cv.gcseMaths.label')}
          name="cv-gcse-maths" error={yn('GCSE in Maths')} value={cv.gcseMaths ?? null} onChange={(v) => set({ gcseMaths: v })} />
        {(cv.gcseMaths === true || maths) && (
          <DocumentField label={t('cv.gcseMaths.upload')} docKind="gcse-maths" store={store} required={cv.gcseMaths === true} />
        )}
        {!store.loading && !uploadingMaths && mathsEvidenceMissing && <FieldError message="Upload and save your Maths GCSE evidence before continuing." />}
      </>
    ),

    'cv.h.functionalSkills': ({ children }) => (
      <Section title={t('cv.h.functionalSkills.title')}>
        <p className="text-[12px] text-foreground-500 mb-3 leading-relaxed">{t('cv.h.functionalSkills.note')}</p>
        {children}
      </Section>
    ),
    'cv.functionalSkills': ({ required }) => (
      <LabeledSelect
        label={t('cv.functionalSkills.label')}
        required={required}
        missingKey="Functional Skills enrolment"
        value={certificateChoice}
        options={CvJobText.functionalSkillsOptions.filter(option => option !== UPLOADED_GCSE_CERTIFICATES || bothAccepted)}
        readOnly={bothAccepted}
        onChange={(v) => set({ functionalSkillsEnrol: v })}
      />
    ),
  };

  return (
    <div>
      <StepHeading title={title} />
      <div className="max-w-3xl">
        <StepItems slug="cv-job" renderers={renderers} />
      </div>
    </div>
  );
}
