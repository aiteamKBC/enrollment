import { useEffect, useState, type FormEvent } from 'react';
import { GraduationCap, Pencil } from 'lucide-react';
import { DatePickerField } from '@/components/feature/DatePickerField';
import { fetchEducationLevelDate, saveEducationLevelDate, type EducationLevelDate } from '@/api/educationLevelDate';
import type { LearnerKind } from '@/api/learnerDetail';
import { PRIOR_ATTAINMENT_OPTIONS } from '../wizard/ilrLearnerDetailsOptions';

function displayDate(value: string) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  return match ? `${match[3]}/${match[2]}/${match[1]}` : 'Admin review needed';
}

export function EducationLevelDateCard({ kind, learnerId }: { kind: LearnerKind; learnerId: string }) {
  const [details, setDetails] = useState<EducationLevelDate | null>(null);
  const [date, setDate] = useState('');
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    let live = true;
    fetchEducationLevelDate(kind, learnerId).then((result) => {
      if (live) { setDetails(result); setDate(result.dateLevelAppliesFrom); setError(''); }
    }).catch((cause) => { if (live) setError(cause instanceof Error ? cause.message : 'Could not load education level.'); });
    return () => { live = false; };
  }, [kind, learnerId]);
  const save = async (event: FormEvent) => {
    event.preventDefault(); setSaving(true); setError('');
    try {
      const result = await saveEducationLevelDate(kind, learnerId, date);
      setDetails(result); setDate(result.dateLevelAppliesFrom); setEditing(false);
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not save the date.'); }
    finally { setSaving(false); }
  };
  const options = details?.educationLevel && !PRIOR_ATTAINMENT_OPTIONS.some(option => option.label === details.educationLevel)
    ? [details.educationLevel, ...PRIOR_ATTAINMENT_OPTIONS.map(option => option.label)]
    : PRIOR_ATTAINMENT_OPTIONS.map(option => option.label);
  return <section className="ep-card rounded-2xl border border-foreground-200/60 bg-background-50 shadow-sm" aria-labelledby="education-level-title">
    <div className="flex items-center gap-3 border-b border-foreground-100 px-4 py-3">
      <span className="rounded-xl bg-primary-50 p-2 text-primary-700"><GraduationCap size={18} aria-hidden="true" /></span>
      <h2 id="education-level-title" className="text-sm font-semibold text-foreground-900">Education Level</h2>
    </div>
    <div className="p-4 sm:p-5">
      {!details ? <p className="text-sm text-foreground-500">Loading education level...</p> : <>
        <label className="block text-xs font-medium text-foreground-700">Education Level
          <select disabled className="mt-1 w-full rounded-lg border border-foreground-200 bg-background-100 px-3 py-2 text-sm text-foreground-900" value={details.educationLevel}>
            <option value="">Not entered yet</option>{options.map(option => <option key={option} value={option}>{option}</option>)}
          </select>
        </label>
        {editing ? <form onSubmit={save} className="mt-4">
          <DatePickerField label="Date Level Applies From" value={date} onChange={setDate} />
          <div className="mt-3 flex gap-2">
            <button type="submit" disabled={saving} className="rounded-lg bg-primary-700 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">{saving ? 'Saving...' : 'Save date'}</button>
            <button type="button" className="rounded-lg border border-foreground-200 px-4 py-2 text-sm text-foreground-700" onClick={() => { setDate(details.dateLevelAppliesFrom); setEditing(false); setError(''); }}>Cancel</button>
          </div>
        </form> : <div className="mt-4 flex items-end justify-between gap-3">
          <div><div className="text-xs font-medium text-foreground-700">Date Level Applies From</div><div className="mt-1 text-sm text-foreground-900">{displayDate(details.dateLevelAppliesFrom)}</div></div>
          <button type="button" aria-label="Edit Date Level Applies From" className="rounded-lg p-2 text-primary-700 hover:bg-primary-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-500" onClick={() => setEditing(true)}><Pencil size={16} aria-hidden="true" /></button>
        </div>}
      </>}
      {error && <p role="alert" className="mt-3 text-sm text-red-700">{error}</p>}
    </div>
  </section>;
}
