import { Fragment, useState } from 'react';
import { LockKeyhole } from 'lucide-react';
import { fieldsForStep, labels, levelInProgrammeTitle, pathOf, programmeDisplayValue } from '../fields';
import { displayKinds, fieldApplies, formLayoutOf, visibleSections } from '../formLayout';
import { VerbatimLegalText } from '../VerbatimLegalText';

const partyHeading: Record<string, string> = {
  'organisation.name': 'Employer / Organisation',
  'organisation.address_1': 'Registered address',
  'representative.name': 'Employer Representative',
  'learner.name': 'Apprentice',
  'organisation.agreement_type': 'Agreement details',
};

const fiction: Record<string, string | boolean | number> = import.meta.env.DEV ? {
  'representative.name': 'Morgan Example', 'representative.email': 'morgan@example.test',
  'representative.phone': '07000 000010', 'representative.position': 'Director',
  'organisation.name': 'Fictional Example Employer Ltd', 'organisation.address_1': '14 Fictional Road',
  'organisation.city': 'Maidstone', 'organisation.postcode': 'ME14 1AA',
  'organisation.company_registration_number': '12345678', 'organisation.size': 48,
  'organisation.levy_status': 'Non levy paying', 'organisation.agreement_type': 'fixed',
  'organisation.agreement_expires_at': '2027-11-29',
  'organisation.agreement_expiry_rule': 'full_programme',
  'learner.name': 'Avery Example', 'learner.email': 'avery@example.test', 'learner.phone': '07000 000011',
  'programme.title': 'Marketing Executive Level 4', 'programme.programme_ref': 'ME_L4',
  'programme.planned_start_date': '2027-02-01', 'programme.planned_end_date': '2028-06-01',
  'programme.duration_months': 16, 'programme.total_cost': '6000.00', 'funding.option': 'non_levy',
  'programme.level': 4, 'programme.accepted': true, 'programme.standard_sequence_shared': true,
  'funding.eligibility_confirmed': true,
  'declarations.wage_compliance': true, 'declarations.accuracy': true,
  'declarations.marketing_consent': false, 'declarations.logo_consent': false,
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
  if (import.meta.env.DEV) {
    const route = new URLSearchParams(window.location.search).get('funding');
    if (route === 'levy' || route === 'non_levy' || route === 'levy_transfer') {
      (previewAnswers.funding ||= {}).option = route;
      if (route === 'levy_transfer') {
        previewAnswers.funding.transfer_subsidy = 'under_315000';
        previewAnswers.funding.sending_employer_name = 'Fictional Sending Employer Ltd';
      }
    }
  }
  if (layout[0]?.key === 'agreement') (previewAnswers.programme ||= {}).schedule = { modules: [
    { title: 'Fictional module one', description: 'Illustrative learning only', weeks: 8 },
    { title: 'Fictional module two', description: 'Illustrative learning only', weeks: 10 },
  ] };
  for (const item of import.meta.env.DEV ? layout.flatMap(row => row.fields).filter(row => row.path.startsWith('custom.') && !displayKinds.has(row.kind)) : []) {
    const key = item.path.split('.')[1];
    (previewAnswers.custom ||= {})[key] = item.kind === 'bool' ? true : item.kind === 'integer' ? 3
      : item.kind === 'date' ? '2027-03-01' : item.kind === 'email' ? 'example@example.test'
      : item.kind === 'phone' ? '07000 000013' : item.kind === 'select' || item.kind === 'radio'
      ? item.options[0]?.value : 'Fictional example answer';
  }
  return <div className="cos-builder-form-preview"><div className="cos-builder-form-preview-head"><strong>Kent Business College</strong><span>Contract of Services · draft form preview</span></div>
    <nav aria-label="Employer form preview sections">{layout.map((item, index) => <button type="button" key={item.key} className={step === index ? 'selected' : ''} onClick={() => setStep(index)}>{index + 1}. {item.title}</button>)}<button type="button" className={step === layout.length ? 'selected' : ''} onClick={() => setStep(layout.length)}>{layout.length + 1}. Review &amp; Sign</button></nav>
    <div className="cos-builder-form-preview-body"><small>SECTION {step + 1} OF {layout.length + 1}</small>{section ? <><h3>{section.title}</h3><p>{section.description}</p>
      {section.key === 'agreement' ? <div className="cos-builder-preview-field"><h4>Training Provider</h4><p>Kent Business College Ltd · Provider details are controlled by KBC.</p></div> : null}
      {fieldsForStep(step, layout).map(field => {
        const path = pathOf(field); const [group, key] = path.split('.', 2);
        const setting = section.fields.find(item => item.path === path);
        if (!setting || !fieldApplies(setting, previewAnswers)) return null;
        if (path === 'programme.level' && levelInProgrammeTitle(previewAnswers.programme?.title, previewAnswers.programme?.level)) return null;
        const value = previewAnswers[group]?.[key];
        if ((field.section === 'declarations' && path !== 'declarations.wage_compliance') || path === 'representative.authority_declared') return null;
        if (field.kind === 'headline') return <h4 key={path}>{field.label}</h4>;
        if (field.kind === 'description') return <p key={path}>{field.label}{field.description ? ` ${field.description}` : ''}</p>;
        if (field.kind === 'divider') return <hr key={path} />;
        if (path === 'programme.schedule') {
          const schedule = previewAnswers.programme?.schedule as { modules?: { title: string; description: string; weeks: number }[] } | undefined;
          return <div className="cos-builder-preview-field" key={path}><h4>{field.label}</h4><table className="cos-builder-preview-modules"><thead><tr><th>Module</th><th>Description</th><th>Duration</th></tr></thead><tbody>{schedule?.modules?.map(row => <tr key={row.title}><td>{row.title}</td><td>{row.description}</td><td>{row.weeks} weeks</td></tr>)}</tbody></table></div>;
        }
        return <Fragment key={path}>
          {section.key === 'agreement' && partyHeading[path] ? <h4 className="cos-builder-preview-group-heading">{partyHeading[path]}</h4> : null}
          <div className="cos-builder-preview-field"><label>{field.label || labels[path]}{field.required ? ' *' : ''}</label>
          {field.description ? <small>{field.description}</small> : null}
          {path === 'programme.title' ? <small>The displayed content, duration and price are indicative. Initial Assessment and Recognition of Prior Learning may change them before the individual Training Plan is agreed.</small> : null}
          {path === 'funding.option' ? <div className="cos-builder-preview-funding">{field.options?.map(option => <label key={option.value}><input type="radio" disabled checked={value === option.value} readOnly /> <span><strong>{option.label}</strong><small>{option.description}</small></span></label>)}</div>
            : path === 'functional_skills.opt_in' ? <div className="cos-builder-preview-funding"><label><input type="radio" disabled checked={value === true} readOnly /> Yes — additional English and/or Maths</label><label><input type="radio" disabled checked={value === false} readOnly /> No — do not opt in</label></div>
            : field.mode === 'system' || field.mode === 'correction' && value !== undefined ? <><div className="cos-builder-preview-locked"><LockKeyhole size={12} /> {field.section === 'programme' ? programmeDisplayValue(path, value) : String(value ?? 'Not provided')} <span>{field.mode === 'system' ? 'From system' : 'Prefilled'}</span></div>
            {field.mode === 'correction' ? <small className="cos-builder-preview-correction">Request a correction</small> : null}</>
            : field.kind === 'bool' ? <label className="cos-builder-preview-check"><input type="checkbox" disabled checked={value === true} /> {field.label || labels[path]}</label>
              : field.kind === 'radio' ? <div className="cos-builder-preview-funding">{field.options?.map(option => <label key={option.value}><input type="radio" disabled checked={value === option.value} readOnly /> <span><strong>{option.label}</strong><small>{option.description}</small></span></label>)}</div>
              : field.options?.length ? <select disabled value={String(value ?? '')}><option value="">Select an option</option>{field.options.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}</select>
                : <input disabled type={field.kind === 'date' ? 'date' : field.kind === 'email' ? 'email' : field.kind === 'phone' ? 'tel' : field.kind === 'integer' ? 'number' : 'text'} value={String(value ?? '')} placeholder="To be completed by the employer" />}
        </div></Fragment>;
      })}
      {section.key === 'declarations' ? <><h4>Privacy information</h4><p>{(content.sourceStatements as Record<string, string> | undefined)?.dataProcessing || 'Privacy wording requires review.'}</p><h4>Terms &amp; Conditions</h4>{parts.map(part => <details key={part.number}><summary>{part.heading}</summary><VerbatimLegalText text={part.body} />{section.fields.some(field => field.path === `declarations.terms_part_${part.number}_accepted`) ? <label className="cos-builder-preview-check"><input type="checkbox" disabled /> I have read and accept Part {part.number} of this Terms version.</label> : null}</details>)}
        {declarations.map(row => {
          const path = row.key === 'authority' ? 'representative.authority_declared' : row.key === 'employer' ? 'declarations.employer' : row.key === 'terms' ? 'declarations.terms_accepted' : row.key === 'logo' ? 'declarations.logo_consent' : row.key === 'marketing' ? 'declarations.marketing_consent' : '';
          const field = section.fields.find(item => item.path === path);
          return field?.visible ? <div className="cos-builder-preview-declaration" key={row.key}><p>{row.text}</p><label><input type="checkbox" disabled /> {field.label}</label></div> : null;
        })}{section.fields.some(field => field.path === 'declarations.accuracy' && field.visible) ? <div className="cos-builder-preview-declaration"><label><input type="checkbox" disabled checked={false} /> I confirm that the information in this agreement is accurate and complete.</label></div> : null}</> : null}</> : <><h3>Review &amp; Sign</h3><p>Review the entire completed agreement and exact issued PDF before the Employer Representative signs. KBC countersigns separately.</p>{layout.map(row => <section className="cos-builder-preview-review" key={row.key}><h4>{row.title}</h4><dl>{row.fields.filter(field => field.visible && !displayKinds.has(field.kind) && fieldApplies(field, previewAnswers) && !(field.path === 'programme.level' && levelInProgrammeTitle(previewAnswers.programme?.title, previewAnswers.programme?.level))).map(field => {
          const [group, key] = field.path.split('.', 2);
          const value = previewAnswers[group]?.[key];
          const choice = field.options.find(option => option.value === value);
          const shown = field.path === 'programme.schedule'
            ? ((value as { modules?: { title: string }[] } | undefined)?.modules || []).map(module => module.title).join(', ')
            : choice?.label || (typeof value === 'boolean' ? value ? 'Yes' : 'No' : String(value ?? 'To be completed'));
          return <div key={field.path}><dt>{field.label}</dt><dd>{shown || 'To be completed'}</dd></div>;
        })}</dl></section>)}<p className="cos-builder-preview-locked">Signing is unavailable while the legal source is incomplete and unapproved.</p></>}
    </div><div className="cos-builder-form-preview-foot">{import.meta.env.DEV ? 'FICTIONAL TEST PREVIEW · No answers are saved or submitted.' : 'Draft preview · No answers are saved or submitted.'}</div>
  </div>;
}
