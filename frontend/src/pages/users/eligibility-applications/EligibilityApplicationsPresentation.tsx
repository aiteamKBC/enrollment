import { CircleCheck, ClipboardCheck, Hourglass, Layers3, RotateCcw } from 'lucide-react';
import type { ApplicationsPage } from '@/api/eligibilityApplications';
import { btnSecondary } from '../components/ui';
import { applicationStatistics } from './applicationStatistics';

export function EligibilityHero() {
  return <section className="ea-hero" aria-labelledby="eligibility-review-title">
    <svg className="ea-hero-wave" viewBox="0 0 1600 120" preserveAspectRatio="none" aria-hidden="true" focusable="false">
      <defs><linearGradient id="ea-hero-wash"><stop stopColor="#f5eafa" /><stop offset="1" stopColor="#dfc1f7" /></linearGradient></defs>
      <path fill="url(#ea-hero-wash)" d="M0 0H800C940 0 930 120 1110 120C1340 120 1390 -25 1550 30Q1600 45 1600 80V120H0Z" />
      <path fill="none" stroke="#e9bd43" strokeWidth="1.5" d="M630 0H800C940 0 930 120 1110 120" />
    </svg>
    <div className="ea-hero-copy">
      <span className="ea-hero-icon" aria-hidden="true"><ClipboardCheck className="h-[1.2em] w-[1.2em]" strokeWidth={1.6} /></span>
      <div>
        <h1 id="eligibility-review-title">Eligibility applications</h1>
        <p>Review submitted applications and their screening results. Pending assessment is separate from technical verification or invitation failures.</p>
      </div>
    </div>
    <picture>
      <source type="image/webp" srcSet="/images/eligibility/eligibility-hero-sm.webp 640w, /images/eligibility/eligibility-hero.webp 1600w" sizes="(max-width: 640px) 80vw, 300px" />
      <img className="ea-hero-illustration" src="/images/eligibility/eligibility-hero.png" alt="" width="1605" height="980" fetchPriority="high" />
    </picture>
  </section>;
}

export function EligibilityStatistics({ data, search, status }: { data: ApplicationsPage | null; search: string; status: string }) {
  const counts = applicationStatistics(data, search, status);
  const cards = [
    { label: 'Total applications', value: counts.total, Icon: Layers3 },
    { label: 'Pending assessment', value: counts.pending, Icon: Hourglass },
    { label: 'Assessed applications', value: counts.assessed, Icon: CircleCheck },
  ];
  return <section className="ea-statistics" aria-label="Application statistics">
    {cards.map(({ label, value, Icon }) => <div className="ea-panel ea-stat" key={label}>
      <span className="ea-panel-icon" aria-hidden="true"><Icon size={20} strokeWidth={1.7} /></span>
      <div>
        <h2>{label}</h2>
        <p className="ea-stat-value">{value === null ? <span aria-label="Count unavailable" title="An accurate global count is unavailable from the current response.">—</span> : value.toLocaleString('en-GB')}</p>
      </div>
    </div>)}
  </section>;
}

export function EligibilityEmptyState({ onClear }: { onClear: () => void }) {
  return <section className="ea-panel ea-empty" aria-labelledby="eligibility-empty-title">
    <img src="/images/eligibility/eligibility-empty-state.png" alt="" />
    <h2 id="eligibility-empty-title">No applications match these filters.</h2>
    <p>Try adjusting your search or filter criteria.</p>
    <button type="button" className={`${btnSecondary} ea-button ea-clear`} onClick={onClear}><RotateCcw size={16} aria-hidden="true" />Clear filters</button>
  </section>;
}
