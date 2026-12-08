import { CalendarDays } from 'lucide-react';

export type ComponentSession = { id: string; programme_id: string; cohort_id: string; group_id: string;
  delivery_id: string; curriculum_revision_id: string; week_id: string; week_number: number | null; component_id: string;
  source_module_id: string; source_week_id: string; source_component_id: string; source_key: string;
  live_session_id: string; occurrence_id: string; authored_delivery_date: string | null; delivery_date: string | null;
  start_at: string | null; end_at: string | null; title: string; status: string; date_basis: 'authored' | 'occurrence' | 'unavailable'; match_basis: string };
export type DeliverySessionSchedule = { state: 'ready' | 'not_synced' | 'setup_required'; delivery_id: string;
  curriculum_revision_id: string; records: ComponentSession[]; error_code?: string; synced_at?: string };

export function deliveryDateLabel(value: string | null) {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return 'Delivery date unavailable';
  const date = new Date(`${value}T12:00:00Z`);
  if (!Number.isFinite(date.getTime()) || date.toISOString().slice(0, 10) !== value) return 'Delivery date unavailable';
  return new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(date);
}
const clock = (value: string | null) => value && Number.isFinite(Date.parse(value))
  ? new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', timeZone: 'Europe/London' }).format(new Date(value)) : '';

export function SessionDateBadges({ sessions }: { sessions: ComponentSession[] }) {
  if (!sessions.length) return <span className="rounded-md bg-primary-50 px-2 py-0.5 text-xs text-foreground-600">Delivery date unavailable</span>;
  return <>{sessions.map(session => {
    const label = deliveryDateLabel(session.delivery_date);
    const time = session.start_at && session.end_at ? `${clock(session.start_at)}–${clock(session.end_at)} UK` : 'Time unavailable';
    const source = session.date_basis === 'occurrence' ? 'Session occurrence' : 'Saved LMS delivery date; no linked session occurrence';
    const authored = session.date_basis === 'occurrence' && session.authored_delivery_date ? ` · Saved LMS delivery: ${deliveryDateLabel(session.authored_delivery_date)}` : '';
    const warning = ['cancelled','canceled','deleted'].includes(session.status.toLowerCase()) ? ` · ${session.status}` : '';
    const duplicateDay = sessions.filter(item => item.delivery_date === session.delivery_date).length > 1;
    return <span key={session.id} className="inline-flex flex-wrap items-center gap-1 rounded-md border border-primary-100 bg-primary-50 px-2 py-0.5 text-xs font-medium text-primary-800"
      title={`${source} · ${time}${warning}${authored}`} aria-label={`${source}: ${label}, ${time}${warning}${authored}`}>
      <CalendarDays size={12} aria-hidden="true" /><time dateTime={session.delivery_date || undefined}>{label}</time>
      {session.date_basis === 'authored' && <span className="text-[10px] font-normal">LMS</span>}
      {(duplicateDay || !session.start_at || !session.end_at) && <span className="font-normal">· {time}</span>}
      {warning && <span>{warning}</span>}
      {session.match_basis.includes('unavailable') && session.component_id && <span className="font-normal">· Session link unavailable</span>}
    </span>;
  })}</>;
}

