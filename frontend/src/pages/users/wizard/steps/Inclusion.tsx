import { AppIcon } from '@/components/feature/AppIcon';
import { SAFEGUARDING_URL } from '@/api/wizardInclusion';
import { formatSystemTimestamp } from '@/lib/format';
import { btnPrimary, btnSecondary } from '../../components/ui';
import { useWizard } from "../WizardContext.helpers";
import { useText } from '../layout/textsContext';
import { useInclusionNext } from '../InclusionNavigation';

/**
 * The Inclusion step (apprenticeship learners only): the learner takes the
 * inclusion assessment on the Safeguarding site, in a new tab, and comes back.
 * It counts as done once the Safeguarding database holds a response for one of
 * their emails — WizardContext reads that into draft.inclusion.
 *
 * The status is checked again when the learner returns to this tab, and on
 * request. Staff see the status only: the site signs in whoever opens it, so
 * from the staff wizard it would sign in the member of staff, not the learner.
 */
export default function Inclusion() {
  const { draft, readOnly, inclusionCheck } = useWizard();
  const t = useText();
  const goToNext = useInclusionNext();
  const { checking, error, refresh } = inclusionCheck;
  const status = draft.inclusion;
  const done = Boolean(status?.completed);

  const respondedOn = status?.respondedAt
    ? formatSystemTimestamp(status.respondedAt, { day: 'numeric', month: 'short', year: 'numeric' })
    : '';
  const tone = done ? 'border-emerald-200 bg-emerald-50' : 'border-foreground-200 bg-background-50';

  return (
    <div className="max-w-3xl">
      <h2 className="mb-4 font-heading text-lg font-semibold tracking-tight text-foreground-900 sm:text-[20px]">{t('block.inclusion.title')}</h2>
      <div className="space-y-3 text-[13px] leading-relaxed text-foreground-700">
        {t('block.inclusion.body').split(/\n\s*\n/).filter(Boolean).map(paragraph => <p key={paragraph}>{paragraph}</p>)}
      </div>

      <div className={`mt-4 rounded-xl border p-4 ${tone}`}>
        <div role="status" aria-live="polite" className="text-[13px]">
          {done ? (
            <p className="flex flex-wrap items-center gap-x-2 gap-y-1 font-medium text-emerald-800">
              <AppIcon className="ri-checkbox-circle-fill" />
              {readOnly ? 'The learner has completed the inclusion assessment.' : t('block.inclusion.done')}
              {respondedOn && <span className="font-normal text-emerald-700">Received {respondedOn}</span>}
            </p>
          ) : !status && !error ? (
            // Not looked up yet (the check waits for the saved answers), or under way.
            <p className="text-foreground-500"><AppIcon className="ri-loader-4-line mr-1.5 inline animate-spin" />Checking the inclusion assessment…</p>
          ) : error ? (
            <p className="text-foreground-600">{readOnly
              ? 'We cannot check the learner’s assessment status right now. Please try again later.'
              : 'We cannot check your assessment status right now. You can continue your enrolment and check again later.'}</p>
          ) : (
            <p className="text-foreground-700">
              {readOnly ? 'The learner has not completed the inclusion assessment yet.' : 'You have not completed the inclusion assessment yet.'}
            </p>
          )}
        </div>

        {!done && !readOnly && (
          <div className="mt-4 flex flex-wrap gap-2">
            <a href={SAFEGUARDING_URL} target="_blank" rel="noopener noreferrer" className={btnPrimary}>
              <AppIcon className="ri-external-link-line" />{t('block.inclusion.start')}
            </a>
            {goToNext && <button type="button" className={btnSecondary} onClick={goToNext}>I'll do this later</button>}
          </div>
        )}
        {!done && (
          <button type="button" className="mt-3 inline-flex items-center gap-1.5 rounded-md text-[12px] font-medium text-primary-700 hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-600 disabled:opacity-50" onClick={refresh} disabled={checking}>
            <AppIcon className={checking ? 'ri-loader-4-line animate-spin' : 'ri-refresh-line'} />
            {checking ? 'Checking…' : 'Check assessment status'}
          </button>
        )}
        {readOnly && !done && (
          <p className="mt-2 text-[11.5px] text-foreground-500">The learner starts the assessment from their own enrolment.</p>
        )}
      </div>
    </div>
  );
}
