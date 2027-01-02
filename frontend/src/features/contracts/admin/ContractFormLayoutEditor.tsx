import { useState } from 'react';
import type { ReactNode } from 'react';
import { ChevronDown, ChevronUp, Copy, GripVertical, Plus, Trash2 } from 'lucide-react';
import { definitions } from '../fields';
import { displayKinds } from '../formLayout';
import type { FormField, FormSection } from '../formLayout';

const catalogue = new Map(definitions.map(row => [`${row.section}.${row.key}`, row]));
const protectedPath = (field: FormField) => {
  const source = catalogue.get(field.path);
  return Boolean(source && (source.required || ['master', 'locked'].includes(source.mode) || source.mode === 'system' ||
    ['functional_skills.opt_in', 'line_manager.same_as_representative', 'funding.option',
      'programme.delivery_model', 'declarations.data_processing_consent',
      'declarations.employer', 'declarations.terms_accepted', 'declarations.marketing_consent',
      'representative.authority_declared'].includes(field.path)));
};
const inactivePath = (path: string) => ['declarations.terms_version', 'declarations.data_processing_consent',
  'line_manager.change_reviewed'].includes(path);
const customSection = (key: string) => key.startsWith('custom-');
const newId = () => crypto.randomUUID().replaceAll('-', '');
const choices = (kind: FormField['kind']) => kind === 'select' || kind === 'radio';
const newOptionValue = (options: FormField['options']) => {
  let index = 1;
  while (options.some(option => option.value === `option_${index}`)) index += 1;
  return `option_${index}`;
};

export function ContractFormLayoutEditor({ layout, onChange, termsEditor }: {
  layout: FormSection[]; onChange: (layout: FormSection[]) => void; termsEditor?: ReactNode;
}) {
  const [expanded, setExpanded] = useState('');
  const [editing, setEditing] = useState('');
  const [dragged, setDragged] = useState<{ section: string; path?: string } | null>(null);
  const updateSection = (key: string, patch: Partial<FormSection>) =>
    onChange(layout.map(section => section.key === key ? { ...section, ...patch } : section));
  const updateField = (section: FormSection, path: string, patch: Partial<FormField>) =>
    updateSection(section.key, { fields: section.fields.map(field => field.path === path ? { ...field, ...patch } : field) });
  const dropSection = (target: string) => {
    if (!dragged || dragged.path || dragged.section === target) return;
    const rows = [...layout]; const source = rows.findIndex(row => row.key === dragged.section);
    const destination = rows.findIndex(row => row.key === target);
    const [item] = rows.splice(source, 1); rows.splice(destination, 0, item);
    onChange(rows); setDragged(null);
  };
  const dropField = (section: FormSection, target: string) => {
    if (!dragged?.path || dragged.section !== section.key || dragged.path === target) return;
    const rows = [...section.fields]; const source = rows.findIndex(row => row.path === dragged.path);
    const destination = rows.findIndex(row => row.path === target);
    const [item] = rows.splice(source, 1); rows.splice(destination, 0, item);
    updateSection(section.key, { fields: rows }); setDragged(null);
  };
  const addQuestion = (section: FormSection) => {
    const path = `custom.${newId()}`;
    updateSection(section.key, { fields: [...section.fields, {
      path, label: 'New question', description: '', kind: 'text',
      required: false, visible: true, options: [],
    }] });
    setExpanded(section.key); setEditing(path);
  };
  const addSection = () => {
    const key = `custom-${newId()}`;
    onChange([...layout, { key, title: 'New form section', description: '', visible: true, fields: [] }]);
    setExpanded(key);
  };
  const duplicateSection = (section: FormSection) => {
    const key = `custom-${newId()}`;
    const paths = new Map(section.fields.map(field => [field.path, `custom.${newId()}`]));
    const fields = section.fields.map(field => ({ ...structuredClone(field), path: paths.get(field.path)!,
      when: field.when ? { ...field.when, path: paths.get(field.when.path) || field.when.path } : field.when }));
    const at = layout.findIndex(row => row.key === section.key);
    onChange([...layout.slice(0, at + 1), { ...structuredClone(section), key, title: `${section.title} copy`, fields }, ...layout.slice(at + 1)]);
    setExpanded(key);
  };
  const duplicateField = (section: FormSection, field: FormField) => {
    const at = section.fields.findIndex(row => row.path === field.path);
    const path = `custom.${newId()}`;
    updateSection(section.key, { fields: [...section.fields.slice(0, at + 1), { ...structuredClone(field), path, label: `${field.label} copy` }, ...section.fields.slice(at + 1)] });
    setEditing(path);
  };
  const conditionalSources = layout.flatMap(section => section.fields)
    .filter(field => field.visible && (field.kind === 'bool' || field.options.length > 0) && !field.path.startsWith('declarations.'));
  const hasExternalDependents = (paths: string[], sectionKey?: string) => layout.some(section =>
    section.fields.some(field => field.when && paths.includes(field.when.path) &&
      (sectionKey ? section.key !== sectionKey : !paths.includes(field.path))));

  return <div className="cos-builder-form-sections">
    {layout.map(section => <section className={`cos-builder-section ${expanded === section.key ? 'open' : ''}`} key={section.key}
      onDragOver={event => { if (dragged && !dragged.path) event.preventDefault(); }} onDrop={() => dropSection(section.key)}>
      <div className="cos-builder-section-bar"><button type="button" className="cos-builder-drag" draggable={layout[0]?.key !== 'agreement' || customSection(section.key)}
        disabled={layout[0]?.key === 'agreement' && !customSection(section.key)}
        aria-label={`Drag ${section.title} section to reorder`} title="Drag section to reorder"
        onDragStart={() => setDragged({ section: section.key })} onDragEnd={() => setDragged(null)}><GripVertical size={16} /></button>
        <button type="button" className="cos-builder-section-title" aria-expanded={expanded === section.key}
          onClick={() => setExpanded(expanded === section.key ? '' : section.key)}>{section.key === 'programme' && section.title === 'Programme & schedule' ? 'Programme Details' : section.title} <small>({section.fields.filter(field => field.visible).length} fields)</small></button>
        <button type="button" className="cos-builder-chevron" aria-label={`${expanded === section.key ? 'Collapse' : 'Expand'} ${section.title}`}
          onClick={() => setExpanded(expanded === section.key ? '' : section.key)}>{expanded === section.key ? <ChevronUp size={16} /> : <ChevronDown size={16} />}</button></div>
      {expanded === section.key ? <div className="cos-builder-section-body">
        <label>Section title<input value={section.title} onChange={event => updateSection(section.key, { title: event.target.value })} /></label>
        <label>Introduction<textarea rows={2} value={section.description} onChange={event => updateSection(section.key, { description: event.target.value })} /></label>
        {customSection(section.key) ? <div className="cos-builder-field-toggles"><label><input type="checkbox" checked={section.visible !== false} onChange={event => updateSection(section.key, { visible: event.target.checked })} /> Visible to employer</label>
          <button type="button" onClick={() => duplicateSection(section)}><Copy size={14} /> Duplicate section</button>
          <button type="button" onClick={() => { if (hasExternalDependents(section.fields.map(field => field.path), section.key)) { window.alert('Remove conditions that depend on this section first.'); return; } if (window.confirm(`Delete ${section.title}? Issued contracts retain their pinned version.`)) onChange(layout.filter(row => row.key !== section.key)); }}><Trash2 size={14} /> Delete section</button></div>
          : <p className="cos-builder-lock-guidance">Core contract sections stay visible. Their identity and master-data links are protected.</p>}
        <div className="cos-builder-clause-heading"><strong>Fields and questions ({section.fields.filter(field => field.visible).length} shown{section.fields.some(field => !field.visible) ? `, ${section.fields.filter(field => !field.visible).length} internal` : ''})</strong>
          {section.key !== 'declarations' ? <button type="button" onClick={() => addQuestion(section)}><Plus size={14} /> Add question</button> : null}</div>
        <div className="cos-builder-field-list">{section.fields.map(field => {
          const source = catalogue.get(field.path); const custom = !source; const protectedField = protectedPath(field);
          const legalChoice = field.path.startsWith('declarations.');
          const isTerms = Boolean(termsEditor && field.path === 'declarations.terms_accepted');
          const fieldTitle = isTerms ? 'Terms and Conditions' : field.label;
          const allowCheckpoint = section.key !== 'declarations' && field.visible && field.kind !== 'object'
            && !displayKinds.has(field.kind) && source?.mode !== 'locked' && source?.mode !== 'system';
          return <div className={`cos-builder-field ${field.visible ? '' : 'muted'}`} key={field.path}
            onDragOver={event => { if (dragged?.path && dragged.section === section.key) event.preventDefault(); }}
            onDrop={() => dropField(section, field.path)}>
            <button type="button" className="cos-builder-drag" draggable aria-label={`Drag ${fieldTitle} to reorder`}
              onDragStart={() => setDragged({ section: section.key, path: field.path })} onDragEnd={() => setDragged(null)}><GripVertical size={15} /></button>
            <div className="cos-builder-field-content"><div className="cos-builder-field-head"><strong>{fieldTitle}</strong>
              {isTerms ? <span>Required acceptance</span> : <><span>{custom ? 'Custom question' : source.mode === 'locked' ? 'Maintained by enrolment staff' : source.mode === 'master' ? 'Prefilled and editable' : source.mode === 'system' ? 'System generated' : 'Form field'}</span><span>{field.kind}</span></>}{field.saveCheckpoint && <span>Save checkpoint</span>}</div>
              {source?.sources.length ? <small>Prefill: {source.sources.join(' → ')}</small> : null}
              {field.description ? <p>{field.description}</p> : null}
              <button type="button" className="cos-builder-text-action" aria-expanded={editing === field.path} onClick={() => setEditing(editing === field.path ? '' : field.path)}>{editing === field.path ? 'Close settings' : isTerms ? 'Edit terms' : 'Edit field'}</button>
              {editing === field.path ? isTerms ? termsEditor : <div className="cos-builder-field-settings"><label>Question label<input value={field.label} onChange={event => updateField(section, field.path, { label: event.target.value })} /></label>
                <label>Help text<textarea rows={2} value={field.description} onChange={event => updateField(section, field.path, { description: event.target.value })} /></label>
                {custom ? <label>Question type<select value={field.kind} onChange={event => {
                  const kind = event.target.value as FormField['kind']; updateField(section, field.path,
                    { kind, required: displayKinds.has(kind) ? false : field.required, saveCheckpoint: displayKinds.has(kind) ? undefined : field.saveCheckpoint,
                      options: choices(kind) ? field.options.length >= 2 ? field.options : [{ value: 'option_1', label: 'Option 1' }, { value: 'option_2', label: 'Option 2' }] : [] });
                }}><option value="text">Text</option><option value="integer">Number</option><option value="date">Date</option><option value="email">Email</option><option value="phone">Phone</option><option value="bool">Checkbox</option><option value="select">Dropdown</option><option value="radio">Radio buttons</option><option value="headline">Headline</option><option value="description">Description</option><option value="divider">Divider</option></select></label>
                  : <p className="cos-builder-lock-guidance">Field key, data source and answer type are locked to protect existing records and validation. Presentation text remains editable.</p>}
                <div className="cos-builder-field-toggles"><label><input type="checkbox" checked={field.required} disabled={protectedField || displayKinds.has(field.kind) || ['declarations.logo_consent', 'line_manager.same_as_representative'].includes(field.path)}
                  onChange={event => updateField(section, field.path, { required: event.target.checked })} /> Required</label>
                  <label><input type="checkbox" checked={field.visible} disabled={protectedField || inactivePath(field.path)}
                    onChange={event => updateField(section, field.path, { visible: event.target.checked, required: event.target.checked ? field.required : false, saveCheckpoint: event.target.checked ? field.saveCheckpoint : undefined })} /> Visible</label>
                  <label><input type="checkbox" checked={field.includeInPdf !== false} disabled={protectedField || legalChoice}
                    onChange={event => updateField(section, field.path, { includeInPdf: event.target.checked })} /> Include in PDF</label>
                  {allowCheckpoint && <label><input type="checkbox" checked={field.saveCheckpoint === true}
                    onChange={event => updateField(section, field.path, { saveCheckpoint: event.target.checked || undefined })} /> Add a Save progress button after this field</label>}</div>
                {!protectedField && !legalChoice && !displayKinds.has(field.kind) ? <label>Show this field when<select value={field.when?.path || ''} onChange={event => {
                  const path = event.target.value; const source = conditionalSources.find(row => row.path === path);
                  updateField(section, field.path, { when: path ? { path, equals: source?.kind === 'bool' ? true : source?.options[0]?.value || '' } : null });
                }}><option value="">Always</option>{conditionalSources.filter(row => row.path !== field.path).map(row => <option key={row.path} value={row.path}>{row.label}</option>)}</select></label> : null}
                {field.when ? <label>Equals {conditionalSources.find(row => row.path === field.when?.path)?.kind === 'bool' ? <select value={String(field.when.equals)} onChange={event => updateField(section, field.path, { when: { ...field.when!, equals: event.target.value === 'true' } })}><option value="true">Yes</option><option value="false">No</option></select> : <select value={String(field.when.equals)} onChange={event => updateField(section, field.path, { when: { ...field.when!, equals: event.target.value } })}>{conditionalSources.find(row => row.path === field.when?.path)?.options.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}</select>}</label> : null}
                {protectedField || legalChoice ? <p className="cos-builder-lock-guidance">Contract requirements and declaration evidence keep their protected settings. Edit presentation wording without changing the source mapping.</p> : null}
                {field.options.map((option, index) => <div key={option.value} className="cos-builder-option-settings"><label>Option {index + 1} title<input value={option.label}
                  onChange={event => updateField(section, field.path, { options: field.options.map((row, at) => at === index ? { ...row, label: event.target.value } : row) })} /></label>
                  <label>Option {index + 1} description<textarea rows={2} value={option.description || ''}
                    onChange={event => updateField(section, field.path, { options: field.options.map((row, at) => at === index ? { ...row, description: event.target.value } : row) })} /></label>
                  {custom && choices(field.kind) ? <button type="button" aria-label={`Delete option ${index + 1}`} disabled={field.options.length <= 2} onClick={() => updateField(section, field.path, { options: field.options.filter((_, at) => at !== index) })}><Trash2 size={13} /></button> : null}</div>)}
                {custom && choices(field.kind) ? <button type="button" className="cos-builder-text-action" onClick={() => updateField(section, field.path,
                  { options: [...field.options, { value: newOptionValue(field.options), label: `Option ${field.options.length + 1}` }] })}>+ Add option</button> : null}
                {custom ? <><button type="button" className="cos-builder-text-action" onClick={() => duplicateField(section, field)}><Copy size={13} /> Duplicate field</button><button type="button" className="cos-builder-delete-question" onClick={() => {
                  if (hasExternalDependents([field.path])) { window.alert('Remove conditions that depend on this field first.'); return; }
                  if (window.confirm(`Delete ${field.label}? Existing answers in issued contracts remain preserved.`)) {
                    updateSection(section.key, { fields: section.fields.filter(row => row.path !== field.path) }); setEditing('');
                  }
                }}><Trash2 size={13} /> Delete question</button></> : null}
              </div> : null}
            </div></div>;
        })}</div>
      </div> : null}
    </section>)}
    <button type="button" className="cos-builder-text-action" onClick={addSection}><Plus size={14} /> Add form section</button>
  </div>;
}
