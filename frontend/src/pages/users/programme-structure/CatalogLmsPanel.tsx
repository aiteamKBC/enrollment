import { useEffect, useMemo, useState } from 'react';
import { Database, Link2, RefreshCw, X } from 'lucide-react';
import { btnPrimary, btnSecondary } from '@/pages/users/components/ui';
import { catalogRequest, type KsbMappingWeight, type Programme, type SourceCurriculum } from './catalogApi';
import { catalogueFocus, catalogueInput } from './catalogControls';

type Metrics = {
  query_count: number; data_query_count: number; rows_returned: number;
  payload_bytes: number; payload_kb: number; execution_ms: number;
};
type ImportSnapshot = {
  programme: { id: string; name: string; code: string; level: number; standard: string; standard_version: string;
    standard_resolution_required: boolean; standard_options: { standard_ref: string; standard_version: string }[]; import_status: string };
  cohorts: { id: string; name: string; start_date: string; training_end_date: string; source_status: string; import_status: string }[];
  groups: { id: string; cohort_id: string; name: string; weekday: number | null; start_time: string | null;
    end_time: string | null; source_status: string; import_status: string }[];
  modules: { id: string; name: string; sessions: number; weekly_topics: unknown[]; ksb_ids: string[];
    ksb_weights: Record<string, KsbMappingWeight>; source_curriculum: SourceCurriculum;
    start_date: string | null; end_date: string | null; source_status: string; relationship: string; import_status: string }[];
  ksbs: { id: string; code: string; description: string; import_status: string }[];
  counts: Record<string, number>;
};
type ImportPreview = {
  snapshot: ImportSnapshot; preview_fingerprint: string; can_import: boolean; link_schema_ready: boolean;
  conflicts: string[]; missing_fields: string[]; metrics: Metrics; performance_warnings: string[];
  existing_programme: null | {
    programme_id: string; pricing_complete: boolean; missing_pricing_fields: string[];
    pricing: { total_cost: string | null; epa_cost: string | null; funding_band_maximum: string | null; epao: string | null };
    module_counts: Record<string, { reviews: number | null; books: number | null }>;
  };
};
type Change = {
  key: string; state: 'new' | 'modified' | 'missing_source' | 'conflict';
  entity_type: string; source_id: string; display_name?: string;
  existing_values?: Record<string, unknown> | null; incoming_values?: Record<string, unknown> | null;
  fields: { field: string; before: unknown; after: unknown; impact?: 'hard_readiness' | 'source_audit_only' }[];
};
type UpdatePreview = {
  preview_fingerprint: string; has_changes: boolean; changes: Change[];
  record_counts?: Record<'new' | 'modified' | 'unchanged' | 'removed' | 'conflict', number>;
  snapshot?: { cohorts: ImportSnapshot['cohorts']; groups: ImportSnapshot['groups'];
    modules: (Pick<ImportSnapshot['modules'][number], 'id' | 'name' | 'ksb_weights' | 'start_date' | 'end_date' | 'relationship' | 'source_curriculum' | 'ksb_ids'> & { cohort_id?: string | null; group_id?: string | null })[];
    ksbs: Pick<ImportSnapshot['ksbs'][number], 'id' | 'code'>[] };
  metrics: Metrics; performance_warnings: string[];
};
type SyncSettings = {
  enabled: boolean; interval_value: number; interval_unit: 'minutes' | 'hours' | 'days' | 'weeks';
  mode: 'approval' | 'safe_auto'; last_success_at: string | null; last_applied_at?: string | null; next_sync_at: string | null;
  status: string; pending_changes: number; last_error: string;
  history: { id: string; kind: string; status: string; detected: Record<string, number>;
    applied: number; error_code: string; created_at: string }[];
};

const surface = 'rounded-xl border border-background-200 bg-background-50';
const focus = catalogueFocus;
const secondary = `${btnSecondary} ${focus}`;
const initialSource = { programme_id: 'PROG-ME-L4', standard_ref: '', standard_version: '' };

function sourcePayload(source: typeof initialSource) {
  const programme_id = source.programme_id.trim();
  return source.standard_ref && source.standard_version
    ? { programme_id, standard_ref: source.standard_ref, standard_version: source.standard_version }
    : { programme_id };
}

function MetricSummary({ metrics }: { metrics: Metrics }) {
  return <dl className="grid grid-cols-2 gap-3 rounded-lg bg-background-100 p-3 text-sm sm:grid-cols-4">
    <div><dt className="text-foreground-600">SQL queries</dt><dd className="font-semibold tabular-nums">{metrics.query_count} ({metrics.data_query_count} data)</dd></div>
    <div><dt className="text-foreground-600">Rows returned</dt><dd className="font-semibold tabular-nums">{metrics.rows_returned}</dd></div>
    <div><dt className="text-foreground-600">Payload</dt><dd className="font-semibold tabular-nums">{metrics.payload_kb} KB</dd></div>
    <div><dt className="text-foreground-600">Read time</dt><dd className="font-semibold tabular-nums">{metrics.execution_ms} ms</dd></div>
  </dl>;
}

function ErrorMessage({ children }: { children: string }) {
  return <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800">{children}</p>;
}

function Hours({ value }: { value: string | null | undefined }) {
  return value == null
    ? <span className="font-medium text-amber-800">Missing</span>
    : <span className="tabular-nums">{value} hours</span>;
}

function State({ value }: { value: string }) {
  const warning = value === 'conflict' || value === 'missing_source';
  return <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ${warning
    ? 'bg-amber-100 text-amber-900' : value === 'new' || value === 'modified'
      ? 'bg-primary-100 text-primary-900' : 'bg-background-200 text-foreground-700'}`}>{value.replaceAll('_', ' ')}</span>;
}

function StateSummary({ rows }: { rows: { import_status: string }[] }) {
  const counts = rows.reduce<Record<string, number>>((result, row) => ({
    ...result, [row.import_status]: (result[row.import_status] ?? 0) + 1,
  }), {});
  return <span className="flex flex-wrap gap-2">{Object.entries(counts).map(([state, count]) =>
    <span key={state} className="inline-flex items-center gap-1"><State value={state} /><span className="tabular-nums">{count}</span></span>)}</span>;
}

function SavedValue({ value }: { value: string | number | null | undefined }) {
  return value == null || value === ''
    ? <span className="font-medium text-amber-800">Not configured</span>
    : <span>{value}</span>;
}

function changeValue(value: unknown) {
  if (value == null) return 'Not recorded';
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') return String(value);
  if (typeof value === 'object' && 'weeks' in value && 'planned_otj_hours' in value) {
    const curriculum = value as SourceCurriculum;
    return `Planned OTJ ${curriculum.planned_otj_hours ?? 'Not recorded'} hours; ${curriculum.week_count ?? 'Not recorded'} weeks; ${curriculum.hours_state ?? 'Not recorded'}`;
  }
  if (typeof value === 'object' && 'total_weight' in value) {
    const weight = value as KsbMappingWeight;
    return `Effective Hard weight ${weight.hard_weight ?? 'Not recorded'}; Total Mapping Weight ${weight.total_weight}; ${weight.mapping_count} mappings; ` +
      `hard ${weight.hard_count ?? 'Not recorded'} (${weight.hard_weight ?? 'Not recorded'}), soft ${weight.soft_count} (${weight.soft_weight}), ` +
      `possible ${weight.possible_count} (${weight.possible_weight}); ` +
      `main ${weight.main_count} (${weight.main_weight}), secondary ${weight.secondary_count} (${weight.secondary_weight})` +
      (weight.possible_classification_count == null ? '' :
        `, possible classification ${weight.possible_classification_count} (${weight.possible_classification_weight})`);
  }
  return JSON.stringify(value);
}

const reviewValue = (field: string, value: unknown) =>
  value == null && field === 'epa_period' ? 'Not configured' : changeValue(value);
const statusLabel = (status: string) => status === 'pending_approval' ? 'Pending approval' : status.replaceAll('_', ' ');
const entityLabel = (type: string) => ({ module_template: 'Module template', module_delivery: 'Scheduled module',
  cohort: 'Cohort', group: 'Group', programme: 'Programme', ksb: 'KSB' }[type] ?? type.replaceAll('_', ' '));

function ReviewValues({ values, absent }: { values?: Record<string, unknown> | null; absent: string }) {
  if (!values) return <span className="text-foreground-600">{absent}</span>;
  return <dl className="space-y-1">{Object.entries(values).map(([field, value]) =>
    <div key={field}><dt className="inline font-medium capitalize">{field.replaceAll('_', ' ')}: </dt>
      <dd className="inline break-words">{reviewValue(field, value)}</dd></div>)}</dl>;
}

function reviewGroups(changes: Change[]) {
  const grouped = new Map<string, Change[]>();
  for (const change of changes) {
    const key = change.entity_type === 'module_template' || change.entity_type === 'module_delivery'
      ? `module:${change.source_id}` : change.key;
    grouped.set(key, [...(grouped.get(key) ?? []), change]);
  }
  return [...grouped.entries()].map(([key, rows]) => ({ key, rows }));
}

function requiredApprovalKeys(change: Change, preview: UpdatePreview): string[] {
  if (change.state !== 'new') return [];
  const newKey = (type: string, sourceId?: string | null) => preview.changes.find(item =>
    item.state === 'new' && item.entity_type === type && item.source_id === sourceId)?.key;
  if (change.entity_type === 'group') {
    const group = preview.snapshot?.groups.find(item => item.id === change.source_id);
    return [newKey('cohort', group?.cohort_id)].filter((key): key is string => Boolean(key));
  }
  if (change.entity_type === 'module_template' || change.entity_type === 'module_delivery') {
    const module = preview.snapshot?.modules.find(item => item.id === change.source_id);
    if (!module) return [];
    const keys = change.entity_type === 'module_template'
      ? module.ksb_ids.map(id => newKey('ksb', id))
      : [newKey('module_template', module.id), newKey('group', module.group_id)];
    return keys.filter((key): key is string => Boolean(key));
  }
  return [];
}

function selectWithDependencies(current: string[], key: string, preview: UpdatePreview): string[] {
  const result = new Set(current);
  const add = (candidate: string) => {
    if (result.has(candidate)) return;
    result.add(candidate);
    const change = preview.changes.find(item => item.key === candidate);
    if (change) requiredApprovalKeys(change, preview).forEach(add);
  };
  add(key);
  return [...result];
}

function deselectWithDependents(current: string[], key: string, preview: UpdatePreview): string[] {
  const result = new Set(current);
  result.delete(key);
  let changed = true;
  while (changed) {
    changed = false;
    for (const candidate of [...result]) {
      const change = preview.changes.find(item => item.key === candidate);
      if (change && requiredApprovalKeys(change, preview).some(required => !result.has(required))) {
        result.delete(candidate);
        changed = true;
      }
    }
  }
  return [...result];
}

export function CatalogLmsPanel({ programme, onImported, onUpdated }: {
  programme?: Programme; onImported: (id: string) => void; onUpdated: () => void;
}) {
  const linked = programme?.source_system === 'lms';
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [preview, setPreview] = useState<ImportPreview>();
  const [updates, setUpdates] = useState<UpdatePreview>();
  const [syncSettings, setSyncSettings] = useState<SyncSettings>();
  const [selected, setSelected] = useState<string[]>([]);
  const [archiveSelected, setArchiveSelected] = useState<string[]>([]);
  const [pricing, setPricing] = useState({ total_cost: '', epa_cost: '', funding_band_maximum: '', epao: '' });
  const [moduleCounts, setModuleCounts] = useState<Record<string, { reviews: string; books: string }>>({});
  const [source, setSource] = useState(initialSource);
  const [acknowledged, setAcknowledged] = useState(false);

  useEffect(() => {
    if (!open) {
      setError(''); setPreview(undefined); setUpdates(undefined); setSelected([]); setArchiveSelected([]); setAcknowledged(false);
      setModuleCounts({});
    }
  }, [open]);

  const applicable = useMemo(() => (updates?.changes ?? []).filter(change => change.state === 'new' || change.state === 'modified'), [updates]);
  const archivable = useMemo(() => (updates?.changes ?? []).filter(change => change.state === 'missing_source' && change.entity_type !== 'programme'), [updates]);
  const groupedChanges = useMemo(() => reviewGroups(updates?.changes ?? []), [updates]);

  function selectAllEligible(checked: boolean) {
    if (!updates) return;
    setSelected(checked ? applicable.reduce((keys, change) => selectWithDependencies(keys, change.key, updates), [] as string[]) : []);
  }

  async function run<T>(operation: () => Promise<T>, complete: (value: T) => void) {
    if (busy) return;
    setBusy(true); setError('');
    try { complete(await operation()); }
    catch (failure) { setError(failure instanceof Error ? failure.message : 'The LMS operation could not be completed. Try again.'); }
    finally { setBusy(false); }
  }

  function previewImport() {
    void run(() => catalogRequest<ImportPreview>('lms/preview/', { method: 'POST', data: sourcePayload(source) }), value => {
      setPreview(value); setAcknowledged(false);
      setModuleCounts(current => Object.fromEntries(value.snapshot.modules.map(module => [
        module.id, current[module.id] ?? { reviews: '', books: '' },
      ])));
    });
  }

  function approveImport() {
    if (!preview) return;
    const suppliedCounts = Object.fromEntries(preview.snapshot.modules.flatMap(module => {
      const values = moduleCounts[module.id];
      return values && values.reviews !== '' && values.books !== ''
        ? [[module.id, { reviews: Number(values.reviews), books: Number(values.books) }]] : [];
    }));
    void run(() => catalogRequest<{ programme_id: string }>('lms/import/', {
      method: 'POST', data: {
        ...sourcePayload(source), preview_fingerprint: preview.preview_fingerprint,
        ...(!preview.existing_programme ? { pricing } : {}),
        ...(Object.keys(suppliedCounts).length ? { module_counts: suppliedCounts } : {}),
        acknowledge_performance_warnings: acknowledged,
      },
    }), value => { setOpen(false); onImported(value.programme_id); });
  }

  const validCount = (value: string | undefined) => value !== undefined && /^\d{1,5}$/.test(value) && Number(value) <= 10000;
  const countsReady = Boolean(preview?.snapshot.modules.every(module => {
    if (module.import_status !== 'new') return true;
    const values = moduleCounts[module.id];
    const bothBlank = !values || (values.reviews === '' && values.books === '');
    return bothBlank || (validCount(values.reviews) && validCount(values.books));
  }));
  const pricingReady = Boolean(preview?.existing_programme || (pricing.total_cost && pricing.epa_cost));

  function checkForUpdates() {
    if (!programme) return;
    setOpen(true);
    void run(() => catalogRequest<UpdatePreview>(`programmes/${programme.id}/lms/check/`, { method: 'POST', data: {} }), value => {
      setUpdates(value);
      setSelected([]);
      setArchiveSelected([]);
    });
  }

  function loadSyncSettings() {
    if (!programme) return;
    void run(() => catalogRequest<SyncSettings>(`programmes/${programme.id}/lms/sync-settings/`), setSyncSettings);
  }

  function saveSyncSettings() {
    if (!programme || !syncSettings) return;
    const { enabled, interval_value, interval_unit, mode } = syncSettings;
    void run(() => catalogRequest<SyncSettings>(`programmes/${programme.id}/lms/sync-settings/`, {
      method: 'PATCH', data: { enabled, interval_value, interval_unit, mode },
    }), setSyncSettings);
  }

  function applyChanges() {
    if (!programme || !updates || (!selected.length && !archiveSelected.length)) return;
    void run(() => catalogRequest(`programmes/${programme.id}/lms/apply/`, {
      method: 'POST', data: {
        preview_fingerprint: updates.preview_fingerprint,
        selected_keys: selected, archive_keys: archiveSelected, programme_revision: programme.revision,
      },
    }), () => { setOpen(false); onUpdated(); });
  }

  return <div className="min-w-0">
    {linked && <button type="button" className={`${btnPrimary} ${focus} mr-2`} disabled={busy} onClick={checkForUpdates}>
      <RefreshCw size={16} className={busy ? 'animate-spin' : ''} aria-hidden />Sync Now
    </button>}
    <button type="button" className={secondary} aria-expanded={open} onClick={() => setOpen(value => !value)}>
      {linked ? <Link2 size={16} aria-hidden /> : <Database size={16} aria-hidden />}
      {linked ? 'LMS link & updates' : 'Import from LMS'}
    </button>
    {open && <section className={`${surface} mt-3 space-y-4 p-4 sm:p-5`} aria-labelledby="lms-panel-title">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 id="lms-panel-title" className="text-lg font-semibold">{linked ? 'Linked LMS source' : 'Import from LMS'}</h2>
          <p className="mt-1 max-w-3xl text-sm leading-relaxed text-foreground-700">
            LMS access is read-only. Sync Now shows changes for approval; automatic sync follows the saved programme schedule.
          </p>
        </div>
        <button type="button" className={`shrink-0 ${secondary}`} aria-label="Close LMS panel" onClick={() => setOpen(false)}><X size={16} aria-hidden /></button>
      </div>

      {!linked && <div className="max-w-xl">
        <label className="space-y-1 text-sm font-medium">Programme ID<input className={catalogueInput} maxLength={200} value={source.programme_id} onChange={event => setSource(value => ({ ...value, programme_id: event.target.value }))} /></label>
      </div>}

      {error && <ErrorMessage>{error}</ErrorMessage>}
      {linked && <div className="space-y-3 rounded-lg border border-background-200 p-3 text-sm">
        <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold">Automatic LMS sync</h3>
          <button type="button" className={secondary} disabled={busy} onClick={loadSyncSettings}>{syncSettings ? 'Refresh schedule' : 'View schedule'}</button></div>
        {syncSettings && <div className="space-y-3">
          <div className="flex flex-wrap gap-4"><label className="flex items-center gap-2"><input type="checkbox" checked={syncSettings.enabled} onChange={event => setSyncSettings(value => value && ({ ...value, enabled: event.target.checked }))} />Enable automatic sync</label>
            <label>Every <input aria-label="Sync interval" className={`${catalogueInput} w-20`} type="number" min="1" max="10000" value={syncSettings.interval_value} onChange={event => setSyncSettings(value => value && ({ ...value, interval_value: Number(event.target.value) }))} /></label>
            <select aria-label="Sync interval unit" className={catalogueInput} value={syncSettings.interval_unit} onChange={event => setSyncSettings(value => value && ({ ...value, interval_unit: event.target.value as SyncSettings['interval_unit'] }))}>
              {['minutes', 'hours', 'days', 'weeks'].map(unit => <option key={unit} value={unit}>{unit}</option>)}
            </select>
            <select aria-label="Automatic sync behaviour" className={catalogueInput} value={syncSettings.mode} onChange={event => setSyncSettings(value => value && ({ ...value, mode: event.target.value as SyncSettings['mode'] }))}>
              <option value="approval">Detect changes; require approval</option><option value="safe_auto">Apply safe additions and updates</option>
            </select>
            <button type="button" className={secondary} disabled={busy} onClick={saveSyncSettings}>Save sync settings</button></div>
          <dl className="grid gap-2 sm:grid-cols-2"><div><dt>Status</dt><dd>{statusLabel(syncSettings.status)}</dd></div><div><dt>Pending changes</dt><dd>{syncSettings.pending_changes}</dd></div>
            <div><dt>Last successful source check</dt><dd>{syncSettings.last_success_at ? new Date(syncSettings.last_success_at).toLocaleString() : 'Never'}</dd></div>
            <div><dt>Last successfully applied update</dt><dd>{syncSettings.last_applied_at ? new Date(syncSettings.last_applied_at).toLocaleString() : 'Never'}</dd></div>
            <div><dt>Next scheduled sync</dt><dd>{syncSettings.next_sync_at ? new Date(syncSettings.next_sync_at).toLocaleString() : 'Disabled'}</dd></div></dl>
          {syncSettings.last_error && <ErrorMessage>{syncSettings.last_error}</ErrorMessage>}
          <details><summary>Sync history ({syncSettings.history.length})</summary><ul className="mt-2 space-y-1">{syncSettings.history.map(run =>
            <li key={run.id}>{new Date(run.created_at).toLocaleString()} · {run.kind} · {run.status} · {run.applied} applied{run.error_code ? ` · ${run.error_code}` : ''}</li>)}</ul></details>
        </div>}
      </div>}
      {!linked && !preview && <button type="button" className={`${btnPrimary} ${focus}`} disabled={busy} onClick={previewImport}>
        {busy ? 'Reading selected LMS records…' : 'Preview Import'}
      </button>}

      {preview && <div className="space-y-4">
        <MetricSummary metrics={preview.metrics} />
        <p className="text-sm text-foreground-700"><strong>{preview.snapshot.programme.name}</strong> · Standard {preview.snapshot.programme.standard || 'unresolved'} {preview.snapshot.programme.standard_version}</p>
        {preview.snapshot.programme.standard_resolution_required && <label className="block max-w-xl space-y-1 text-sm font-medium">Choose LMS standard and version
          <select className={catalogueInput} value={`${source.standard_ref}|${source.standard_version}`} onChange={event => {
            const [standard_ref, standard_version] = event.target.value.split('|');
            setSource(value => ({ ...value, standard_ref, standard_version }));
          }}><option value="|">Select an available relationship</option>{preview.snapshot.programme.standard_options.map(option =>
            <option key={`${option.standard_ref}|${option.standard_version}`} value={`${option.standard_ref}|${option.standard_version}`}>{option.standard_ref} · v{option.standard_version}</option>)}</select>
        </label>}
        {(preview.performance_warnings.length > 0 || preview.conflicts.length > 0 || preview.missing_fields.length > 0) && <div className="space-y-2 rounded-lg bg-amber-50 p-3 text-sm text-amber-950">
          {[...preview.performance_warnings, ...preview.conflicts, ...preview.missing_fields].map(message => <p key={message}>{message}</p>)}
        </div>}
        <div className="overflow-x-auto rounded-lg border border-background-200">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-background-100 text-foreground-700"><tr><th className="px-3 py-2">Record type</th><th className="px-3 py-2">Records</th><th className="px-3 py-2">Review</th></tr></thead>
            <tbody className="divide-y divide-background-200">
              <tr><td className="px-3 py-2 font-medium">Programme</td><td className="px-3 py-2 break-words">{preview.snapshot.programme.name}</td><td className="px-3 py-2"><State value={preview.snapshot.programme.import_status} /></td></tr>
              <tr><td className="px-3 py-2 font-medium">Cohorts</td><td className="px-3 py-2">{preview.snapshot.counts.cohorts}</td><td className="px-3 py-2"><StateSummary rows={preview.snapshot.cohorts} /></td></tr>
              <tr><td className="px-3 py-2 font-medium">Groups</td><td className="px-3 py-2">{preview.snapshot.counts.groups}</td><td className="px-3 py-2"><StateSummary rows={preview.snapshot.groups} /></td></tr>
              <tr><td className="px-3 py-2 font-medium">Modules / topics</td><td className="px-3 py-2">{preview.snapshot.counts.modules} / {preview.snapshot.counts.weekly_topics}</td><td className="px-3 py-2"><StateSummary rows={preview.snapshot.modules} /></td></tr>
              <tr><td className="px-3 py-2 font-medium">Components</td><td className="px-3 py-2">{preview.snapshot.counts.active_components ?? 0} active / {preview.snapshot.counts.components ?? 0} total</td><td className="px-3 py-2">Read-only planned OTJ source</td></tr>
              <tr><td className="px-3 py-2 font-medium">KSB definitions</td><td className="px-3 py-2">{preview.snapshot.counts.ksbs}</td><td className="px-3 py-2">Mapped in PostgreSQL</td></tr>
            </tbody>
          </table>
        </div>
        <details className="rounded-lg border border-background-200 bg-background-50 p-3 text-sm">
          <summary className={`cursor-pointer font-semibold ${focus}`}>Review all cohorts and groups</summary>
          <div className="mt-3 grid gap-4 xl:grid-cols-2">
            <div className="overflow-x-auto"><table className="min-w-full text-left text-sm">
              <caption className="pb-2 text-left font-semibold">All cohorts ({preview.snapshot.cohorts.length})</caption>
              <thead><tr><th className="px-2 py-1">Cohort</th><th className="px-2 py-1">Start</th><th className="px-2 py-1">Training end</th><th className="px-2 py-1">LMS status</th><th className="px-2 py-1">Import</th></tr></thead>
              <tbody>{preview.snapshot.cohorts.map(cohort => <tr key={cohort.id} className="border-t border-background-200">
                <td className="px-2 py-1">{cohort.name}</td><td className="px-2 py-1">{cohort.start_date}</td>
                <td className="px-2 py-1">{cohort.training_end_date}</td><td className="px-2 py-1">{cohort.source_status || 'Not recorded'}</td>
                <td className="px-2 py-1"><State value={cohort.import_status} /></td>
              </tr>)}</tbody>
            </table></div>
            <div className="overflow-x-auto"><table className="min-w-full text-left text-sm">
              <caption className="pb-2 text-left font-semibold">All groups ({preview.snapshot.groups.length})</caption>
              <thead><tr><th className="px-2 py-1">Group</th><th className="px-2 py-1">Cohort ID</th><th className="px-2 py-1">Schedule</th><th className="px-2 py-1">LMS status</th><th className="px-2 py-1">Import</th></tr></thead>
              <tbody>{preview.snapshot.groups.map(group => <tr key={group.id} className="border-t border-background-200">
                <td className="px-2 py-1">{group.name}</td><td className="px-2 py-1 break-all">{group.cohort_id}</td>
                <td className="px-2 py-1">{group.weekday && group.start_time && group.end_time ? `Day ${group.weekday} · ${group.start_time}–${group.end_time}` : 'Missing'}</td>
                <td className="px-2 py-1">{group.source_status || 'Not recorded'}</td><td className="px-2 py-1"><State value={group.import_status} /></td>
              </tr>)}</tbody>
            </table></div>
          </div>
        </details>
        <details className="rounded-lg border border-background-200 bg-background-50 p-3 text-sm">
          <summary className={`cursor-pointer font-semibold ${focus}`}>Review module schedules and planned OTJ hours</summary>
          <div className="mt-3 overflow-x-auto"><table className="min-w-full text-left text-sm"><thead><tr>
            <th className="px-2 py-1">Module</th><th className="px-2 py-1">Relationship</th><th className="px-2 py-1">Start</th><th className="px-2 py-1">End</th><th className="px-2 py-1">Weeks</th><th className="px-2 py-1">Planned OTJ</th><th className="px-2 py-1">LMS status</th>
          </tr></thead><tbody>{preview.snapshot.modules.map(module => <tr key={module.id} className="border-t border-background-200">
            <td className="px-2 py-1">{module.name}</td><td className="px-2 py-1">{(module.relationship ?? 'unclassified').replaceAll('_', ' ')}</td>
            <td className="px-2 py-1">{module.start_date ?? 'Missing'}</td><td className="px-2 py-1">{module.end_date ?? 'Missing'}</td>
            <td className="px-2 py-1">{module.source_curriculum?.week_count ?? 'Missing'}</td><td className="px-2 py-1"><Hours value={module.source_curriculum?.planned_otj_hours} /></td>
            <td className="px-2 py-1">{module.source_status || 'Not recorded'}</td>
          </tr>)}</tbody></table></div>
          <div className="mt-4 space-y-2">{preview.snapshot.modules.map(module => <details key={module.id} className="rounded-lg border border-background-200 p-3">
            <summary className={`cursor-pointer font-medium ${focus}`}>{module.name} · {module.source_curriculum?.week_count ?? 'Missing'} weeks · <Hours value={module.source_curriculum?.planned_otj_hours} /></summary>
            <dl className="mt-2 grid gap-2 text-xs sm:grid-cols-4">
              <div><dt className="text-foreground-600">Relationship</dt><dd>{(module.relationship ?? 'unclassified').replaceAll('_', ' ')}</dd></div>
              <div><dt className="text-foreground-600">Start</dt><dd>{module.start_date ?? 'Missing'}</dd></div>
              <div><dt className="text-foreground-600">End</dt><dd>{module.end_date ?? 'Missing'}</dd></div>
              <div><dt className="text-foreground-600">Hours state</dt><dd>{module.source_curriculum?.hours_state?.replaceAll('_', ' ') ?? 'Missing curriculum'}</dd></div>
            </dl>
            {(module.source_curriculum?.weeks ?? []).length === 0 ? <p className="mt-3 text-amber-800">No active curriculum weeks were returned.</p> :
              <div className="mt-3 space-y-2">{module.source_curriculum?.weeks?.map(week => <details key={`${module.id}-${week.id ?? week.week}`} className="rounded-md bg-background-100 p-2">
                <summary className={`cursor-pointer ${focus}`}><strong>Week {week.week}</strong> · {week.content || 'Untitled'} · <Hours value={week.planned_otj_hours} /></summary>
                <div className="mt-2 overflow-x-auto"><table className="min-w-full text-left text-xs">
                  <thead><tr><th className="px-2 py-1">Component ID</th><th className="px-2 py-1">Type</th><th className="px-2 py-1">Status</th><th className="px-2 py-1">Planned OTJ</th></tr></thead>
                  <tbody>{week.components.map(component => <tr key={component.id} className="border-t border-background-200">
                    <td className="px-2 py-1 break-all">{component.id}</td><td className="px-2 py-1">{component.type}</td>
                    <td className="px-2 py-1">{component.source_status}</td><td className="px-2 py-1"><Hours value={component.planned_otj_hours} /></td>
                  </tr>)}</tbody>
                </table></div>
              </details>)}</div>}
          </details>)}</div>
        </details>
        <details className="rounded-lg border border-background-200 bg-background-50 p-3 text-sm">
          <summary className={`cursor-pointer font-semibold ${focus}`}>Review module KSB mapping weights</summary>
          <p className="mt-2 text-foreground-600">Source totals are mapping weights, not percentages. Hard weights alone contribute to readiness; Soft and Possible remain for source auditing.</p>
          {preview.snapshot.modules.map(module => <section key={module.id} className="mt-3 border-t border-background-200 pt-3">
            <h4 className="font-semibold">{module.name}</h4>
            <ul className="mt-2 grid gap-2 sm:grid-cols-2">
              {Object.entries(module.ksb_weights ?? {}).map(([ksbId, weight]) => <li key={ksbId} className="rounded-md bg-background-100 p-2">
                <strong>{preview.snapshot.ksbs.find(row => row.id === ksbId)?.code ?? ksbId}</strong> ·
                Total Mapping Weight {weight.total_weight} · {weight.mapping_count} mappings
                <span className="block text-xs text-foreground-600">Hard {weight.hard_count} ({weight.hard_weight}) · Soft {weight.soft_count} ({weight.soft_weight}) · Possible {weight.possible_count} ({weight.possible_weight})</span>
                <span className="block text-xs text-foreground-600">Main {weight.main_count} ({weight.main_weight}) · Secondary {weight.secondary_count} ({weight.secondary_weight}){weight.possible_classification_count == null ? '' : ` · Possible classification ${weight.possible_classification_count} (${weight.possible_classification_weight})`}</span>
              </li>)}
            </ul>
          </section>)}
        </details>
        {preview.existing_programme ? <section className="space-y-3 rounded-lg border border-background-200 bg-background-50 p-3" aria-labelledby="saved-pricing-title">
          <div><h3 id="saved-pricing-title" className="font-semibold">Existing Enrolment pricing</h3>
            <p className="text-sm text-foreground-700">These saved values will be reused unchanged. Edit pricing only from the Pricing Breakdown tab.</p></div>
          <dl className="grid gap-3 text-sm sm:grid-cols-4">
            <div><dt className="text-foreground-600">Total per apprentice</dt><dd className="font-medium"><SavedValue value={preview.existing_programme.pricing.total_cost == null ? null : `£${preview.existing_programme.pricing.total_cost}`} /></dd></div>
            <div><dt className="text-foreground-600">EPA cost</dt><dd className="font-medium"><SavedValue value={preview.existing_programme.pricing.epa_cost == null ? null : `£${preview.existing_programme.pricing.epa_cost}`} /></dd></div>
            <div><dt className="text-foreground-600">Funding band maximum</dt><dd className="font-medium"><SavedValue value={preview.existing_programme.pricing.funding_band_maximum == null ? null : `£${preview.existing_programme.pricing.funding_band_maximum}`} /></dd></div>
            <div><dt className="text-foreground-600">EPA organisation</dt><dd className="font-medium"><SavedValue value={preview.existing_programme.pricing.epao} /></dd></div>
          </dl>
        </section> : <fieldset className="space-y-3">
          <legend className="font-semibold">Enrolment-owned programme fields</legend>
          <p className="text-sm text-foreground-700">Pricing is required only when creating the programme. LMS never supplies or overwrites these values.</p>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1 text-sm font-medium">Total per apprentice (£)<input className={catalogueInput} inputMode="numeric" pattern="[0-9]*" required value={pricing.total_cost} onChange={event => setPricing(value => ({ ...value, total_cost: event.target.value.replace(/\D/g, '') }))} /></label>
            <label className="space-y-1 text-sm font-medium">EPA cost (£)<input className={catalogueInput} inputMode="numeric" pattern="[0-9]*" required value={pricing.epa_cost} onChange={event => setPricing(value => ({ ...value, epa_cost: event.target.value.replace(/\D/g, '') }))} /></label>
            <label className="space-y-1 text-sm font-medium">Funding band maximum (£)<input className={catalogueInput} inputMode="numeric" pattern="[0-9]*" value={pricing.funding_band_maximum} onChange={event => setPricing(value => ({ ...value, funding_band_maximum: event.target.value.replace(/\D/g, '') }))} /></label>
            <label className="space-y-1 text-sm font-medium">EPA organisation<input className={catalogueInput} maxLength={200} value={pricing.epao} onChange={event => setPricing(value => ({ ...value, epao: event.target.value }))} /></label>
          </div>
        </fieldset>}
        <fieldset className="space-y-3">
          <legend className="font-semibold">Enrolment-owned module counts</legend>
          <p className="text-sm text-foreground-700">Saved counts are preserved. For a new module, leave both fields blank to configure them later; enter 0 only when zero is the intended value.</p>
          {preview.snapshot.modules.map(module => {
            const saved = preview.existing_programme?.module_counts[module.id];
            return <div key={module.id} className="rounded-lg border border-background-200 bg-background-50 p-3">
            <p className="font-medium">{module.name}</p>
            <p className="text-xs text-foreground-600">{module.sessions} sessions</p>
            {module.import_status !== 'new' ? <dl className="mt-3 grid gap-3 text-sm sm:grid-cols-2">
              <div><dt className="font-medium">Progress Reviews</dt><dd><SavedValue value={saved?.reviews} /></dd></div>
              <div><dt className="font-medium">Books</dt><dd><SavedValue value={saved?.books} /></dd></div>
            </dl> : <div className="mt-3 grid gap-3 sm:grid-cols-2">
              {(['reviews', 'books'] as const).map(field => <label key={field} className="space-y-1 text-sm font-medium">
                {field === 'reviews' ? 'Progress Reviews' : 'Books'}
                <input className={catalogueInput} type="number" inputMode="numeric" min="0" max="10000" step="1"
                  value={moduleCounts[module.id]?.[field] ?? ''} onChange={event => setModuleCounts(current => ({
                    ...current, [module.id]: { ...current[module.id], [field]: event.target.value },
                  }))} />
              </label>)}
            </div>}
          </div>;})}
        </fieldset>
        {preview.performance_warnings.length > 0 && <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1 accent-primary-600" checked={acknowledged} onChange={event => setAcknowledged(event.target.checked)} />I reviewed the LMS query and payload warnings.</label>}
        <div className="flex flex-wrap gap-2">
          <button type="button" className={`${btnPrimary} ${focus}`} disabled={busy || !preview.can_import || !pricingReady || !countsReady || (preview.performance_warnings.length > 0 && !acknowledged)} onClick={approveImport}>{busy ? 'Revalidating and importing…' : 'Approve & Import'}</button>
          <button type="button" className={secondary} disabled={busy} onClick={previewImport}>Refresh preview</button>
        </div>
      </div>}

      {updates && <div className="space-y-4">
        <MetricSummary metrics={updates.metrics} />
        {updates.record_counts && <dl className="flex flex-wrap gap-3 text-sm">{Object.entries(updates.record_counts).map(([state, count]) =>
          <div key={state} className="rounded-lg bg-background-100 px-3 py-2"><dt className="capitalize">{state}</dt><dd className="font-semibold tabular-nums">{count}</dd></div>)}</dl>}
        {updates.performance_warnings.length > 0 && <div className="rounded-lg bg-amber-50 p-3 text-sm text-amber-950">{updates.performance_warnings.map(item => <p key={item}>{item}</p>)}</div>}
        {!updates.has_changes ? <p role="status" className="rounded-lg bg-emerald-50 p-3 text-sm text-emerald-900">No changes detected. Linked LMS records match the last approved state.</p> : <fieldset className="space-y-2">
          <legend className="font-semibold">Review Changes</legend>
          {applicable.length > 0 && <label className="flex items-center gap-2 rounded-lg bg-background-100 p-3 text-sm font-medium">
            <input type="checkbox" aria-label="Select all eligible changes" checked={selected.length === applicable.length}
              onChange={event => selectAllEligible(event.target.checked)} />Select all eligible changes ({applicable.length})
          </label>}
          {groupedChanges.map(group => <div key={group.key} className="space-y-2 rounded-lg border border-background-200 p-2">
            {group.rows.length > 1 && <h3 className="px-1 text-sm font-semibold">Module: {group.rows[0].display_name ?? updates.snapshot?.modules.find(module => module.id === group.rows[0].source_id)?.name ?? 'Unnamed module'}</h3>}
            {group.rows.map(change => {
            const selectable = change.state === 'new' || change.state === 'modified';
            const canArchive = change.state === 'missing_source' && change.entity_type !== 'programme';
            const checked = selectable ? selected.includes(change.key) : archiveSelected.includes(change.key);
            const newModule = change.state === 'new' && change.entity_type === 'module_template'
              ? updates.snapshot?.modules.find(module => module.id === change.source_id) : undefined;
            const incomingModule = change.entity_type === 'module_template' || change.entity_type === 'module_delivery'
              ? updates.snapshot?.modules.find(module => module.id === change.source_id) : undefined;
            const namedRecord = change.display_name ?? incomingModule?.name ??
              (change.entity_type === 'cohort' ? updates.snapshot?.cohorts?.find(item => item.id === change.source_id)?.name :
                change.entity_type === 'group' ? updates.snapshot?.groups?.find(item => item.id === change.source_id)?.name : undefined) ?? change.source_id;
            return <label key={change.key} className="flex min-w-0 items-start gap-3 rounded-lg bg-background-50 p-3 text-sm">
              <input type="checkbox" className="mt-1 accent-primary-600" disabled={!selectable && !canArchive} checked={checked} aria-label={canArchive ? `Archive missing ${entityLabel(change.entity_type)} ${namedRecord}` : `Select ${entityLabel(change.entity_type)} ${namedRecord}`}
                onChange={event => selectable
                  ? setSelected(current => event.target.checked ? selectWithDependencies(current, change.key, updates) : deselectWithDependents(current, change.key, updates))
                  : setArchiveSelected(current => event.target.checked ? [...current, change.key] : current.filter(key => key !== change.key))} />
              <span className="min-w-0 flex-1"><span className="flex flex-wrap items-center gap-2"><strong className="break-words">{entityLabel(change.entity_type)}: {namedRecord}</strong><State value={change.state} /></span>
                {change.fields.length > 0 ? <div className="mt-2 overflow-x-auto"><table className="min-w-full text-left text-xs text-foreground-700">
                  <thead><tr><th className="py-1 pr-3">Field</th><th className="py-1 pr-3">Existing</th><th className="py-1">Incoming from LMS</th></tr></thead>
                  <tbody>{change.fields.map(field => <tr key={field.field} className="border-t border-background-200">
                    <th className="py-1 pr-3 font-medium capitalize">{field.field.replaceAll('_', ' ')}</th>
                    <td className="py-1 pr-3 break-words">{reviewValue(field.field, field.before)}</td>
                    <td className="py-1 break-words">{reviewValue(field.field, field.after)}</td>
                  </tr>)}</tbody></table></div> : <div className="mt-2 grid gap-3 rounded-lg bg-background-100 p-2 text-xs sm:grid-cols-2">
                  <div><strong>Existing in Enrolment</strong><ReviewValues values={change.existing_values} absent="Not saved" /></div>
                  <div><strong>Incoming from LMS</strong><ReviewValues values={change.incoming_values} absent="Removed from LMS" /></div>
                </div>}
                {change.fields.some(field => field.impact === 'source_audit_only') &&
                  <span className="mt-1 block text-foreground-600">Source audit only: Soft/Possible changes do not change Hard readiness or repin deliveries.</span>}
                {incomingModule && <dl className="mt-2 grid gap-2 rounded-lg bg-background-100 p-2 text-xs sm:grid-cols-4">
                  <div><dt className="text-foreground-600">Incoming module</dt><dd>{incomingModule.name}</dd></div>
                  <div><dt className="text-foreground-600">Incoming dates</dt><dd>{incomingModule.start_date ?? 'Missing'} → {incomingModule.end_date ?? 'Missing'}</dd></div>
                  <div><dt className="text-foreground-600">Incoming weeks</dt><dd>{incomingModule.source_curriculum?.week_count ?? 'Missing'}</dd></div>
                  <div><dt className="text-foreground-600">Incoming planned OTJ</dt><dd><Hours value={incomingModule.source_curriculum?.planned_otj_hours} /></dd></div>
                </dl>}
                {newModule && <div className="mt-2 rounded-lg bg-background-100 p-2">
                  <strong>New module Hard weights ({Object.keys(newModule.ksb_weights).length} KSBs)</strong>
                  <ul className="mt-2 max-h-48 space-y-1 overflow-y-auto text-foreground-700">{Object.entries(newModule.ksb_weights).map(([ksbId, weight]) =>
                    <li key={ksbId}>{updates.snapshot?.ksbs.find(ksb => ksb.id === ksbId)?.code ?? ksbId}: Hard {weight.hard_weight} ({weight.hard_count} mappings); Soft {weight.soft_weight}; Possible {weight.possible_weight}</li>)}</ul>
                </div>}
                {canArchive && <span className="mt-1 block text-amber-900">Optional explicit archive. The record is never deleted automatically.</span>}
                {!selectable && !canArchive && <span className="mt-1 block text-amber-900">Manual review required. This record will not be deleted or overwritten.</span>}
                {selectable && requiredApprovalKeys(change, updates).length > 0 && <span className="mt-1 block text-foreground-600">Required new parent or related records are selected together.</span>}
              </span>
            </label>;
            })}
          </div>)}
        </fieldset>}
        <div className="flex flex-wrap gap-2">
          {(applicable.length > 0 || archivable.length > 0) && <button type="button" className={`${btnPrimary} ${focus}`} disabled={busy || (!selected.length && !archiveSelected.length)} onClick={applyChanges}>{busy ? 'Revalidating and applying…' : 'Approve & Apply Changes'}</button>}
          <button type="button" className={secondary} disabled={busy} onClick={checkForUpdates}>Check again</button>
          <button type="button" className={secondary} disabled={busy} onClick={() => setOpen(false)}>Cancel</button>
        </div>
      </div>}
    </section>}
  </div>;
}
