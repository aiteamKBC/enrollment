import { useEffect, useState } from 'react';
import { CalendarClock, CheckCircle2, ClipboardList, RefreshCw, Users } from 'lucide-react';
import { Modal } from '@/pages/users/components/Modal';
import { btnPrimary, btnSecondary } from '@/pages/users/components/ui';
import { catalogRequest, programmePath, type Programme } from './catalogApi';
import { catalogueFocus } from './catalogControls';

type Config = Record<string, unknown>;
export type ReviewField = Config & { id: string; title: string; field_type: string; required: boolean; display_order: number; configuration: Config; parent_field_id: string | null; condition_value: string | null };
export type ReviewSection = Config & { id: string; title: string; enabled: boolean; display_order: number; estimated_minutes: number; fields: ReviewField[] };
export type ProgrammeReview = Config & {
  id: string; name: string; enabled: boolean; review_type_id: string | null;
  review_type: (Config & { id: string; name: string; code: string }) | null;
  recurrence_interval: number; recurrence_unit: string; applicable_statuses: unknown;
  schedule_anchor_date: string | null; occurrence_count: number | null; applicability: unknown;
  sections: ReviewSection[]; section_count: number; actual_field_count: number; field_count: number;
};
export type ReviewsResult = {
  state: 'ready' | 'not_synced'; programme_id: string; source_programme_id: string;
  source_branch: string; last_synced_at: string | null; reviews: ProgrammeReview[];
};
const surface = 'rounded-xl border border-background-200 bg-background-50';
const button = `${btnSecondary} ${catalogueFocus}`;
function text(value: unknown): string {
  if (value === undefined) return 'Not available in source';
  if (value === null || value === '') return 'Not configured';
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (Array.isArray(value)) return value.length ? value.map(text).join(', ') : 'None configured';
  return typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value);
}
const label = (key: string) => key.replaceAll('_', ' ').replace(/^./, c => c.toUpperCase());
function Configuration({ values }: { values: Config }) {
  return <dl className="grid gap-3 sm:grid-cols-2">{Object.entries(values).map(([key, value]) => <div key={key} className="min-w-0">
    <dt className="text-xs font-semibold text-foreground-600">{label(key)}</dt>
    <dd className="mt-1 whitespace-pre-wrap break-words text-sm">{text(value)}</dd>
  </div>)}</dl>;
}
const generalKeys = ['name', 'id', 'programme_id', 'review_type_id', 'enabled'];
const scheduleKeys = ['recurrence_interval', 'recurrence_unit', 'schedule_anchor_date', 'occurrence_count', 'record_time_spent', 'allow_editing_prior_days', 'expected_otjh', 'counts_towards_otjh'];
const participantKeys = ['applicable_statuses', 'applicability', ...['advisor', 'employer', 'participant', 'referrer'].flatMap(role => [`signature_${role}`, `visible_${role}`]), 'notify_employer', 'notify_participant'];
function pick(review: Config, keys: string[]) { return Object.fromEntries(keys.filter(key => key in review).map(key => [key, review[key]])); }
function Details({ review, programme, onClose }: { review: ProgrammeReview; programme: Programme; onClose: () => void }) {
  const known = new Set([...generalKeys, ...scheduleKeys, ...participantKeys, 'review_type', 'sections', 'section_count', 'actual_field_count']);
  return <Modal title={review.name} onClose={onClose} size="max-w-5xl">
    <div className="space-y-6">
      <section className="space-y-3"><h3 className="font-semibold">General Information</h3>
        <Configuration values={{ ...pick(review, generalKeys), programme: programme.name }} />
        <p className="text-xs text-foreground-600">A separate description and version number are not provided by this source schema. Source timestamps are retained below.</p>
        <h4 className="text-sm font-semibold">Review type</h4>
        {review.review_type ? <Configuration values={review.review_type} /> : <p className="text-sm">No review type configured in source.</p>}
      </section>
      <section className="space-y-3"><h3 className="font-semibold">Scheduling &amp; Recurrence</h3>
        <Configuration values={pick(review, scheduleKeys)} />
        <p className="text-xs text-foreground-600">Start offset, separate start/end dates, duration and version rules are not provided as dedicated source columns. No review dates have been calculated.</p>
      </section>
      <section className="space-y-3"><h3 className="font-semibold">Eligibility &amp; Participants</h3>
        <Configuration values={pick(review, participantKeys)} />
        <p className="text-xs text-foreground-600">Signature requirements and visibility are source configuration. No learner signatures or answers are included.</p>
      </section>
      <section className="space-y-3"><h3 className="font-semibold">Other source configuration</h3>
        <Configuration values={Object.fromEntries(Object.entries(review).filter(([key]) => !known.has(key)))} />
      </section>
      <section className="space-y-3"><h3 className="font-semibold">Review Sections &amp; Fields</h3>
        {review.sections.length === 0 && <p className="text-sm">No sections configured.</p>}
        {review.sections.map(section => <details key={section.id} className={`${surface} p-4`}>
          <summary className="cursor-pointer font-medium">{section.title} · {section.fields.length} fields{!section.enabled && ' · Disabled'}</summary>
          <div className="mt-4 space-y-4">
            <Configuration values={Object.fromEntries(Object.entries(section).filter(([key]) => key !== 'fields'))} />
            {section.fields.map(field => <article key={field.id} className="space-y-3 border-t border-background-200 pt-4">
              <h4 className="font-medium">{field.title} {field.required && <span className="text-xs text-primary-700">Required</span>}</h4>
              <Configuration values={field} />
            </article>)}
          </div>
        </details>)}
      </section>
    </div>
  </Modal>;
}

export function CatalogReviews({ programme, preview = false }: { programme: Programme; preview?: boolean }) {
  const [result, setResult] = useState<ReviewsResult | null>(null);
  const [loading, setLoading] = useState(!preview);
  const [syncing, setSyncing] = useState(false);
  const [error, setError] = useState('');
  const [syncSuccess, setSyncSuccess] = useState(false);
  const [selected, setSelected] = useState<ProgrammeReview | null>(null);
  const [reload, setReload] = useState(0);
  const path = `${programmePath(programme.id)}reviews/`;
  useEffect(() => {
    if (preview) return;
    const controller = new AbortController();
    setLoading(true); setError('');
    catalogRequest<ReviewsResult>(path, { signal: controller.signal }).then(data => {
      if (!controller.signal.aborted) setResult(data);
    }).catch((err: unknown) => {
      if (!controller.signal.aborted) setError(err instanceof Error ? err.message : 'Review information could not be loaded.');
    }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [path, preview, reload]);
  async function sync() {
    setSyncing(true); setError(''); setSyncSuccess(false);
    try { setResult(await catalogRequest<ReviewsResult>(path, { method: 'POST' })); setSyncSuccess(true); }
    catch (err) { setError(err instanceof Error ? err.message : 'Reviews synchronisation failed.'); }
    finally { setSyncing(false); }
  }
  const reviews = result?.reviews ?? [];
  return <section className={`${surface} p-4 sm:p-5`} aria-label="Programme Reviews">
    <div className="flex flex-wrap items-start justify-between gap-4 border-b border-background-200 pb-4">
      <div><h2 className="text-lg font-semibold">Programme Reviews</h2>
        <p className="mt-1 text-sm text-foreground-600">View review templates, recurrence schedules and configurations associated with this programme.</p>
        {result && <p className="mt-3 text-sm">Total reviews: {reviews.length} · Enabled reviews: {reviews.filter(r => r.enabled).length} · Disabled reviews: {reviews.filter(r => !r.enabled).length}</p>}
        {result?.last_synced_at && <p className="mt-2 text-xs text-foreground-600">Last successful synchronisation: {new Date(result.last_synced_at).toLocaleString('en-GB')}</p>}
      </div>
      {!preview && result && <button type="button" className={`${btnPrimary} ${catalogueFocus}`} disabled={loading || syncing} onClick={sync}>
        <RefreshCw size={16} className={syncing ? 'animate-spin' : ''} /> {syncing ? 'Syncing Reviews…' : 'Sync Reviews'}
      </button>}
    </div>
    {loading && <p role="status" className="py-6 text-sm">Loading review information…</p>}
    {syncSuccess && <p role="status" className="mt-4 text-sm text-green-700">Reviews synchronised successfully.</p>}
    {error && <div role="alert" className="my-4 rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-900">
      <p>{error}</p>{result?.last_synced_at && <p className="mt-1">Showing the last successfully imported information.</p>}
      <button type="button" disabled={syncing || loading} className={`${button} mt-3`} onClick={() => setReload(n => n + 1)}>Retry loading</button>
    </div>}
    {preview && <p className="py-6 text-sm">Reviews are available for verified LMS-linked programmes in the live catalogue. Preview does not connect to LMS.</p>}
    {!loading && result?.state === 'not_synced' && <p className="py-6 text-sm">Review templates have not been imported for this programme. Select Sync Reviews to retrieve its configuration.</p>}
    {!loading && result?.state === 'ready' && reviews.length === 0 && <p className="py-6 text-sm">No review templates available for this programme.</p>}
    <div className="mt-5 grid gap-4 md:grid-cols-2 xl:grid-cols-3">{reviews.map(review => <article key={review.id} className={`${surface} flex flex-col gap-4 p-4 shadow-sm`}>
      <div className="flex items-start justify-between gap-2"><div className="min-w-0"><h3 className="font-semibold">{review.name}</h3>
        <p className="mt-1 break-all text-xs text-foreground-600">{review.id}</p></div>
        <span className={`shrink-0 rounded-full border px-2 py-1 text-xs font-semibold ${review.enabled ? 'border-green-200 bg-green-50 text-green-700' : 'border-background-300 bg-background-100 text-foreground-600'}`}>{review.enabled ? 'Enabled' : 'Disabled'}</span>
      </div>
      <dl className="space-y-2 text-sm">
        <div><dt className="text-xs text-foreground-600">Review type</dt><dd>{review.review_type?.name ?? 'Not configured'}</dd></div>
        <div className="flex gap-2"><CalendarClock size={16} aria-hidden /><dd>Every {review.recurrence_interval} {review.recurrence_unit}</dd></div>
        <div className="flex gap-2"><Users size={16} aria-hidden /><div><dt className="text-xs text-foreground-600">Applicable learner statuses</dt><dd>{text(review.applicable_statuses)}</dd></div></div>
        <div><dt className="text-xs text-foreground-600">Scheduling anchor</dt><dd>{text(review.schedule_anchor_date)}</dd></div>
        <div><dt className="text-xs text-foreground-600">Required signatories</dt><dd>{['advisor', 'employer', 'participant', 'referrer'].filter(role => review[`signature_${role}`] === true).map(label).join(', ') || 'None configured'}</dd></div>
        <div className="flex items-center gap-2"><ClipboardList size={16} aria-hidden /><dd>{review.section_count} sections · {review.actual_field_count} fields</dd></div>
      </dl>
      {review.field_count !== review.actual_field_count && <p className="text-xs text-amber-800">Source field count: {review.field_count}; {review.actual_field_count} fields in current sections.</p>}
      <button type="button" aria-label={`View details for ${review.name}`} className={`${button} mt-auto self-end`} onClick={() => setSelected(review)}><CheckCircle2 size={16} /> View details</button>
    </article>)}</div>
    {selected && <Details review={selected} programme={programme} onClose={() => setSelected(null)} />}
  </section>;
}
