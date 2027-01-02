import { VerbatimLegalText } from '../VerbatimLegalText';
import { LegalReviewSummary, type LegalReviewDecision } from './LegalReviewSummary';

type Part = { number: number; heading: string; body: string };
type Declaration = { key: string; text: string; required: boolean };

const numbers = [1, 2, 3, 4, 5] as const;
const builderHeadings: Record<string, string> = {
  parties: 'Parties', programme: 'Programme Details', terms: 'Terms & Conditions',
  funding: 'Payment & Funding', employment: 'Employment Details',
  signatures: 'Signatures & Execution', appendices: 'Appendices',
};
type BuilderSection = { key: string; heading: string; body: string; clauses?: { id: string; body: string }[] };
const builderKeys = Object.keys(builderHeadings);
const placeholderKeys = ['learner.name', 'learner.email', 'organisation.name', 'organisation.company_registration_number', 'representative.name', 'representative.email', 'programme.title', 'programme.programme_ref', 'programme.start_date', 'line_manager.name', 'contract.reference', 'contract.date'];

function partsOf(content: Record<string, unknown>): Part[] {
  return Array.isArray(content.termsParts) ? content.termsParts as Part[] : [];
}

function missingOf(content: Record<string, unknown>): string[] {
  return Array.isArray(content.missingClauses) ? content.missingClauses as string[] : [];
}

export function LegalPartsEditor({ content, onChange }: {
  content: Record<string, unknown>;
  onChange: (content: Record<string, unknown>) => void;
}) {
  const parts = partsOf(content);
  const missing = missingOf(content);
  const builderRows = Array.isArray(content.builderSections) ? content.builderSections as BuilderSection[] : [];
  const sections = [...builderRows, ...builderKeys.filter(key => !builderRows.some(row => row.key === key)).map(key => ({ key, heading: builderHeadings[key], body: '' }))];
  const updateBuilder = (key: string, patch: Partial<BuilderSection>) => onChange({ ...content,
    builderSections: sections.map(row => row.key === key ? { ...row, ...patch } : row) });
  const moveBuilder = (key: string, direction: number) => {
    const next = [...sections]; const index = next.findIndex(row => row.key === key);
    const target = index + direction;
    if (target < 0 || target >= next.length) return;
    [next[index], next[target]] = [next[target], next[index]];
    onChange({ ...content, builderSections: next });
  };
  const update = (number: number, key: 'heading' | 'body', value: string) => {
    const next = numbers.map(index => {
      const existing = parts.find(part => part.number === index);
      return { number: index, heading: existing?.heading || '', body: existing?.body || '',
        ...(index === number ? { [key]: value } : {}) };
    });
    onChange({ ...content, termsParts: next });
  };
  return <div className="cos-admin-parts-editor">
    <h3>Contract Builder sections</h3><p className="cos-admin-muted">These sections appear in the PDF in the order shown. Mandatory contract fields and signature evidence are generated separately.</p>
    {sections.map((section, index) => <section className="cos-admin-part-editor" key={section.key}><div className="cos-admin-card-head"><h4>{builderHeadings[section.key]}</h4><div className="cos-admin-actions"><button type="button" disabled={index === 0} onClick={() => moveBuilder(section.key, -1)} aria-label={`Move ${builderHeadings[section.key]} up`}>↑</button><button type="button" disabled={index === sections.length - 1} onClick={() => moveBuilder(section.key, 1)} aria-label={`Move ${builderHeadings[section.key]} down`}>↓</button></div></div><label className="cos-admin-note">Section heading<input value={section.heading} onChange={event => updateBuilder(section.key, { heading: event.target.value })} /></label><label className="cos-admin-note">Clauses and content<textarea rows={5} value={section.body} onChange={event => updateBuilder(section.key, { body: event.target.value })} /></label><div className="cos-admin-format-bar"><button type="button" onClick={() => updateBuilder(section.key, { body: `${section.body}${section.body ? '\n' : ''}**Bold text**` })}>Bold</button><button type="button" onClick={() => updateBuilder(section.key, { body: `${section.body}${section.body ? '\n' : ''}1. New clause` })}>Add clause</button><select aria-label={`Insert dynamic field in ${builderHeadings[section.key]}`} value="" onChange={event => updateBuilder(section.key, { body: `${section.body}{{${event.target.value}}}` })}><option value="">Insert dynamic field</option>{placeholderKeys.map(key => <option key={key} value={key}>{key}</option>)}</select><button type="button" onClick={() => updateBuilder(section.key, { body: '' })}>Clear section</button></div></section>)}
    <label className="cos-admin-note">Terms document version<input value={String(content.termsVersion || '')}
      onChange={event => onChange({ ...content, termsVersion: event.target.value })} /></label>
    {missing.length ? <div className="cos-admin-alert error cos-admin-source-warning"><strong>Unapproved source draft · publication blocked</strong><p>The available original text ends during clause 17.1. Missing text must be supplied and reviewed before legal approval.</p><ul>{missing.map(item => <li key={item}>{item}</li>)}</ul></div> : null}
    {typeof content.termsText === 'string' && content.termsText.trim() && !parts.length
      ? <div className="cos-admin-alert">This older draft contains one unstructured Terms text. Move the approved wording into the five parts before saving and publishing. The text is shown below for reference only.<pre>{content.termsText}</pre></div> : null}
    <h3>Terms and Conditions · five original parts</h3>
    <p className="cos-admin-muted">Enter the full approved wording for each part. Checking “reviewed” does not replace the actual text.</p>
    {numbers.map(number => {
      const part = parts.find(item => item.number === number);
      return <section className="cos-admin-part-editor" key={number}>
        <h4>Part {number}</h4>
        <label className="cos-admin-note">Part {number} heading<input value={part?.heading || ''}
          onChange={event => update(number, 'heading', event.target.value)} /></label>
        <label className="cos-admin-note">Part {number} full text<textarea rows={7} value={part?.body || ''}
          onChange={event => update(number, 'body', event.target.value)} /></label>
        <div className="cos-admin-format-bar"><button type="button" onClick={() => update(number, 'body', `${part?.body || ''}${part?.body ? '\n' : ''}**Clause heading**`)}>Add heading</button><button type="button" onClick={() => update(number, 'body', `${part?.body || ''}${part?.body ? '\n' : ''}${number}. New clause`)}>Add clause</button><button type="button" onClick={() => update(number, 'body', '')}>Clear part</button></div>
      </section>;
    })}
  </div>;
}
export function PublishedTerms({ content }: { content: Record<string, unknown> }) {
  const parts = partsOf(content);
  const declarations = Array.isArray(content.contractDeclarations) ? content.contractDeclarations as Declaration[] : [];
  const originalAcceptance = (content.sourceStatements as { acceptance?: string } | undefined)?.acceptance;
  return <div className="cos-builder-template-contents">
    <p>Document version: {String(content.termsVersion || 'Unassigned')}</p>
    {numbers.map(number => {
      const part = parts.find(item => item.number === number);
      return <details key={number} className="cos-admin-preview-part">
        <summary>Part {number}: {part?.heading || 'Heading missing'}</summary>
        <VerbatimLegalText text={part?.body || 'Full text missing'} className="cos-admin-preview-body" />
      </details>;
    })}
    <label className="cos-admin-check"><input type="checkbox" disabled />
      {declarations.find(item => item.key === 'terms')?.text || 'I accept the Terms and Conditions'}
    </label>
    {originalAcceptance && <p className="cos-admin-muted">{originalAcceptance}</p>}
  </div>;
}

export function LegalTemplateContents({ content }: { content: Record<string, unknown> }) {
  const missing = missingOf(content);
  const declarations = Array.isArray(content.contractDeclarations) ? content.contractDeclarations as Declaration[] : [];
  const sourceStatements = content.sourceStatements && typeof content.sourceStatements === 'object'
    ? content.sourceStatements as Record<string, string> : {};
  const decision = content.legalReviewDecision as LegalReviewDecision | undefined;
  return <div className="cos-builder-template-contents">
    {Array.isArray(content.builderSections) && (content.builderSections as BuilderSection[]).map(row => {
      const clauses = row.clauses?.length ? row.clauses : [{ id: 'original', body: row.body }];
      if (!clauses.some(clause => clause.body?.trim())) return null;
      return <details key={row.key}><summary>{row.heading}</summary>
        {clauses.map(clause => <VerbatimLegalText key={clause.id} text={clause.body} className="cos-admin-preview-body" />)}
      </details>;
    })}
    {decision ? <LegalReviewSummary findings={decision.findings} decision={decision} /> : missing.length ? <p><strong>Unapproved and incomplete:</strong> {missing.join('; ')}</p> : null}
    <h4>Declarations and optional permissions</h4>
    {declarations.filter(row => row.key !== 'terms').map(row => <div className="cos-admin-preview-declaration" key={row.key}>
      <strong>{row.key.replaceAll('_', ' ')} · {row.required ? 'mandatory' : 'optional'}</strong>
      <p>{row.text || 'Wording missing'}</p>
    </div>)}
    {(['dataProcessing', 'marketing'] as const).map(key => sourceStatements[key] ? <div className="cos-admin-preview-declaration" key={key}>
      <strong>Original {key === 'dataProcessing' ? 'data processing' : 'marketing'} statement · source only, no active consent</strong>
      <p>{sourceStatements[key]}</p>
    </div> : null)}
  </div>;
}
