import type { LearnerAdminPreview, LearnerAim, LearnerEpisode } from './api';
import { btnSecondary } from '@/pages/users/components/ui';
import type { ReactNode } from 'react';

const section = 'rounded-2xl border border-foreground-200/70 bg-background-50 p-4 shadow-sm sm:p-5';
const shown = (value: string | number | null | undefined) => value === null || value === undefined || value === ''
  ? <span className="text-amber-800">Not recorded</span> : String(value);
const date = (value: string | number | null | undefined) => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)
  ? new Date(`${value}T12:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
  : shown(value);
const yesNo = (value: boolean | null | undefined) => value === null || value === undefined ? null : value ? 'Yes' : 'No';
const fact = (label: string, value: string | number | null | undefined,
  format: (value: string | number | null | undefined) => ReactNode = shown) =>
  <div key={label}><dt className="text-[11px] text-foreground-500">{label}</dt>
    <dd className="mt-0.5 text-[13px] font-medium text-foreground-900">{format(value)}</dd></div>;

function Aim({ aim, source }: { aim: LearnerAim | { learn_aim_ref: string; aim_type: '1' | '3';
  funding_model?: string | null; programme_type?: string | null; standard_code?: string | null;
  source_of_funding?: string | null; title?: string;
  english_maths_component?: boolean }; source: 'episode' | 'template' | 'lars' }) {
  const saved = source === 'episode' ? aim as LearnerAim : null;
  return <article className="rounded-xl border border-foreground-200 bg-background-50 p-4">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h4 className="font-heading text-[14px] font-semibold">{aim.aim_type === '1' ? 'Programme Aim' : 'Learning Delivery Aim'} · {shown(aim.learn_aim_ref)}</h4>
      <span className="rounded-full bg-background-100 px-2 py-1 text-[11px] text-foreground-600">
        {source === 'episode' ? 'Recorded base episode' : source === 'template'
          ? 'Published template · proposed' : 'Pinned LARS · proposed'}</span>
    </div>
    {(saved?.learn_aim_title || ('title' in aim && aim.title)) &&
      <p className="mt-1 text-[12px] text-foreground-600">{saved?.learn_aim_title || ('title' in aim ? aim.title : '')}</p>}
    <dl className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {fact('Funding model', aim.funding_model)}{fact('Programme type', aim.programme_type)}
      {fact('Standard code', aim.standard_code)}{fact('Source of funding', aim.source_of_funding)}
      {fact('Actual learning start', saved?.start_date, date)}{fact('Planned learning end', saved?.planned_end_date, date)}
      {fact('Actual learning end', saved?.actual_end_date, date)}{fact('Completion status', saved?.completion_status)}
      {fact('Outcome', saved?.outcome)}{fact('Delivery postcode', saved?.delivery_postcode)}
      {fact('Assessment organisation', saved?.assessment_organisation)}
      {fact('Achievement date', saved?.achievement_date, date)}
    </dl>
    {saved && <div className="mt-4 grid gap-2 text-[12px] text-foreground-700 sm:grid-cols-2">
      <p>Funding and monitoring: {saved.fam_records.length ? saved.fam_records.map(row => `${row.type} ${row.code}`).join(', ') : 'Not recorded'}</p>
      <p>Financial records: {saved.financial_records.length ? saved.financial_records.map(row => `${row.type} ${row.code} £${row.amount}`).join(', ') : 'Not recorded'}</p>
      <p>Hours records: {saved.hours_records.length ? saved.hours_records.map(row => `${row.code}: ${row.amount}`).join(', ') : 'Not recorded'}</p>
      <p>Provider monitoring: {saved.provider_monitoring_records.length ? saved.provider_monitoring_records.map(row => `${row.occurrence}: ${row.value}`).join(', ') : 'Not recorded'}</p>
    </div>}
  </article>;
}

export function LiveIlrAdminOverview({ preview, episodes, onOpenIlr, onOpenExtended, onRefresh, loading,
  onboardingStatus }: {
  preview: LearnerAdminPreview | null; episodes: LearnerEpisode[]; onOpenIlr: () => void;
  onOpenExtended: () => void; onRefresh: () => void; loading: boolean; onboardingStatus?: string;
}) {
  const currentOnboarding = onboardingStatus?.trim() || 'Not recorded';
  const onboardingNotice = currentOnboarding.toLowerCase() !== 'completed' &&
    <div role="status" className="rounded-xl border border-primary-200 bg-primary-50 px-4 py-2 text-[12px] text-foreground-700">
      Onboarding: <strong>{currentOnboarding}</strong>. Available ILR information remains open for administrator review.
    </div>;
  if (!preview) return <div className="space-y-3">{onboardingNotice}<section className={section} role="status">
    {loading ? 'Loading current ILR information…' : 'Current ILR source information is unavailable.'}</section></div>;
  const template = preview.template?.snapshot;
  const currentEpisodes = episodes.filter(episode => episode.collection_year === preview.collection_year);
  const proposed = preview.proposed_aims;
  const aims = currentEpisodes.length ? currentEpisodes.flatMap(episode => episode.aims) : template ? [
    { ...template.programme_aim, aim_type: '1' as const, funding_model: template.funding_model,
      programme_type: template.programme_type, standard_code: template.standard_code,
      source_of_funding: template.source_of_funding },
    ...template.component_aims.map(row => ({ ...row, aim_type: '3' as const,
      funding_model: template.funding_model, programme_type: template.programme_type,
      standard_code: template.standard_code, source_of_funding: template.source_of_funding })),
  ] : proposed ? [proposed.programme_aim, ...proposed.component_aims] : [];
  const aimSource = currentEpisodes.length ? 'episode' : template ? 'template' : 'lars';
  return <div className="space-y-4">
    {onboardingNotice}
    <section className={section} aria-label="Current ILR administration information">
      <div className="flex flex-wrap items-start justify-between gap-3"><div>
        <h3 className="font-heading text-[16px] font-semibold">Current ILR administration information</h3>
        <p className="mt-1 text-[12px] text-foreground-600">Live enrolment details and recorded aims. Template aims are proposals until an actual start and prior returns are confirmed.</p>
      </div><button type="button" className={btnSecondary} onClick={onRefresh} disabled={loading}>Refresh</button></div>
      <dl className="mt-4 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {fact('Learner reference', preview.identity.reference)}
        {fact('ULN', preview.learner_fields.uln)}
        {fact(preview.placement?.confirmed ? 'Confirmed programme' : 'Programme (provisional)', preview.placement?.programme)}
        {fact(preview.placement?.confirmed ? 'Confirmed cohort' : 'Cohort (provisional)', preview.placement?.cohort)}
        {fact('Catalogue standard', preview.placement?.catalogue_standard)}
        {fact('Enrolment learner start', preview.identity.learner_start_date, date)}
        {fact('Enrolment learner end', preview.identity.learner_end_date, date)}
        {fact('Cohort start', preview.identity.cohort_start_date, date)}
        {fact('Cohort end', preview.identity.cohort_end_date, date)}
        {fact('Reporting identity', preview.reporting ? `${preview.reporting.legal_name} · ${preview.reporting.ukprn ?? 'UKPRN missing'}` : null)}
        {fact('Reporting configuration', preview.reporting?.configuration ? `Version ${preview.reporting.configuration.version} · ${preview.collection_year}` : null)}
        {fact('Postcode before enrolment', preview.learner_fields.postcode_prior)}
        {fact('National Insurance number', preview.learner_fields.national_insurance_number)}
        {fact('NI number applied for', yesNo(preview.learner_fields.ni_number_applied))}
        {fact('Years at address', preview.learner_fields.years_at_address)}
        {fact('At address since birth', yesNo(preview.learner_fields.at_address_since_birth))}
        {fact('Legal sex', preview.learner_fields.legal_sex)}
        {fact('Pronouns', preview.learner_fields.pronouns)}
        {fact('Ethnicity', preview.learner_fields.ethnicity)}
        {fact('Long-term disability', yesNo(preview.learner_fields.long_term_disability))}
        {fact('Highest qualification', preview.learner_fields.highest_qualification)}
        {fact('Employment status', preview.learner_fields.employment_status)}
        {fact('Employment start', preview.learner_fields.employment_start_date, date)}
        {fact('Job title', preview.learner_fields.job_title)}
        {fact('Self-employed', yesNo(preview.learner_fields.self_employed))}
        {fact('Full-time education', yesNo(preview.learner_fields.full_time_education))}
        {fact('Working hours per week', preview.learner_fields.working_hours_per_week)}
        {fact('Expected education leaving date', preview.learner_fields.expected_leaving_date, date)}
        {fact('Length of unemployment', preview.learner_fields.length_of_unemployment)}
        {fact('Volunteers', yesNo(preview.learner_fields.volunteers))}
        {fact('State benefits', preview.learner_fields.state_benefits)}
        {fact('Benefit claim basis', preview.learner_fields.benefit_claim_basis)}
        {fact('Health condition codes', preview.learner_fields.health_condition_codes?.join(', ') || null)}
        {fact('Primary health condition', preview.learner_fields.primary_health_condition_code)}
        {fact('Additional support', preview.learner_fields.additional_support_details)}
        {fact('ILR declaration signed', preview.learner_fields.declaration_signed_date, date)}
        {fact('ILR learner details finalised', preview.learner_fields.ilr_finalised_at?.slice(0, 10), date)}
        {fact('Approved RPL review', preview.rpl?.reviewed_at ? new Date(preview.rpl.reviewed_at).toLocaleDateString('en-GB') : null)}
        {fact('RPL reduction justified', preview.rpl?.reduction_justified === null || preview.rpl?.reduction_justified === undefined
          ? null : preview.rpl.reduction_justified ? 'Yes' : 'No')}
        {fact('Approved projected delivery hours', preview.rpl?.projected_delivery_hours)}
      </dl>
      <div className="mt-4 flex flex-wrap gap-2"><button type="button" className={btnSecondary} onClick={onOpenIlr}>Review ILR learner details</button>
        <button type="button" className={btnSecondary} onClick={onOpenExtended}>Review Extended ILR</button></div>
      {preview.missing.length > 0 && <div className="mt-4 rounded-xl bg-amber-50 p-3 text-[12px] text-amber-900">
        <strong>Information still needed</strong><ul className="mt-1 list-disc space-y-1 pl-5">{preview.missing.map(item => <li key={item}>{item}</li>)}</ul>
      </div>}
      {!!preview.warnings?.length && <div className="mt-4 rounded-xl border border-violet-200 bg-violet-50 p-3 text-[12px] text-violet-950">
        <strong>Programme and ILR reconciliation</strong><ul className="mt-1 list-disc space-y-1 pl-5">{preview.warnings.map(item => <li key={item}>{item}</li>)}</ul>
      </div>}
    </section>
    <section className={section} aria-label="Programme and learning delivery aims">
      <h3 className="font-heading text-[16px] font-semibold">Programme and Learning Delivery Aims</h3>
      <p className="mt-1 text-[12px] text-foreground-600">{currentEpisodes.length
        ? 'Recorded base episode information. Sealed reporting revisions and corrections appear below.'
        : preview.template ? `Published template version ${preview.template.version}, applicable to ${date(preview.template.preview_date)}. ${preview.placement?.confirmed ? '' : 'Programme placement is provisional. '}Learner-specific dates and outcomes remain unconfirmed.`
          : proposed ? 'The generic Programme Aim is verified against pinned LARS v12 and shown as a proposal. Funding, the official standard code and Learning Delivery Aims need a reviewed programme template before official reporting.'
            : 'No applicable Programme Aim definition is available yet. Existing learner ILR details remain accessible.'}</p>
      <div className="mt-4 space-y-3">{aims.map((aim, index) => <Aim key={'id' in aim ? String(aim.id) : `${aim.learn_aim_ref}:${index}`}
        aim={aim} source={aimSource} />)}</div>
      {!currentEpisodes.length && !template?.component_aims.length &&
        <p className="mt-3 text-[12px] text-foreground-600">Learning Delivery Aims: <span className="text-amber-800">Not recorded</span></p>}
    </section>
  </div>;
}
