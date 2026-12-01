import { useState } from 'react';
import { LockKeyhole } from 'lucide-react';
import { fieldsForStep, labels, pathOf, programmeDisplayValue } from '../fields';
import { displayKinds, fieldApplies, formLayoutOf, visibleSections } from '../formLayout';
import { VerbatimLegalText } from '../VerbatimLegalText';

const fiction: Record<string, string | boolean | number> = import.meta.env.DEV ? {
  'representative.name': 'Morgan Example', 'representative.email': 'morgan@example.test',
  'representative.phone': '07000 000010', 'representative.position': 'Director',
  'organisation.name': 'Fictional Example Employer Ltd', 'organisation.address_1': '14 Fictional Road',
  'organisation.city': 'Maidstone', 'organisation.postcode': 'ME14 1AA',
  'organisation.company_registration_number': '12345678', 'organisation.size': 48,
  'organisation.levy_status': 'Non levy paying', 'organisation.agreement_type': 'fixed',
  'organisation.agreement_expires_at': '2027-11-29',
  'learner.name': 'Avery Example', 'learner.email': 'avery@example.test', 'learner.phone': '07000 000011',
  'programme.title': 'Marketing Executive Level 4', 'programme.programme_ref': 'ME_L4',
  'programme.planned_start_date': '2027-02-01', 'programme.planned_end_date': '2028-06-01',
  'programme.duration_months': 16, 'programme.total_cost': '6000.00', 'funding.option': 'non_levy',
  'programme.schedule': 'February 2027 cohort · 1 February 2027 to 1 June 2028',
  'programme.delivery_model': 'Blended delivery', 'programme.schedule_version': 7,
  'line_manager.name': 'Jamie Manager', 'line_manager.first_name': 'Jamie',
  'line_manager.surname': 'Manager', 'line_manager.email': 'jamie@example.test',
  'line_manager.phone': '07000 000012', 'line_manager.same_as_representative': false,
  'line_manager.confirmed': true, 'functional_skills.opt_in': true,
  'functional_skills.english': true, 'functional_skills.maths': false,
} : {};

export function EmployerFormPreview({ content }: { content: Record<string, unknown> }) {
  const layout = visibleSections(formLayoutOf(content));
  const [step, setStep] = useState(0);
  const section = layout[step];
  const declarations = Array.isArray(content.contractDeclarations) ? content.contractDeclarations as { key: string; text: string }[] : [];
  const parts = Array.isArray(content.termsParts) ? content.termsParts as { number: number; heading: string; body: string }[] : [];
  const previewAnswers: Record<string, Record<string, unknown>> = {};
  for (const [path, value] of Object.entries(fiction)) {
    const [group, key] = path.split('.', 2);
    (previewAnswers[group] ||= {})[key] = value;
  }
  for (const item of import.meta.env.DEV ? layout.flatMap(row => row.fields).filter(row => row.path.startsWith('custom.') && !displayKinds.has(row.kind)) : []) {
    const key = item.path.split('.')[1];
    (previewAnswers.custom ||= {})[key] = item.kind === 'bool' ? true : item.kind === 'integer' ? 3
      : item.kind === 'date' ? '2027-03-01' : item.kind === 'email' ? 'example@example.test'
      : item.kind === 'phone' ? '07000 000013' : item.kind === 'select' || item.kind === 'radio'
      ? item.options[0]?.value : 'Fictional example answer';
  }
  if (!section) return null;
  return <div className="cos-builder-form-preview"><div className="cos-builder-form-preview-head"><strong>Kent Business College</strong><span>Contract of Services · draft form preview</span></div>
    <nav aria-label="Employer form preview sections">{layout.map((item, index) => <button type="button" key={item.key} className={step === index ? 'selected' : ''} onClick={() => setStep(index)}>{index + 1}. {item.title}</button>)}</nav>
    <div className="cos-builder-form-preview-body"><small>SECTION {step + 1} OF {layout.length}</small><h3>{section.title}</h3><p>{section.description}</p>
      {fieldsForStep(step, layout).map(field => {
        const path = pathOf(field); const [group, key] = path.split('.', 2);
        const setting = section.fields.find(item => item.path === path);
        if (!setting || !fieldApplies(setting, previewAnswers)) return null;
        const value = previewAnswers[group]?.[key];
        if (field.section === 'declarations' || path === 'representative.authority_declared') return null;
        if (field.kind === 'headline') return <h4 key={path}>{field.label}</h4>;
        if (field.kind === 'description') return <p key={path}>{field.label}{field.description ? ` ${field.description}` : ''}</p>;
        if (field.kind === 'divider') return <hr key={path} />;
        return <div className="cos-builder-preview-field" key={path}><label>{field.label || labels[path]}{field.required ? ' *' : ''}</label>
          {field.description ? <small>{field.description}</small> : null}
          {path === 'funding.option' ? <div className="cos-builder-preview-funding">{field.options?.map(option => <label key={option.value}><input type="radio" disabled checked={value === option.value} readOnly /> <span><strong>{option.label}</strong><small>{option.description}</small></span></label>)}</div>
            : field.mode === 'system' || field.mode === 'correction' && value !== undefined ? <><div className="cos-builder-preview-locked"><LockKeyhole size={12} /> {field.section === 'programme' ? programmeDisplayValue(path, value) : String(value ?? 'Not provided')} <span>{field.mode === 'system' ? 'From system' : 'Prefilled'}</span></div>
            {field.mode === 'correction' ? <small className="cos-builder-preview-correction">Request a correction</small> : null}</>
            : field.kind === 'bool' ? <label className="cos-builder-preview-check"><input type="checkbox" disabled checked={value === true} /> {field.label || labels[path]}</label>
              : field.kind === 'radio' ? <div className="cos-builder-preview-funding">{field.options?.map(option => <label key={option.value}><input type="radio" disabled checked={value === option.value} readOnly /> <span><strong>{option.label}</strong><small>{option.description}</small></span></label>)}</div>
              : field.options?.length ? <select disabled value={String(value ?? '')}><option value="">Select an option</option>{field.options.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}</select>
                : <input disabled type={field.kind === 'date' ? 'date' : field.kind === 'email' ? 'email' : field.kind === 'phone' ? 'tel' : field.kind === 'integer' ? 'number' : 'text'} value={String(value ?? '')} placeholder="To be completed by the employer" />}
        </div>;
      })}
      {section.key === 'declarations' ? <><h4>Terms &amp; Conditions</h4>{parts.map(part => <details key={part.number}><summary>{part.heading}</summary><VerbatimLegalText text={part.body} /></details>)}
        {declarations.map(row => {
          const path = row.key === 'authority' ? 'representative.authority_declared' : row.key === 'employer' ? 'declarations.employer' : row.key === 'terms' ? 'declarations.terms_accepted' : row.key === 'logo' ? 'declarations.logo_consent' : '';
          const field = section.fields.find(item => item.path === path);
          return field?.visible ? <div className="cos-builder-preview-declaration" key={row.key}><p>{row.text}</p><label><input type="checkbox" disabled /> {field.label}</label></div> : null;
        })}</> : null}
    </div><div className="cos-builder-form-preview-foot">{import.meta.env.DEV ? 'FICTIONAL TEST PREVIEW · No answers are saved or submitted.' : 'Draft preview · No answers are saved or submitted.'}</div>
  </div>;
}
