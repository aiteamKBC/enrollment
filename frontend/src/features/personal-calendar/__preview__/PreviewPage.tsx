import { useEffect, useState } from 'react';
import { CalendarContent } from '../PersonalLearningCalendar';
import { EnrolmentHero } from '@/features/learner-enrolment/EnrolmentVisuals';
import { ModuleTimeline } from '@/features/programme-suitability/your-modules/ModuleTimeline';
import type { YourModulesData } from '@/features/programme-suitability/your-modules/model';
import type { CalendarData, RecurringPreview } from '../types';

export default function PreviewPage() {
  const [scenarios, setScenarios] = useState<Record<string, CalendarData>>();
  const [key, setKey] = useState('provisional');
  const [saved, setSaved] = useState('');
  const recurringVerification = new URLSearchParams(window.location.search).has('recurring');
  useEffect(() => { void fetch(recurringVerification ? '/__calendar-verification/scenarios' : new URL('./scenarios.json', import.meta.url))
    .then(response => response.json()).then(value => { setScenarios(value); if (recurringVerification) setKey('ME_L4'); }); }, [recurringVerification]);
  if (!scenarios) return <p>Loading synthetic calendar preview…</p>;
  const data = scenarios[key];
  const academic = data.academic;
  const modules = academic.deliveries!.map(module => ({ id: module.academicModuleId, name: module.name, weeks: 16 }));
  const timeline: YourModulesData = { status: 'ready', programmeId: academic.programmeId, programmeName: academic.programmeName,
    homeCohort: { id: 'home', name: 'February 2027', ...academic.period! }, modules,
    offerings: academic.deliveries!.map(module => ({ id: module.id, moduleId: module.academicModuleId, programmeId: academic.programmeId!,
      cohortId: 'home', cohortName: 'February 2027', start: module.start, end: module.end, home: true, extendsWindow: false })) };
  return <main style={{ background: '#f8f2ff', padding: '24px', minHeight: '100vh', color: '#291052' }}>
    <div style={{ maxWidth: 1340, margin: 'auto' }}>
      <div role="note" style={{ padding: 12, background: '#fff4d9', borderRadius: 12, marginBottom: 16 }}>
        Development preview · synthetic learner and sessions · no database writes, academic decisions or real bookings.
        <div style={{ display: 'flex', gap: 8, marginTop: 8, flexWrap: 'wrap' }}>{Object.keys(scenarios).map(value => <button type="button" key={value}
          style={{ padding: '7px 14px', background: key === value ? '#6823a4' : '#fff', color: key === value ? '#fff' : '#42176b', borderRadius: 8 }}
          onClick={() => { setKey(value); setSaved(''); }}>{value}</button>)}</div>
      </div>
      <EnrolmentHero />
      <div className="plc-preview-layout" style={{ display: 'grid', gridTemplateColumns: '200px minmax(0,1fr)', gap: 20, marginTop: 20 }}>
        <aside style={{ background: '#fff', borderRadius: 16, padding: 20 }}><strong>Your progress</strong><p>12 of 14 steps complete</p>
          {['Welcome', 'Before You Begin', 'ILR', 'Extended ILR', 'Programme Suitability', 'CV / Job Description', 'Personal Learning Record', 'Skills Radar', 'Your Modules', 'Inclusion', 'Policies'].map(label => <p key={label} style={{ padding: '12px 0', color: label === 'Your Modules' ? '#7421b4' : '#625470' }}>{label}</p>)}
        </aside>
        <section style={{ background: '#fff', borderRadius: 16, padding: 24, minWidth: 0 }}>
          <h1 style={{ fontSize: 23, fontWeight: 700 }}>Your Modules</h1><p>{academic.programmeName} · Cohort: February 2027</p>
          {key === 'provisional' && <p className="plc-notice" style={{ marginTop: 16 }}>Potential prior learning: Social Media. Omitted only from this proposed schedule; the existing assessment workflow decides the final assignments.</p>}
          <table style={{ width: '100%', marginTop: 16, textAlign: 'left' }}><thead><tr><th>Academic module</th><th>Delivery dates</th></tr></thead>
            <tbody>{modules.map((module, i) => <tr key={module.id} style={{ borderTop: '1px solid #eee3fb' }}><td style={{ padding: 12 }}>{module.name}</td><td>{academic.deliveries![i].start} – {academic.deliveries![i].end}</td></tr>)}</tbody></table>
          <ModuleTimeline data={timeline} modules={modules} results={new Map(modules.map(m => [m.id, 'none']))} />
          <CalendarContent key={key} data={data} onPreview={recurringVerification ? async (recurring, revision, contextKey) => {
            const response = await fetch(`/__calendar-verification/preview/${key}`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({recurring,revision,contextKey}) });
            const value = await response.json(); if (!response.ok) throw new Error(value.error); return value as RecurringPreview;
          } : undefined} onSave={async (draft, revision, contextKey) => {
            if (recurringVerification) {
              const response = await fetch(`/__calendar-verification/save/${key}`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({recurring:draft.recurring,revision,contextKey}) });
              const value = await response.json(); if (!response.ok) throw new Error(value.error);
              setScenarios(current => ({ ...current!, [key]: value }));
            } else setScenarios(current => ({ ...current!, [key]: { ...data, ...draft, revision: data.revision + 1 } }));
            setSaved('Synthetic preferences saved in preview memory only.');
          }} />
          {saved && <p role="status">{saved}</p>}
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 12, marginTop: 24 }}><button type="button">Back</button><button type="button">Next</button></div>
        </section>
      </div>
    </div>
  </main>;
}
