import { useRef, useState } from 'react';
import { ArrowDown, ArrowUp, ChevronDown, ChevronUp, Copy, GripVertical, Pencil, Plus, Trash2 } from 'lucide-react';
import { VerbatimLegalText } from '../VerbatimLegalText';
import { formLayoutOf } from '../formLayout';
import { ContractFormLayoutEditor } from './ContractFormLayoutEditor';
import type { LegalReviewAssessment } from './LegalReviewSummary';

type Clause = { id: string; body: string };
type Section = { key: string; heading: string; body: string; clauses?: Clause[] };
type Part = { number: number; heading: string; body: string };
type Declaration = { key: string; text: string; required: boolean };
const sectionNames: Record<string, string> = {
  parties: 'Parties', programme: 'Programme Details', terms: 'Terms & Conditions',
  funding: 'Payment & Funding', employment: 'Employment Details', declarations: 'Declarations',
  signatures: 'Signatures', appendices: 'Appendices',
};
const defaultOrder = ['declarations', 'terms', 'signatures'];
const placeholderNames: Record<string, string> = {
  'learner.name': 'Learner Name', 'learner.email': 'Learner Email',
  'organisation.name': 'Employer Name', 'organisation.address_1': 'Employer Address',
  'organisation.company_registration_number': 'Company Registration Number',
  'representative.name': 'Employer Representative', 'representative.email': 'Representative Email',
  'programme.title': 'Programme', 'programme.programme_ref': 'Programme Reference',
  'programme.start_date': 'Start Date', 'programme.planned_end_date': 'Planned End Date',
  'line_manager.name': 'Line Manager', 'contract.reference': 'Contract Reference',
  'contract.date': 'Contract Date', 'provider.name': 'Training Provider Name',
};
const newId = () => crypto.randomUUID().replaceAll('-', '');
const clausesOf = (section: Section): Clause[] => section.clauses || (section.body ? [{ id: 'legacy', body: section.body }] : []);
const sectionRows = (content: Record<string, unknown>): Section[] => {
  const stored = Array.isArray(content.builderSections) ? content.builderSections as Section[] : [];
  const disabled = Array.isArray(content.disabledBuilderSections) ? content.disabledBuilderSections as string[] : [];
  return [...stored, ...defaultOrder.filter(key => !stored.some(row => row.key === key) && !disabled.includes(key))
    .map(key => ({ key, heading: sectionNames[key], body: '' }))];
};

export function ContractBuilderEditor({ content, onChange, placeholders, legalReview }: {
  content: Record<string, unknown>; onChange: (content: Record<string, unknown>) => void; placeholders: string[];
  legalReview?: LegalReviewAssessment;
}) {
  const [expanded, setExpanded] = useState(() => Array.isArray(content.builderSections)
    && content.builderSections.length ? (content.builderSections as Section[])[0].key : '');
  const [expandedPart, setExpandedPart] = useState(1);
  const active = useRef<{ section: string; clause: string; element: HTMLTextAreaElement } | null>(null);
  const sections = sectionRows(content);
  const parts = Array.isArray(content.termsParts) ? content.termsParts as Part[] : [];
  const declarations = Array.isArray(content.contractDeclarations) ? content.contractDeclarations as Declaration[] : [];
  const complete = Array.isArray(content.completeParts) ? content.completeParts as number[] : [];
  const missing = Array.isArray(content.missingClauses) ? content.missingClauses as string[] : [];
  const disabled = Array.isArray(content.disabledBuilderSections) ? content.disabledBuilderSections as string[] : [];
  const changeSections = (rows: Section[], extra: Record<string, unknown> = {}) => onChange({ ...content, builderSections: rows, ...extra });
  const updateSection = (key: string, patch: Partial<Section>) => changeSections(sections.map(row => row.key === key ? { ...row, ...patch } : row));
  const setClauses = (key: string, clauses: Clause[]) => updateSection(key, { body: '', clauses });
  const updateClause = (key: string, id: string, body: string) => {
    const section = sections.find(row => row.key === key);
    if (section) setClauses(key, clausesOf(section).map(row => row.id === id ? { ...row, body } : row));
  };
  const addClause = (key: string, body = '') => {
    const section = sections.find(row => row.key === key);
    if (!section) return;
    active.current = null;
    setClauses(key, [...clausesOf(section), { id: newId(), body }]);
    setExpanded(key);
  };
  const changeClauseOrder = (key: string, id: string, direction: number) => {
    const section = sections.find(row => row.key === key);
    if (!section) return;
    const rows = [...clausesOf(section)]; const from = rows.findIndex(row => row.id === id); const to = from + direction;
    if (to < 0 || to >= rows.length) return;
    [rows[from], rows[to]] = [rows[to], rows[from]];
    setClauses(key, rows);
  };
  const changeSectionOrder = (key: string, direction: number) => {
    const rows = [...sections]; const from = rows.findIndex(row => row.key === key); const to = from + direction;
    if (to < 0 || to >= rows.length) return;
    [rows[from], rows[to]] = [rows[to], rows[from]];
    changeSections(rows);
  };
  const removeSection = (section: Section) => {
    if (['declarations', 'terms', 'signatures'].includes(section.key) || !window.confirm(`Delete ${section.heading}? This removes its draft content.`)) return;
    changeSections(sections.filter(row => row.key !== section.key), {
      disabledBuilderSections: defaultOrder.includes(section.key) ? [...disabled, section.key] : disabled,
    });
    if (expanded === section.key) setExpanded('parties');
  };
  const duplicateSection = (section: Section) => {
    const copy = { ...section, key: `custom-${newId()}`, heading: `${section.heading} copy`,
      body: section.body, clauses: section.clauses?.map(row => ({ ...row, id: newId() })) };
    const rows = [...sections]; rows.splice(rows.findIndex(row => row.key === section.key) + 1, 0, copy);
    changeSections(rows); active.current = null; setExpanded(copy.key);
  };
  const toggleSection = (key: string) => { active.current = null; setExpanded(expanded === key ? '' : key); };
  const insertIntoClause = (key: string, id: string, prefix: string, suffix = '', fallback = 'text') => {
    const section = sections.find(row => row.key === key);
    const clause = section && clausesOf(section).find(row => row.id === id);
    if (!clause) return;
    const element = active.current?.section === key && active.current.clause === id ? active.current.element : null;
    const start = element?.selectionStart ?? clause.body.length;
    const end = element?.selectionEnd ?? clause.body.length;
    const selected = clause.body.slice(start, end) || fallback;
    updateClause(key, id, `${clause.body.slice(0, start)}${prefix}${selected}${suffix}${clause.body.slice(end)}`);
    window.requestAnimationFrame(() => { element?.focus(); element?.setSelectionRange(start + prefix.length, start + prefix.length + selected.length); });
  };
  const insertLink = (key: string, id: string) => {
    const url = window.prompt('Link URL (https://...)');
    if (!url) return;
    if (!/^https:\/\/[^\s)]+$/.test(url)) { window.alert('Use a valid HTTPS link.'); return; }
    insertIntoClause(key, id, '[', `](${url})`, 'Link text');
  };
  const insertPlaceholder = (key: string) => {
    if (active.current) { insertIntoClause(active.current.section, active.current.clause, `{{${key}}}`, '', ''); return; }
    const target = sections.find(row => row.key === expanded) || sections[0];
    if (!target) return;
    const rows = clausesOf(target);
    if (rows.length) insertIntoClause(target.key, rows[0].id, `{{${key}}}`, '', '');
    else addClause(target.key, `{{${key}}}`);
  };
  const updatePart = (number: number, patch: Partial<Part>) => onChange({ ...content,
    termsParts: [1, 2, 3, 4, 5].map(index => ({ number: index,
      heading: parts.find(row => row.number === index)?.heading || '',
      body: parts.find(row => row.number === index)?.body || '',
      ...(index === number ? patch : {}) })) });
  const setDeclaration = (key: string, text: string, required: boolean) => onChange({ ...content,
    contractDeclarations: [...declarations.filter(row => row.key !== key), { key, text, required }] });

  return <div className="cos-builder-workspace">
    <div className="cos-builder-sections">
      <div className="cos-builder-content-divider">Employer form sections and questions</div>
      <ContractFormLayoutEditor layout={formLayoutOf(content)} onChange={layout => onChange({ ...content, formLayout: layout })} />
      <div className="cos-builder-content-divider">Additional contract wording, legal terms and signatures</div>
      {sections.map((section, index) => { const clauses = clausesOf(section); const open = expanded === section.key; return <section className={`cos-builder-section ${open ? 'open' : ''}`} key={section.key}>
        <div className="cos-builder-section-bar"><GripVertical size={16} className="cos-builder-grip" /><button type="button" className="cos-builder-section-title" onClick={() => toggleSection(section.key)} aria-expanded={open}>{section.heading || 'Untitled section'}</button>
          <div className="cos-builder-section-tools"><button type="button" title={open ? 'Collapse' : 'Expand'} aria-label={`${open ? 'Collapse' : 'Expand'} ${section.heading}`} onClick={() => toggleSection(section.key)}>{open ? <ChevronUp size={16} /> : <ChevronDown size={16} />}</button><button type="button" title="Edit section" aria-label={`Edit ${section.heading}`} onClick={() => { active.current = null; setExpanded(section.key); window.requestAnimationFrame(() => document.querySelector<HTMLInputElement>(`[aria-label="${section.heading} section title"]`)?.focus()); }}><Pencil size={15} /></button><button type="button" title="Duplicate section" aria-label={`Duplicate ${section.heading}`} onClick={() => duplicateSection(section)}><Copy size={15} /></button><button type="button" title={['declarations', 'terms', 'signatures'].includes(section.key) ? 'Required section' : 'Delete section'} aria-label={`Delete ${section.heading}`} disabled={['declarations', 'terms', 'signatures'].includes(section.key)} onClick={() => removeSection(section)}><Trash2 size={15} /></button><button type="button" title="Move section up" aria-label={`Move ${section.heading} up`} disabled={index === 0} onClick={() => changeSectionOrder(section.key, -1)}><ArrowUp size={15} /></button><button type="button" title="Move section down" aria-label={`Move ${section.heading} down`} disabled={index === sections.length - 1} onClick={() => changeSectionOrder(section.key, 1)}><ArrowDown size={15} /></button></div>
        </div>
        {open ? <div className="cos-builder-section-body"><label>Section title<input aria-label={`${section.heading} section title`} value={section.heading} onChange={event => updateSection(section.key, { heading: event.target.value })} /></label>
          {(clauses.length > 0 || !['declarations', 'terms', 'signatures'].includes(section.key)) ? <div className="cos-builder-clause-heading"><strong>Additional wording ({clauses.length})</strong><button type="button" onClick={() => addClause(section.key)}><Plus size={15} /> Add clause</button></div> : null}
          {clauses.map((clause, clauseIndex) => <div className="cos-builder-clause" key={clause.id}><GripVertical size={15} className="cos-builder-grip" /><div className="cos-builder-clause-main"><textarea rows={3} aria-label={`${section.heading} clause ${clauseIndex + 1}`} value={clause.body} onFocus={event => { active.current = { section: section.key, clause: clause.id, element: event.currentTarget }; }} onChange={event => updateClause(section.key, clause.id, event.target.value)} placeholder="Write contract wording here" />
            <div className="cos-builder-format-bar"><button type="button" onClick={() => insertIntoClause(section.key, clause.id, '**', '**')}>Bold</button><button type="button" onClick={() => insertIntoClause(section.key, clause.id, '*', '*')}>Italic</button><button type="button" onClick={() => insertIntoClause(section.key, clause.id, '__', '__')}>Underline</button><button type="button" onClick={() => insertIntoClause(section.key, clause.id, '- ', '', 'List item')}>List</button><button type="button" onClick={() => insertIntoClause(section.key, clause.id, '## ', '', 'Heading')}>Heading</button><button type="button" onClick={() => insertLink(section.key, clause.id)}>Link</button><button type="button" onClick={() => insertIntoClause(section.key, clause.id, '\n| Heading | Detail |\n| --- | --- |\n| ', ' | Value |', 'Item')}>Table</button></div>
            {clause.body ? <VerbatimLegalText text={clause.body} className="cos-builder-clause-preview" /> : null}</div><div className="cos-builder-clause-tools"><button type="button" title="Duplicate clause" aria-label={`Duplicate ${section.heading} clause ${clauseIndex + 1}`} onClick={() => { const next = [...clauses]; next.splice(clauseIndex + 1, 0, { ...clause, id: newId() }); setClauses(section.key, next); }}><Copy size={15} /></button><button type="button" title="Delete clause" aria-label={`Delete ${section.heading} clause ${clauseIndex + 1}`} onClick={() => { if (window.confirm('Delete this draft clause?')) setClauses(section.key, clauses.filter(row => row.id !== clause.id)); }}><Trash2 size={15} /></button><button type="button" title="Move clause up" aria-label={`Move ${section.heading} clause ${clauseIndex + 1} up`} disabled={clauseIndex === 0} onClick={() => changeClauseOrder(section.key, clause.id, -1)}><ArrowUp size={15} /></button><button type="button" title="Move clause down" aria-label={`Move ${section.heading} clause ${clauseIndex + 1} down`} disabled={clauseIndex === clauses.length - 1} onClick={() => changeClauseOrder(section.key, clause.id, 1)}><ArrowDown size={15} /></button></div></div>)}
          {!clauses.length && !['declarations', 'terms', 'signatures'].includes(section.key) ? <p className="cos-admin-muted">This additional section has no wording yet.</p> : null}
          {section.key === 'terms' ? <div className="cos-builder-legal"><h4>Original Terms &amp; Conditions · five contract parts</h4><p className="cos-admin-muted">{legalReview?.canAcceptUnchanged ? 'All five parts are present. Review the documented findings in Publish Version before approving.' : 'Edit only approved wording. Missing clauses remain blocked from publication.'}</p><label>Terms version<input aria-label="Terms version" value={String(content.termsVersion || '')} onChange={event => onChange({ ...content, termsVersion: event.target.value })} /></label>
            {missing.length ? <div className="cos-admin-alert error"><strong>{legalReview?.canAcceptUnchanged ? 'Documented findings · authorised review required' : 'Incomplete legal text · publication blocked'}</strong><span>{missing.join('; ')}</span></div> : null}
            {[1, 2, 3, 4, 5].map(number => { const part = parts.find(row => row.number === number); return <div className="cos-builder-legal-part" key={number}><button type="button" onClick={() => setExpandedPart(expandedPart === number ? 0 : number)} aria-expanded={expandedPart === number}>Part {number}: {part?.heading || 'Heading missing'} {expandedPart === number ? '⌃' : '⌄'}</button>{expandedPart === number ? <div><label>Part {number} heading<input value={part?.heading || ''} onChange={event => updatePart(number, { heading: event.target.value })} /></label><label>Part {number} original wording<textarea rows={10} value={part?.body || ''} onChange={event => updatePart(number, { body: event.target.value })} /></label><button type="button" onClick={() => updatePart(number, { body: `${part?.body || ''}\n\n` })}>+ Add clause to Part {number}</button><label className="cos-admin-check"><input type="checkbox" checked={complete.includes(number)} onChange={event => onChange({ ...content, completeParts: event.target.checked ? [...complete, number].sort() : complete.filter(item => item !== number) })} /> Part {number} legally reviewed</label></div> : null}</div>; })}
          </div> : null}
          {section.key === 'declarations' ? <div className="cos-builder-declarations"><h4>Contract declarations and optional permissions</h4>{(['authority', 'employer', 'terms', 'marketing', 'logo'] as const).map(key => { const row = declarations.find(item => item.key === key); const required = !['marketing', 'logo'].includes(key); return <div key={key}><label className="cos-admin-check"><input type="checkbox" checked={required || Boolean(row)} disabled={required} onChange={event => onChange({ ...content, contractDeclarations: event.target.checked ? [...declarations, { key, text: '', required: false }] : declarations.filter(item => item.key !== key) })} /> {key === 'logo' ? 'Company logo permission (optional)' : key === 'marketing' ? 'Marketing communications (optional)' : `${key[0].toUpperCase()}${key.slice(1)} declaration (required)`}</label>{required || row ? <textarea aria-label={`${key} declaration text`} rows={3} value={row?.text || ''} onChange={event => setDeclaration(key, event.target.value, required)} placeholder="Approved declaration wording" /> : null}</div>; })}</div> : null}
          {section.key === 'signatures' ? <div className="cos-builder-signatures"><p>Employer representative signature and verification evidence are always required and generated by the system.</p><label className="cos-admin-check"><input type="checkbox" checked disabled /> Employer representative signature</label><label className="cos-admin-check"><input type="checkbox" checked={(content.signatureRequirements as { provider?: boolean } | undefined)?.provider === true} onChange={event => onChange({ ...content, signatureRequirements: { employerRepresentative: true, provider: event.target.checked } })} /> Provider countersignature required</label></div> : null}
        </div> : null}
      </section>; })}
      <button type="button" className="cos-builder-add-section" onClick={() => { const key = `custom-${newId()}`; active.current = null; changeSections([...sections, { key, heading: 'New wording section', body: '', clauses: [] }]); setExpanded(key); }}><Plus size={18} /> Add wording section</button>
    </div>
    <aside className="cos-builder-placeholders"><h3>Placeholders</h3><p>Insert a field at the cursor. Preview values are illustrative and are never saved.</p>{placeholders.map(key => <button type="button" key={key} onClick={() => insertPlaceholder(key)} title={`Insert ${placeholderNames[key] || key}`}><span>{`{{${placeholderNames[key] || key}}}`}</span><Copy size={14} /></button>)}{!placeholders.length ? <p className="cos-admin-muted">Loading supported fields…</p> : null}<small>Only fields listed here can be published. Final learner-specific pricing is not part of this preliminary agreement.</small></aside>
  </div>;
}
