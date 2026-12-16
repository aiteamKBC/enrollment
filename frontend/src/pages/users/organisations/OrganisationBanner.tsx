import { useId, type ReactNode } from 'react';
import { Building2 } from 'lucide-react';

export function OrganisationBanner({ title, subtitle }: { title: string; subtitle?: ReactNode }) {
  const id = useId();
  const titleId = `${id}-title`;
  const gradientId = `${id}-wave`;

  return (
    <section className="od-hero" aria-labelledby={titleId}>
      <svg className="od-hero-wave" viewBox="0 0 1600 120" preserveAspectRatio="none" aria-hidden="true">
        <defs><linearGradient id={gradientId}><stop stopColor="#f5eafa" /><stop offset="1" stopColor="#dfc1f7" /></linearGradient></defs>
        <path fill={`url(#${gradientId})`} d="M0 0H800C940 0 930 120 1110 120C1340 120 1390 -25 1550 30Q1600 45 1600 80V120H0Z" />
        <path fill="none" stroke="#e9bd43" strokeWidth="1.5" d="M630 0H800C940 0 930 120 1110 120" />
      </svg>
      <div className="od-hero-copy">
        <span className="od-hero-icon" aria-hidden="true"><Building2 className="h-[1.2em] w-[1.2em]" strokeWidth={1.6} /></span>
        <div>
          <h1 id={titleId}>{title}</h1>
          {subtitle && <div className="od-hero-subtitle">{subtitle}</div>}
        </div>
      </div>
      <img className="od-hero-image" src="/images/organisations-hero.webp" width={760} height={380} alt="" />
    </section>
  );
}
