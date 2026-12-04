import { useEffect, useId, useState } from 'react';
import { Download, Eye, FileText, TriangleAlert } from 'lucide-react';
import type { InitialAssessmentsResponse, InitialAssessmentSubject } from '@/api/bksb';
import { fetchFunctionalSkillsExemptions, type FunctionalSkillsStatus } from '@/api/enrolmentUsers';
import { fetchEvidence, getEvidenceDownloadUrl, type EvidenceRecord } from '@/api/evidence';
import type { LearnerKind } from '@/api/extendedIlr';
import { readSavedInitialAssessments } from '@/api/savedInitialAssessments';
import {
  assessmentBand, assessmentStatusClass, categoricalLevel, formatAssessmentDate, STATUS_LABELS, SUBJECT_LABELS,
} from '@/pages/users/wizard/steps/assessmentPresentation';
import styles from '@/pages/users/wizard/steps/finalSteps.module.css';

const EXEMPTION_LABELS: Record<FunctionalSkillsStatus, string> = {
  EXEMPT: 'Exempt',
  NOT_EXEMPT: 'Not Exempt',
  OPT_OUT: 'Opt out',
};

function UploadedEvidence({ kind, learnerId, subject }: {
  kind: LearnerKind;
  learnerId: string;
  subject: InitialAssessmentSubject;
}) {
  const [files, setFiles] = useState<EvidenceRecord[] | null>();
  const [openingFile, setOpeningFile] = useState(false);
  const [fileError, setFileError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    void fetchEvidence(kind, learnerId, { sectionRef: `functional-skills:${subject}`, signal }).then(
      (records) => { if (!signal.aborted) setFiles(records); },
      () => { if (!signal.aborted) setFiles(null); },
    );
    return () => controller.abort();
  }, [kind, learnerId, subject]);

  const openEvidence = async (file: EvidenceRecord, action: 'view' | 'download') => {
    // Reserve the preview tab during the click so the signed URL can arrive later.
    const preview = action === 'view' ? window.open('about:blank', '_blank') : null;
    if (action === 'view' && !preview) {
      setFileError('Allow pop-ups to view evidence.');
      return;
    }
    if (preview) preview.opener = null;
    setOpeningFile(true);
    setFileError('');
    try {
      const url = await getEvidenceDownloadUrl(kind, learnerId, file.id);
      if (preview) {
        if (!preview.closed) preview.location.replace(url);
        return;
      }
      const link = document.createElement('a');
      link.href = url;
      link.download = file.filename;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.click();
    } catch {
      preview?.close();
      setFileError(`Could not ${action} evidence.`);
    } finally {
      setOpeningFile(false);
    }
  };

  return (
    <div className="mt-1.5 border-t border-foreground-200/70 pt-1.5 text-xs text-foreground-700">
      <div className="flex flex-wrap justify-between gap-x-3">
        <p className="font-medium">Uploaded evidence</p>
        {!files?.length && <p>{files === undefined ? 'Loading…' : files === null ? 'Unavailable' : 'None'}</p>}
      </div>
      {!!files?.length && (
        <ul className="mt-0.5 space-y-0.5">
          {files.map((file) => (
            <li key={file.id} className="flex min-w-0 items-center gap-1.5">
              <FileText size={13} className="shrink-0" aria-hidden="true" />
              <span className="min-w-0 flex-1 break-words">{file.filename}</span>
              {file.status === 'approved' ? (
                <div className="flex shrink-0 items-center">
                  <button type="button" aria-label={`View ${file.filename}`} title="View evidence"
                    className="rounded p-1.5 text-primary-700 hover:bg-primary-50 disabled:opacity-50"
                    onClick={() => void openEvidence(file, 'view')} disabled={openingFile}>
                    <Eye size={14} aria-hidden="true" />
                  </button>
                  <button type="button" aria-label={`Download ${file.filename}`} title="Download evidence"
                    className="rounded p-1.5 text-primary-700 hover:bg-primary-50 disabled:opacity-50"
                    onClick={() => void openEvidence(file, 'download')} disabled={openingFile}>
                    <Download size={14} aria-hidden="true" />
                  </button>
                </div>
              ) : (
                <span className="shrink-0 text-[11px] capitalize">{file.status}</span>
              )}
            </li>
          ))}
        </ul>
      )}
      {fileError && <p role="alert" className="mt-1 text-red-700">{fileError}</p>}
    </div>
  );
}

export function FunctionalSkillsSummary({ kind, learnerId }: { kind: LearnerKind; learnerId: string }) {
  const headingId = useId();
  const [saved, setSaved] = useState<InitialAssessmentsResponse | null | undefined>();
  const [exemptions, setExemptions] = useState<Awaited<ReturnType<typeof fetchFunctionalSkillsExemptions>> | null>();

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;

    void readSavedInitialAssessments(kind, learnerId).then(
      (result) => { if (!signal.aborted) setSaved(result); },
      () => { if (!signal.aborted) setSaved(null); },
    );
    void fetchFunctionalSkillsExemptions(learnerId, signal).then(
      (result) => { if (!signal.aborted) setExemptions(result); },
      () => { if (!signal.aborted) setExemptions(null); },
    );
    return () => controller.abort();
  }, [kind, learnerId]);

  return (
    <div className="grid max-w-3xl gap-2 sm:grid-cols-2">
      {(['english', 'maths'] as const).map((subject) => {
        const result = saved?.assessments.find((assessment) => assessment.subject === subject);
        const level = categoricalLevel(result?.level);
        const complete = result?.status === 'completed';
        const band = complete ? assessmentBand(level) : undefined;
        const status = saved === undefined ? 'Loading…' : saved === null ? 'Unavailable' : STATUS_LABELS[result?.status ?? 'not_started'];
        const exemption = exemptions?.[subject]?.status;
        const subjectId = `${headingId}-${subject}`;

        return (
          <section key={subject} aria-labelledby={subjectId} data-assessment-band={band}
            className={`${styles.assessmentResult} ${assessmentStatusClass(result?.status)} min-w-0 rounded-lg border px-3 py-2`}>
            <div className="flex flex-wrap items-center justify-between gap-x-2">
              <h3 id={subjectId} className="text-sm font-semibold text-foreground-900">{SUBJECT_LABELS[subject]}</h3>
              <div className="flex items-center gap-1.5 text-xs text-foreground-700">
                {band === 'entry' ? (
                  <TriangleAlert size={14} className={styles.assessmentIndicator} aria-hidden="true" />
                ) : complete && (
                  <span className={`${styles.assessmentIndicator} size-2 rounded-full bg-current`} aria-hidden="true" />
                )}
                <span>{status}</span>
              </div>
            </div>
            <dl className="mt-1 space-y-0.5 text-xs text-foreground-800">
              <div className="flex flex-wrap justify-between gap-x-3">
                <dt>Assessment level</dt>
                <dd className="font-semibold">{level ?? (complete ? 'Pending verification' : '—')}</dd>
              </div>
              <div className="flex flex-wrap justify-between gap-x-3">
                <dt>Assessment date</dt><dd>{formatAssessmentDate(result?.assessmentDate) || '—'}</dd>
              </div>
              <div className="flex flex-wrap justify-between gap-x-3">
                <dt>Exemption status</dt><dd className="font-medium">{exemption ? EXEMPTION_LABELS[exemption] : exemptions === undefined ? 'Loading…' : 'Unavailable'}</dd>
              </div>
            </dl>
            <UploadedEvidence kind={kind} learnerId={learnerId} subject={subject} />
          </section>
        );
      })}
    </div>
  );
}
