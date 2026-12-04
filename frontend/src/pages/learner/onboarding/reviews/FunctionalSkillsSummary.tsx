import { useEffect, useId, useState } from 'react';
import { TriangleAlert } from 'lucide-react';
import type { InitialAssessmentsResponse } from '@/api/bksb';
import { fetchFunctionalSkillsExemptions, type FunctionalSkillsStatus } from '@/api/enrolmentUsers';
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
    <section aria-labelledby={headingId} className="max-w-3xl">
      <h2 id={headingId} className="mb-2 text-sm font-semibold text-foreground-900">Functional Skills</h2>
      <div className="grid gap-3 sm:grid-cols-2">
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
              className={`${styles.assessmentResult} ${assessmentStatusClass(result?.status)} min-w-0 rounded-xl border px-3.5 py-3`}>
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h3 id={subjectId} className="text-sm font-semibold text-foreground-900">{SUBJECT_LABELS[subject]}</h3>
                  <p className="text-xs text-foreground-700">{status}</p>
                </div>
                {band === 'entry' ? (
                  <TriangleAlert size={16} className={styles.assessmentIndicator} aria-hidden="true" />
                ) : complete && (
                  <span className={`${styles.assessmentIndicator} mt-1 size-3 rounded-full bg-current`} aria-hidden="true" />
                )}
              </div>
              <dl className="mt-1.5 space-y-1 text-xs text-foreground-800">
                <div className="text-center">
                  <dt className="sr-only">Assessment level</dt>
                  <dd className="text-base font-semibold">{level ?? (complete ? 'Level pending verification' : '—')}</dd>
                </div>
                <div className="flex flex-wrap justify-between gap-x-3">
                  <dt>Assessment date</dt><dd>{formatAssessmentDate(result?.assessmentDate) || '—'}</dd>
                </div>
                <div className="flex flex-wrap justify-between gap-x-3">
                  <dt>Exemption status</dt><dd className="font-medium">{exemption ? EXEMPTION_LABELS[exemption] : exemptions === undefined ? 'Loading…' : 'Unavailable'}</dd>
                </div>
              </dl>
            </section>
          );
        })}
      </div>
    </section>
  );
}
