import { useEffect, useState } from 'react';
import { BriefcaseBusiness, Pencil, Plus } from 'lucide-react';
import type { LearnerKind } from '@/api/learnerDetail';
import { DatePickerField } from '@/components/feature/DatePickerField';
import { fetchEmploymentStatuses, saveEmploymentStatus, type EmploymentStatusRecord } from '@/api/employmentStatus';
import {
  EMPLOYMENT_STATUS_OPTIONS, LENGTH_OF_UNEMPLOYMENT_OPTIONS, STATE_BENEFIT_OPTIONS,
} from '../wizard/ilrLearnerDetailsOptions';

const inputClass = 'w-full rounded-lg border border-foreground-200 bg-white px-3 py-2 text-sm text-foreground-900 focus:border-primary-500 focus:outline-none focus:ring-2 focus:ring-primary-100';
const labelClass = 'mb-1 block text-xs font-medium text-foreground-700';

function displayDate(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return 'Effective date needed';
  const [year, month, day] = value.split('-');
  return `${day}/${month}/${year}`;
}

function BooleanSelect({ label, value, onChange, required = false }: { label: string; value: boolean | null | undefined; onChange: (value: boolean | null) => void; required?: boolean }) {
  return <label><span className={labelClass}>{label}{required ? ' *' : ''}</span><select required={required} className={inputClass} value={value === true ? 'yes' : value === false ? 'no' : ''}
    onChange={(event) => onChange(event.target.value === '' ? null : event.target.value === 'yes')}>
    <option value="">Select...</option><option value="yes">Yes</option><option value="no">No</option>
  </select></label>;
}

export function EmploymentStatusCard({ kind, learnerId }: { kind: LearnerKind; learnerId: string }) {
  const [records, setRecords] = useState<EmploymentStatusRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [editing, setEditing] = useState<{ previousDate?: string; record: Partial<EmploymentStatusRecord> } | null>(null);
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    let live = true;
    setLoading(true);
    fetchEmploymentStatuses(kind, learnerId).then((data) => { if (live) { setRecords(data.records); setError(''); } })
      .catch((cause) => { if (live) setError(cause instanceof Error ? cause.message : 'Could not load employment status.'); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [kind, learnerId]);

  const change = (key: keyof EmploymentStatusRecord, value: string | boolean | null) =>
    setEditing((state) => state ? { ...state, record: { ...state.record, [key]: value } } : state);
  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!editing) return;
    setSaving(true); setError('');
    try {
      const result = await saveEmploymentStatus(kind, learnerId, editing.record, editing.previousDate);
      setRecords(result.records); setEditing(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not save employment status.');
    } finally { setSaving(false); }
  };
  const initialNeedsDate = records.length === 1 && records[0].source === 'onboarding'
    && !records[0].dateStatusApplies;
  const editInitial = () => { setError(''); setEditing({ previousDate: '', record: { ...records[0] } }); };
  const paid = editing?.record.employmentStatus === 'In paid employment';
  const unemployed = editing?.record.employmentStatus?.startsWith('Not in paid employment');
  const known = paid || unemployed;
  return <section className="ep-card rounded-2xl border border-foreground-200/60 bg-background-50 shadow-sm" aria-labelledby="employment-status-title">
    <div className="flex items-center gap-3 border-b border-foreground-100 px-4 py-3">
      <span className="rounded-xl bg-primary-50 p-2 text-primary-700"><BriefcaseBusiness size={18} aria-hidden="true" /></span>
      <h2 id="employment-status-title" className="text-sm font-semibold text-foreground-900">Employment Status</h2>
    </div>
    <div className="p-4 sm:p-5">
      {loading ? <p className="text-sm text-foreground-500">Loading employment status...</p> : records.length === 0
        ? <p className="text-sm text-foreground-500">No employment status recorded yet.</p>
        : <div className="divide-y divide-foreground-100 rounded-xl border border-foreground-100 bg-white">
          {records.map((record, index) => <div key={`${record.dateStatusApplies || 'onboarding'}-${index}`} className="flex items-center justify-between gap-3 px-4 py-3">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <strong className="text-sm text-foreground-900">{record.statusCode ? `${record.statusCode} - ` : ''}{record.employmentStatus}</strong>
                {record.current && <span className="rounded-full border border-primary-100 bg-primary-50 px-2 py-0.5 text-xs font-semibold text-primary-700">Current</span>}
                {record.pendingReview && <span className="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-700">Needs date</span>}
              </div>
              <div className="mt-1 text-xs text-foreground-500">{displayDate(record.dateStatusApplies)}</div>
            </div>
            <button type="button" aria-label={`Edit employment status ${record.dateStatusApplies || 'from onboarding'}`}
              className="rounded-lg p-2 text-primary-700 hover:bg-primary-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-500"
              onClick={() => { setError(''); setEditing({ previousDate: record.source === 'onboarding' ? '' : record.dateStatusApplies, record: { ...record } }); }}><Pencil size={16} aria-hidden="true" /></button>
          </div>)}
        </div>}
      <button type="button" disabled={initialNeedsDate} className="mt-4 inline-flex items-center gap-1 text-sm font-semibold text-primary-700 hover:text-primary-800 disabled:cursor-not-allowed disabled:opacity-50"
        onClick={() => { setError(''); setEditing({ record: {} }); }}><Plus size={16} aria-hidden="true" /> Add employment status</button>
      {initialNeedsDate && <p className="mt-1 text-xs text-foreground-600">The onboarding answer has no evidenced effective date. <button type="button" className="font-semibold text-primary-700 underline" onClick={editInitial}>Edit initial status</button> to set its date before adding a later record.</p>}
      {editing && <form onSubmit={save} className="mt-4 rounded-xl border border-primary-100 bg-primary-50/30 p-4">
        <h3 className="mb-4 text-sm font-semibold text-foreground-900">{editing.previousDate === undefined ? 'Add employment status' : 'Edit employment status'}</h3>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="sm:col-span-2"><span className={labelClass}>Employment status *</span><select required className={inputClass} value={editing.record.employmentStatus || ''} onChange={(e) => change('employmentStatus', e.target.value)}>
            <option value="">Select...</option>{EMPLOYMENT_STATUS_OPTIONS.map((option) => <option key={option.code} value={option.label}>{option.code} - {option.label}</option>)}
          </select></label>
          <DatePickerField label="Date Status Applies" required value={editing.record.dateStatusApplies || ''} onChange={(value) => change('dateStatusApplies', value)} />
          {paid && <><DatePickerField label="Start date with Employer" required value={editing.record.employmentStartDate || ''} onChange={(value) => change('employmentStartDate', value)} />
          <label><span className={labelClass}>Job title *</span><input required className={inputClass} value={editing.record.jobTitle || ''} onChange={(e) => change('jobTitle', e.target.value)} /></label>
          <label><span className={labelClass}>Working hours per week *</span><input required type="number" min="0.01" max="168" step="0.01" className={inputClass} value={editing.record.workingHoursPerWeek || ''} onChange={(e) => change('workingHoursPerWeek', e.target.value)} /></label>
          <BooleanSelect required label="Self-employed" value={editing.record.selfEmployed} onChange={(value) => change('selfEmployed', value)} /></>}
          {known && <BooleanSelect required label="Full-time education" value={editing.record.fullTimeEducation} onChange={(value) => change('fullTimeEducation', value)} />}
          {unemployed && <><BooleanSelect required label="Volunteers" value={editing.record.volunteers} onChange={(value) => change('volunteers', value)} />
          <label><span className={labelClass}>Length of unemployment *</span><select required className={inputClass} value={editing.record.lengthOfUnemployment || ''} onChange={(e) => change('lengthOfUnemployment', e.target.value)}><option value="">Select...</option>{LENGTH_OF_UNEMPLOYMENT_OPTIONS.map((option) => <option key={option.code} value={option.label}>{option.label}</option>)}</select></label></>}
          {known && <label><span className={labelClass}>State benefits *</span><select required className={inputClass} value={editing.record.stateBenefits || ''} onChange={(e) => change('stateBenefits', e.target.value)}><option value="">Select...</option>{STATE_BENEFIT_OPTIONS.map((option) => <option key={option.label} value={option.label}>{option.label}</option>)}</select></label>}
          {known && editing.record.stateBenefits && editing.record.stateBenefits !== 'None' && <label><span className={labelClass}>Benefit claim basis *</span><select required className={inputClass} value={editing.record.benefitClaimBasis || ''} onChange={(e) => change('benefitClaimBasis', e.target.value)}><option value="">Select...</option><option value="In my own right">In my own right</option><option value="As part a joint claim">As part a joint claim</option></select></label>}
          {paid && <label><span className={labelClass}>Agreement identifier (optional for draft)</span><input className={inputClass} maxLength={7} value={editing.record.agreementIdentifier || ''} onChange={(e) => change('agreementIdentifier', e.target.value)} />
            <span className="mt-1 block text-xs text-foreground-600">Enter the employer Agreement ID when the apprenticeship contract requires it. Reporting Readiness will flag a missing ID before export.</span></label>}
        </div>
        <div className="mt-4 flex gap-2"><button type="submit" disabled={saving} className="rounded-lg bg-primary-700 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">{saving ? 'Saving...' : 'Save status'}</button>
          <button type="button" className="rounded-lg border border-foreground-200 px-4 py-2 text-sm text-foreground-700" onClick={() => { setEditing(null); setError(''); }}>Cancel</button></div>
      </form>}
      {error && <p role="alert" className="mt-3 text-sm text-error-700">{error}</p>}
    </div>
  </section>;
}
