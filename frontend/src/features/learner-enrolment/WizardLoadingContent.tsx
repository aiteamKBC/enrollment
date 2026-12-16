import { FormSkeleton, SkeletonBlock, SkeletonRegion, TableBodySkeleton } from '@/components/feature/Skeletons';
import styles from './learnerEnrolment.module.css';

export function PlrLoadingContent({ labelled = true }: { labelled?: boolean }) {
  return <div role={labelled ? 'status' : undefined} aria-label={labelled ? 'Loading Personal Learning Record' : undefined} aria-busy={labelled || undefined} className={`${styles.plrPlaceholder} min-w-0 space-y-3`}>
    <div aria-hidden="true" className="flex flex-wrap items-center justify-between gap-2">
      <SkeletonBlock className="h-5 w-36" />
      <SkeletonBlock className="h-9 w-28 rounded-xl" />
    </div>
    <div className={`${styles.plrPlaceholderTable} overflow-hidden rounded-xl border border-foreground-200/60`} aria-hidden="true">
      <table className="w-full table-fixed"><tbody><TableBodySkeleton rows={5} columns={4} leading={false} /></tbody></table>
    </div>
    <div className={`${styles.plrPlaceholderCards} divide-y divide-foreground-100 rounded-xl border border-foreground-200/60`} aria-hidden="true">
      {Array.from({ length: 3 }, (_, index) => <div key={index} className="min-h-[150px] space-y-3 p-3">
        <SkeletonBlock className="h-4 w-40 max-w-full" />
        <SkeletonBlock className="h-3 w-48 max-w-full" />
        <SkeletonBlock className="h-3 w-28" />
        <div className="flex gap-3">{[0, 1, 2, 3].map(field => <SkeletonBlock key={field} className="h-3 w-12 max-w-[23%]" />)}</div>
      </div>)}
    </div>
  </div>;
}

export function WizardLoadingContent({ plr = false }: { plr?: boolean }) {
  return <SkeletonRegion label="Loading enrolment" className={styles.wizard}>
    <div className={styles.hero} aria-hidden="true"><div className={styles.heroContent}>
      <SkeletonBlock className="h-14 w-14 shrink-0 rounded-2xl bg-white/20" />
      <div className="min-w-0 flex-1 space-y-2"><SkeletonBlock className="h-6 w-40 max-w-full bg-white/20" /><SkeletonBlock className="h-3 w-56 max-w-full bg-white/20" /></div>
    </div></div>
    <div className={`${styles.wizardLayout} flex flex-col lg:grid`}>
      <div className={`${styles.formColumn} ${styles.wizardCard} overflow-hidden rounded-2xl border border-foreground-200/60 bg-background-50`}>
        <div className={`${styles.compactSteps} hidden min-h-[145px] space-y-3 border-b border-foreground-100 p-3`} aria-hidden="true">
          <div className="flex justify-between gap-3"><SkeletonBlock className="h-3 w-20" /><SkeletonBlock className="h-3 w-28" /></div>
          <SkeletonBlock className="h-9 w-40 rounded-xl" />
          <SkeletonBlock className="h-3 w-48 max-w-full" />
          <SkeletonBlock className="h-1 w-full rounded-full" />
        </div>
        <div className={`${styles.stepHeader} flex items-center justify-between border-b border-foreground-100 px-5 py-3`} aria-hidden="true">
          <div className="space-y-2"><SkeletonBlock className="h-3 w-24" /><SkeletonBlock className="h-5 w-40" /></div>
          <SkeletonBlock className="h-9 w-9 rounded-full" />
        </div>
        <div className={`${styles.wizardBody} p-4`} data-plr-step={plr || undefined}>
          {plr ? <PlrLoadingContent labelled={false} /> : <FormSkeleton fields={6} />}
        </div>
      </div>
      <div className={`${styles.progressRail} ${styles.progressPanel} hidden gap-3 rounded-2xl border border-foreground-200/60 p-4 lg:flex`} aria-hidden="true">
        <SkeletonBlock className="h-5 w-28" /><SkeletonBlock className="h-3 w-full rounded-full" />
        {Array.from({ length: 7 }, (_, index) => <SkeletonBlock key={index} className="h-11 w-full rounded-xl" />)}
      </div>
    </div>
  </SkeletonRegion>;
}
