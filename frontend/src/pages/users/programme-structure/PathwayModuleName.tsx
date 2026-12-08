import { useId, useState } from 'react';
import { btnSecondary, inputClass } from '@/pages/users/components/ui';

export interface ModuleNameOption {
  name: string;
  cohorts: { id: string; name: string; groups: string[] }[];
}
export interface CohortModuleOption {
  moduleId: string; name: string; bindings: { moduleId: string; revisionId: string }[];
  deliveries: { id: string; groupId: string; group: string; cohortId: string; cohort: string }[];
}
const nameKey = (value: string) => value.normalize('NFKC').trim().replace(/\s+/g, ' ').toLowerCase();

/** An explicit name choice only: no identities, academic equivalence or assignments. */
export function PathwayModuleName({ value, label, options, onChange, moduleOptions, bindings, onBind }: {
  value: string; label: string; options?: ModuleNameOption[]; onChange: (name: string) => void;
  moduleOptions?: CohortModuleOption[]; bindings?: { moduleId: string; revisionId: string }[];
  onBind?: (bindings: { moduleId: string; revisionId: string }[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const id = useId();
  const matching = options?.filter(option => nameKey(option.name) === nameKey(value)) ?? [];
  const shown = options?.filter(option => nameKey(`${option.name} ${option.cohorts.map(c => c.name).join(' ')}`).includes(nameKey(query))) ?? [];
  const mapped = moduleOptions?.find(o => bindings?.some(b => b.moduleId === o.moduleId));
  return <div className="min-w-0 flex-1">
    <textarea rows={2} maxLength={500} aria-label={label}
      className="w-full min-w-0 resize-y rounded-md border border-transparent bg-transparent p-2 text-base font-semibold leading-relaxed text-slate-800 hover:border-purple-200 focus:border-purple-400 focus:bg-purple-50 focus:outline-none focus:ring-2 focus:ring-purple-200"
      value={value} onChange={event => onChange(event.target.value)} />
    {moduleOptions && <>
      <button type="button" className="px-2 text-left text-xs text-purple-800 underline" aria-expanded={open} aria-controls={id}
        aria-label={`Map ${value || 'module'} from this cohort`} onClick={() => { setOpen(!open); setQuery(''); }}>Choose from Programme Structure</button>
      <p className={`px-2 pt-1 text-xs ${mapped ? 'text-slate-600' : 'text-amber-800'}`}>
        {mapped ? `Mapped: ${mapped.name} · ${[...new Set(mapped.deliveries.map(d => d.group))].join(', ')}` : 'Unmapped in this cohort. Choose a scheduled academic module.'}
      </p>
      {open && <div id={id} className="mt-2 rounded-lg border border-purple-200 bg-purple-50 p-2">
        <label className="block text-xs">Search this cohort’s modules<input className={inputClass} value={query} onChange={event => setQuery(event.target.value)} /></label>
        <ul aria-label={`Cohort modules for ${value || 'module'}`} className="mt-2 max-h-60 space-y-1 overflow-y-auto">
          {moduleOptions.filter(o => nameKey(o.name).includes(nameKey(query))).map(option => <li key={option.moduleId}>
            <button type="button" data-module-id={option.moduleId} className="w-full rounded-md bg-white p-2 text-left hover:bg-purple-100" onClick={() => { onBind?.(option.bindings); setOpen(false); }}>
              <span className="block text-sm font-medium">{option.name}</span>
              <span className="block text-xs text-slate-600">{[...new Set(option.deliveries.map(d => d.group))].join(', ')} · {option.deliveries.length} deliveries</span>
            </button></li>)}
        </ul>
        {!moduleOptions.filter(o => nameKey(o.name).includes(nameKey(query))).length && <p className="py-2 text-xs">No suitable scheduled module in this cohort. The mapping remains unavailable.</p>}
        <div className="mt-2 flex gap-2"><button type="button" className={btnSecondary} onClick={() => setOpen(false)}>Close</button>
          {!!bindings?.length && <button type="button" className={btnSecondary} onClick={() => { onBind?.([]); setOpen(false); }}>Clear mapping</button>}</div>
      </div>}
    </>}
    {options && <>
      <button type="button" className="px-2 text-left text-xs text-purple-800 underline" aria-expanded={open} aria-controls={id}
        aria-label={`Choose existing name for ${value || 'module'}`} onClick={() => { setOpen(!open); setQuery(''); }}>Choose from Programme Structure</button>
      <p className={`px-2 pt-1 text-xs ${matching.length ? 'text-slate-600' : 'text-amber-800'}`}>
        {matching.length ? `Available in: ${[...new Set(matching.flatMap(m => m.cohorts.map(c => c.name)))].join(', ')}` : 'No exact name match in scheduled modules.'}
      </p>
      {open && <div id={id} className="mt-2 rounded-lg border border-purple-200 bg-purple-50 p-2">
        <label className="block text-xs">Search modules or cohorts<input className={inputClass} value={query} onChange={event => setQuery(event.target.value)} /></label>
        <ul aria-label={`Programme Structure names for ${value || 'module'}`} className="mt-2 max-h-60 space-y-1 overflow-y-auto">
          {shown.map(option => <li key={option.name}><button type="button" className="w-full rounded-md bg-white p-2 text-left hover:bg-purple-100"
            onClick={() => { onChange(option.name); setOpen(false); }}>
            <span className="block text-sm font-medium">{option.name}</span>{' '}
            <span className="block text-xs text-slate-600">{option.cohorts.map(c => `${c.name} (${c.groups.join(', ')})`).join(' · ')}</span>
          </button></li>)}
        </ul>
        {!shown.length && <p className="py-2 text-xs">No matching scheduled modules. Try another name or cohort.</p>}
        <button type="button" className={`${btnSecondary} mt-2`} onClick={() => setOpen(false)}>Close names</button>
      </div>}
    </>}
  </div>;
}
