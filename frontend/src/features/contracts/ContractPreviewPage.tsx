import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertCircle, ArrowLeft, ArrowRight, Check, CheckCircle2, FilePenLine, LockKeyhole, Mail, Save, ShieldCheck } from 'lucide-react';
import { Panel } from '@/components/ui/Panel';
import { ExternalSignaturePad } from './ExternalSignaturePad';
import { HttpContractApi } from './httpClient';
import { contractSigningUiEnabled } from './featureFlags';
import { VerbatimLegalText } from './VerbatimLegalText';
import { displayValue, fieldsForStep, isReadOnlyField, labels, levelInProgrammeTitle, pathOf, programmeDisplayValue, requiresField, steps, validationForStep, valueOf } from './fields';
import { fieldError, inlineCorrection, levyChoice, levyStatuses, ordinaryFields, phoneFields, populatedSource, proposedAnswers } from './employerFields';
import { ContractAccessError } from './types';
import { explainSigningBlocker, explainIssuanceError } from './signingReadiness';
import { defaultFormLayout, displayKinds, fieldApplies, sectionKeys, visibleSections } from './formLayout';
import type { FormSection } from './formLayout';
import type { ContractAnswers, ContractApi, ContractDraft, ContractProgress, FieldDefinition, FieldSource } from './types';
import './contract.css';

type Mode = 'opening' | 'access' | 'code' | 'resume' | 'resume-code' | 'session-ended' | 'ready';
const copy = <T,>(value: T): T => structuredClone(value);
const emptyProgress = (): ContractProgress => ({ lastSection: 0, maxReached: 0, correctionDrafts: {} });
const progressOf = (draft: ContractDraft): ContractProgress => draft.progress || emptyProgress();
const reviewIndexOf = (draft: ContractDraft) => visibleSections(draft.legal.formLayout || defaultFormLayout).length;
const addressKeys = new Set(['address_1', 'address_2', 'city', 'county', 'postcode']);

function reviewValue(field:FieldDefinition,value:unknown) {
  if(pathOf(field)==='organisation.levy_status') return levyChoice(value) || displayValue(value);
  if(pathOf(field)==='programme.schedule' && value && typeof value==='object') {
    const schedule=value as {name?:string;modules?:{title?:string;weeks?:number}[]};
    if(schedule.modules?.length)return [schedule.name,...schedule.modules.map(module=>`${module.title || 'Module'}${module.weeks ? ` (${module.weeks} weeks)` : ''}`)].filter(Boolean).join('; ');
  }
  const option=field.options?.find(item=>item.value===value);
  if(option) return option.label;
  if(field.section==='programme') return programmeDisplayValue(pathOf(field),value);
  return displayValue(value);
}

function answerPatch(current: ContractAnswers, saved: ContractAnswers, layout: FormSection[]): ContractAnswers {
  const patch: ContractAnswers = {};
  for (const field of layout.flatMap((_, index) => fieldsForStep(index, layout))) {
    if (field.mode === 'system' || displayKinds.has(field.kind)) continue;
    const before = saved[field.section]?.[field.key];
    const after = current[field.section]?.[field.key];
    if (JSON.stringify(before) !== JSON.stringify(after)) {
      (patch[field.section] ||= {})[field.key] = after ?? null;
    }
  }
  return patch;
}

function FieldCorrectionAction({field,source,pending,disabled,onClick}:{
  field:FieldDefinition;source?:FieldSource;pending?:boolean;disabled?:boolean;onClick:()=>void;
}) {
  if(!populatedSource(source) || !isReadOnlyField(field,source) ||
    !['organisation','representative','learner','programme'].includes(field.section))return null;
  if(pending)return <span className="contract-field-correction-status" role="status">Pending review</span>;
  const group={organisation:'Employer',representative:'Employer Representative',learner:'Apprentice',programme:'Programme'}[field.section];
  return <button type="button" className="contract-field-correction" disabled={disabled}
    aria-label={`Request correction for ${field.label || labels[pathOf(field)]} (${group})`} onClick={onClick}>Request correction</button>;
}

function ContractField({ field, value, source, onChange, onCorrection, correctionPending, legalApproved, labelOverride, editingDisabled, error, levyOptions=levyStatuses }: {
  field: FieldDefinition;
  value: unknown;
  source?: FieldSource;
  onChange: (value: string | number | boolean) => void;
  onCorrection: () => void;
  correctionPending?: boolean;
  legalApproved: boolean;
  labelOverride?: string;
  editingDisabled?: boolean;
  error?: string;
  levyOptions?: string[];
}) {
  const path = pathOf(field);
  const label = labelOverride || field.label || labels[path] || path;
  if (field.kind === 'headline') return <h3 className="contract-subheading">{label}</h3>;
  if (field.kind === 'description') return <p className="contract-field-hint">{label}{field.description ? ` ${field.description}` : ''}</p>;
  if (field.kind === 'divider') return <hr className="contract-form-divider" />;
  const locked = isReadOnlyField(field, source);
  const correctionAction=<FieldCorrectionAction field={field} source={source} pending={correctionPending} disabled={editingDisabled} onClick={onCorrection}/>;
  const controlId=`field-${path}`,hintId=`hint-${path}`,errorId=`error-${path}`;
  const feedback=error ? <p className="contract-field-error" id={errorId}>{error}</p> : null;
  const described=[field.description ? hintId : '',error ? errorId : ''].filter(Boolean).join(' ') || undefined;
  const aria={ 'aria-invalid':error ? true : undefined,'aria-describedby':described };
  if (path === 'funding.option') {
    return <fieldset className="contract-funding-options" data-field={path} disabled={editingDisabled} {...aria}>
      <legend>{label}{field.required ? ' *' : ''}</legend>
      {field.options?.map(option => <label className={`contract-funding-card ${value === option.value ? 'selected' : ''}`} key={option.value}>
        <input type="radio" name="contract-funding-option" value={option.value} checked={value === option.value}
          onChange={() => onChange(option.value)} />
        <span><strong>{option.label}</strong><small>{option.description}</small></span>
      </label>)}{feedback}
    </fieldset>;
  }
  if (path === 'programme.schedule') {
    const schedule = value && typeof value === 'object' ? value as { modules?: { title?: string; description?: string; weeks?: number }[] } : {};
    return <div className="contract-field contract-module-block" data-field={path}><div className="contract-module-heading"><h3>{label}</h3>{correctionAction}</div>
      {Array.isArray(schedule.modules) && schedule.modules.length ? <div className="contract-module-table-wrap"><table className="contract-module-table"><thead><tr><th scope="col">Module</th><th scope="col">Description</th><th scope="col">Duration</th></tr></thead><tbody>{schedule.modules.map((module, index) =>
        <tr key={`${module.title}-${index}`}><th scope="row">{module.title || 'Module details unavailable'}</th><td>{module.description || 'Description not available'}</td><td>{module.weeks ? `${module.weeks} weeks` : 'Not available'}</td></tr>)}</tbody></table></div>
        : <p className="contract-field-hint">Assigned modules need staff review before this agreement can be issued.</p>}</div>;
  }
  if (path === 'functional_skills.opt_in') return <fieldset className="contract-funding-options" data-field={path} disabled={editingDisabled} {...aria}>
    <legend>{label} *</legend><p className="contract-field-hint">{field.description}</p>
    {([{ choice: true, title: 'Yes', detail: 'Additional fully funded English and/or Maths, with two extra hours of classes per week, subject to funding rules.' },
       { choice: false, title: 'No', detail: 'I do not wish to opt in for Functional Skills for this learner.' }] as const).map(option =>
      <label className={`contract-funding-card ${value === option.choice ? 'selected' : ''}`} key={option.title}><input type="radio" name="functional-skills-opt-in" checked={value === option.choice} onChange={() => onChange(option.choice)} /><span><strong>{option.title}</strong><small>{option.detail}</small></span></label>)}{feedback}</fieldset>;
  if (field.kind === 'bool') {
    return <div className="contract-check-row" data-field={path}>
      <label className="contract-check">
        <input type="checkbox" name={path} {...aria} checked={value === true} disabled={editingDisabled || locked || (!legalApproved && ['declarations.employer', 'declarations.terms_accepted', 'declarations.logo_consent', 'representative.authority_declared'].includes(path))}
          onChange={event => onChange(event.target.checked)} />
        <span>{label}{field.required ? <em aria-label="required"> *</em> : null}</span>
      </label>
      {correctionAction}
      {feedback}
    </div>;
  }
  if (field.kind === 'radio') return <fieldset className="contract-funding-options" data-field={path} disabled={editingDisabled} {...aria}>
    <legend>{label}{field.required ? ' *' : ''}</legend>{field.options?.map(option => <label className="contract-funding-card" key={option.value}>
      <input type="radio" name={path} value={option.value} checked={value === option.value} onChange={() => onChange(option.value)} />
      <span><strong>{option.label}</strong>{option.description ? <small>{option.description}</small> : null}</span></label>)}{feedback}</fieldset>;
  return <div className="contract-field" data-field={path}>
    <div className="contract-field-top"><label id={`label-${path}`} htmlFor={controlId}>{label}{field.required ? <em aria-label="required"> *</em> : null}</label>
      {locked ? <span className="contract-field-actions"><LockKeyhole size={13} aria-label="Read only" />{correctionAction}</span> : null}</div>
    {field.description ? <p className="contract-field-hint" id={hintId}>{field.description}</p> : null}
    {locked || field.kind === 'object' ? <div id={controlId} className="contract-readonly" role="textbox" aria-readonly="true" aria-labelledby={`label-${path}`} tabIndex={0} {...aria}>{field.section === 'programme' ? programmeDisplayValue(path, value) : displayValue(value)}</div>
      : path==='organisation.levy_status' ? <select id={controlId} name={path} autoComplete="off" disabled={editingDisabled} value={levyChoice(value)} {...aria} onChange={event=>onChange(event.target.value)}><option value="">Select levy status</option>{levyOptions.map(option=><option key={option} value={option}>{option}</option>)}{value && !levyOptions.includes(levyChoice(value)) ? <option value={String(value)} disabled>Select a valid levy status</option>:null}</select>
      : field.kind === 'select' ? <select id={controlId} name={path} autoComplete="off" disabled={editingDisabled} {...aria} value={String(value || '')} onChange={event => onChange(event.target.value)}><option value="">Select an option</option>{field.options?.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}</select>
      : field.key === 'agreement_type' ? <select id={controlId} name={path} autoComplete="off" disabled={editingDisabled} {...aria} value={String(value || '')} onChange={event => onChange(event.target.value)}>
          <option value="">Select agreement type</option>{(field.options?.length ? field.options : [{ value: 'fixed', label: 'Fixed programme' }, { value: 'multiple', label: 'Multiple programmes — staff review required' }]).map(option => <option key={option.value} value={option.value} disabled={option.value === 'multiple'}>{option.label}</option>)}
        </select>
      : <input id={controlId} name={path} autoComplete="off" disabled={editingDisabled} {...aria} spellCheck={field.kind==='email' ? false:undefined} type={field.kind === 'email' ? 'email' : phoneFields.has(path) || field.kind === 'phone' ? 'tel' : field.kind === 'integer' ? 'number' : field.kind === 'date' ? 'date' : 'text'}
          inputMode={field.kind==='integer'?'numeric':phoneFields.has(path)?'tel':field.kind==='email'?'email':undefined}
          min={path === 'organisation.size' ? 1 : field.kind === 'integer' ? 0 : undefined} step={field.kind === 'integer' ? 1 : undefined} value={value === null || value === undefined ? '' : String(value)}
          onChange={event => onChange(field.kind === 'integer' ? event.target.value === '' ? '' : Number(event.target.value) : event.target.value)} />}
    {feedback}
  </div>;
}

function CorrectionDialog({ fieldName, original, value, onChange, onClose, onSubmit, error }: {
  fieldName: string; original: unknown; value: { proposed: string; reason: string };
  onChange: (value: { proposed: string; reason: string }) => void;
  onClose: () => void; onSubmit: (proposed: string, reason: string) => Promise<void>;
  error?: string;
}) {
  const [busy, setBusy] = useState(false);
  const dialogRef=useRef<HTMLDivElement>(null);
  const closeRef=useRef(onClose),busyRef=useRef(busy);
  closeRef.current=onClose;busyRef.current=busy;
  useEffect(()=>{
    const previous=document.activeElement as HTMLElement|null;
    dialogRef.current?.querySelector<HTMLElement>('select,input,textarea')?.focus();
    const keyboard=(event:KeyboardEvent)=>{
      if(event.key==='Escape') {if(!busyRef.current)closeRef.current();return;}
      if(event.key!=='Tab')return;
      const controls=Array.from(dialogRef.current?.querySelectorAll<HTMLElement>('button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled)') || []);
      const first=controls[0],last=controls.at(-1);
      if(event.shiftKey && document.activeElement===first) {event.preventDefault();last?.focus();}
      else if(!event.shiftKey && document.activeElement===last) {event.preventDefault();first?.focus();}
    };
    document.addEventListener('keydown',keyboard);
    return()=>{document.removeEventListener('keydown',keyboard);previous?.focus();};
  },[]);
  return <div className="contract-modal-backdrop" role="presentation">
    <div ref={dialogRef} className="contract-modal" role="dialog" aria-modal="true" aria-labelledby="correction-title">
      <div className="contract-modal-heading"><h2 id="correction-title">Request a correction</h2><button type="button" onClick={onClose} disabled={busy} aria-label="Close correction dialog">×</button></div>
      <p>Staff review correction requests. The existing master record stays unchanged until a controlled update is completed.</p>
      {error ? <p className="contract-field-error" role="alert">{error}</p>:null}
      <div className="contract-correction-original"><span>Field</span><strong>{fieldName}</strong></div>
      <div className="contract-correction-original"><span>Current value</span><strong>{displayValue(original)}</strong></div>
      <label className="contract-modal-field">Proposed value<input required maxLength={2000} disabled={busy} value={value.proposed} onChange={event => onChange({ ...value, proposed: event.target.value })} /></label>
      <label className="contract-modal-field">Reason for change<textarea required maxLength={2000} disabled={busy} value={value.reason} rows={3} onChange={event => onChange({ ...value, reason: event.target.value })} /></label>
      <div className="contract-modal-actions"><button type="button" className="contract-button-secondary" disabled={busy} onClick={onClose}>Cancel</button>
        <button type="button" className="contract-button-primary" disabled={busy || !value.proposed.trim() || !value.reason.trim()} onClick={async () => { setBusy(true); try { await onSubmit(value.proposed, value.reason); } finally { setBusy(false); } }}>Submit request</button></div>
    </div>
  </div>;
}

export function ContractFormPage({ live, scenario, createApi }: {
  live: boolean; scenario: string; createApi: () => ContractApi;
}) {
  const previewEnabled = import.meta.env.DEV && !live;
  const fictionalSigning = previewEnabled && scenario === 'phase8-fictional';
  const signingEnabled = (live && contractSigningUiEnabled) || fictionalSigning;
  const apiRef = useRef<ContractApi | null>(null);
  if (!apiRef.current) apiRef.current = createApi();
  const api = apiRef.current;
  const tokenRef = useRef<string | null>(previewEnabled && scenario !== 'consumed'
    ? new URLSearchParams(window.location.hash.slice(1)).get('t') || 'preview-token' : null);
  const accessAttempt = useRef<{ pending: Promise<ContractDraft>; fromLink: boolean } | null>(null);
  const [mode, setMode] = useState<Mode>(live ? 'opening' : previewEnabled && scenario === 'consumed' ? 'resume' : 'access');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [draft, setDraft] = useState<ContractDraft | null>(null);
  const [storedAnswers, setAnswers] = useState<ContractAnswers>({});
  const [step, setStep] = useState(0);
  const [maxReached, setMaxReached] = useState(0);
  const [progress, setProgress] = useState<ContractProgress>(emptyProgress);
  const answers = useMemo(()=>proposedAnswers(draft,storedAnswers,progress),[draft,storedAnswers,progress]);
  const [saveStatus, setSaveStatus] = useState<'saving' | 'saved' | 'unable'>('saved');
  const [revisionConflict, setRevisionConflict] = useState(false);
  const draftRef = useRef<ContractDraft | null>(null);
  const answersRef = useRef<ContractAnswers>({});
  const progressRef = useRef<ContractProgress>(emptyProgress());
  const editSerial = useRef(0);
  const autoDelay = useRef(1000);
  const autoTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const retryTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const retryCount = useRef(0);
  const navigationInFlight = useRef(false);
  const signingInFlight = useRef(false);
  const saveInFlight = useRef<Promise<ContractDraft | null> | null>(null);
  const [validation, setValidation] = useState<string[]>([]);
  const [fieldErrors,setFieldErrors] = useState<Record<string,string>>({});
  const [correctionField, setCorrectionField] = useState<string | null>(null);
  const [pdfUrl, setPdfUrl] = useState('');
  const [reviewedPdf, setReviewedPdf] = useState(false);
  const [signTerms, setSignTerms] = useState(false);
  const [signAuthority, setSignAuthority] = useState(false);
  const [signedStatus, setSignedStatus] = useState('');
  const [preparingDocument,setPreparingDocument]=useState(false);
  const [issuanceProblems,setIssuanceProblems]=useState<string[]>([]);
  const [issuanceRetry,setIssuanceRetry]=useState(0);
  const issueAttempt=useRef('');
  const mounted=useRef(true);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;};},[]);
  const dirty = Boolean(draft && (
    JSON.stringify(storedAnswers) !== JSON.stringify(draft.answers)
    || JSON.stringify(progress) !== JSON.stringify(progressOf(draft))));

  const showSessionEnded = useCallback(() => {
    setMode('session-ended');
    setError('');
    setNotice('');
    setCorrectionField(null);
  }, []);

  const applySavedDraft = useCallback((saved: ContractDraft, announceReady = false) => {
    const prior = draftRef.current;
    const pending = Boolean(prior && !prior.document && (
      JSON.stringify(answersRef.current) !== JSON.stringify(prior.answers)
      || JSON.stringify(progressRef.current) !== JSON.stringify(progressOf(prior))));
    draftRef.current = saved; setDraft(saved); setMode('ready');
    if (pending && prior && (prior.id !== saved.id || prior.revision !== saved.revision || Boolean(saved.document))) {
      setRevisionConflict(true); setSaveStatus('unable');
      setError('This draft changed in another session. Your unsaved changes are still visible here. Load the latest saved draft when you are ready to discard them.');
      return;
    }
    if (!pending || saved.document) {
      answersRef.current = copy(saved.answers); progressRef.current = copy(progressOf(saved));
      setAnswers(answersRef.current); setProgress(progressRef.current);
      setStep(saved.document ? reviewIndexOf(saved) : Math.min(progressRef.current.lastSection, reviewIndexOf(saved)));
      setMaxReached(saved.document ? reviewIndexOf(saved) : Math.min(progressRef.current.maxReached, reviewIndexOf(saved)));
      setSaveStatus('saved');
    } else setSaveStatus('saving');
    setRevisionConflict(false); setError(''); setNotice(announceReady ? 'Your saved draft is ready.' : '');
    if (saved.document) { setReviewedPdf(false); setSignTerms(false); setSignAuthority(false); setPdfUrl(''); }
  }, []);

  useEffect(() => () => { if (pdfUrl) URL.revokeObjectURL(pdfUrl); }, [pdfUrl]);
  useEffect(() => {
    let active = true;
    const removeFragment = () => {
      window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search);
    };
    if (!live) {
      if (window.location.hash) removeFragment();
      return;
    }

    const receive = (attempt: NonNullable<typeof accessAttempt.current>) => {
      attempt.pending.then(saved => {
        if (active && accessAttempt.current === attempt) applySavedDraft(saved);
      }).catch(cause => {
        if (!active || accessAttempt.current !== attempt) return;
        if (cause instanceof ContractAccessError && cause.code === 'session_expired') {
          showSessionEnded();
        } else {
          setMode('resume');
          setError(attempt.fromLink && cause instanceof Error ? cause.message : 'The agreement could not be loaded.');
        }
      });
    };
    const openPrivateLink = () => {
      const hash = window.location.hash;
      if (!hash) return false;
      const linkToken = new URLSearchParams(hash.slice(1)).get('t');
      removeFragment();
      if (!linkToken) return false;
      const id = window.location.pathname.split('/')[2];
      const open = async () => {
        if (!api.openLink) throw new Error('The invitation link is unavailable.');
        await api.openLink(id, linkToken);
        return api.loadDraft();
      };
      // A newer link must set its cookie after any earlier access request finishes.
      const previous = accessAttempt.current;
      const attempt = { pending: previous ? previous.pending.then(open, open) : open(), fromLink: true };
      accessAttempt.current = attempt;
      setMode('opening'); setError(''); setNotice('');
      receive(attempt);
      return true;
    };

    window.addEventListener('hashchange', openPrivateLink);
    if (!openPrivateLink()) {
      accessAttempt.current ??= { pending: api.loadDraft(), fromLink: false };
      receive(accessAttempt.current);
    }
    return () => {
      active = false;
      window.removeEventListener('hashchange', openPrivateLink);
    };
  }, [api, applySavedDraft, live, showSessionEnded]);
  useEffect(() => {
    const guard = (event: BeforeUnloadEvent) => { if (dirty) { event.preventDefault(); event.returnValue = ''; } };
    window.addEventListener('beforeunload', guard);
    return () => window.removeEventListener('beforeunload', guard);
  }, [dirty]);
  useEffect(() => () => {
    if (autoTimer.current) clearTimeout(autoTimer.current);
    if (retryTimer.current) clearTimeout(retryTimer.current);
  }, []);
  useEffect(()=>{
    if(!window.matchMedia || !window.matchMedia('(max-width:700px)').matches)return;
    const active=document.querySelector<HTMLElement>('.contract-sidebar [aria-current="step"]');
    const list=active?.closest('ol');
    if(active && list) list.scrollLeft+=active.getBoundingClientRect().left-list.getBoundingClientRect().left-8;
  },[step,mode]);

  const legalApproved = draft?.legal.status === 'approved';
  const layout = useMemo(() => visibleSections(draft?.legal.formLayout || defaultFormLayout), [draft?.legal.formLayout]);
  const reviewStep = layout.length;
  const sectionKey = layout[step]?.key;
  const semanticStep = step >= reviewStep ? 5 : ({ agreement: 0, employer: 0, learner: 1,
    programme: 2, manager: 3, responsibilities: 6, declarations: 4 } as Record<string, number>)[sectionKey] ?? -1;
  const declarationsStep = layout.findIndex(row => row.key === 'declarations');
  const blockers = useMemo(() => draft && !draft.document ? layout.flatMap((_, index) => validationForStep(index, answers, draft.sectionConfirmations, legalApproved, draft.legal.version, layout)) : [], [draft, answers, legalApproved, layout]);
  const pendingCorrections = draft?.corrections.filter(item => ['pending', 'approved', 'stale'].includes(item.status)) || [];
  const unsentChanges=Object.values(progress.correctionDrafts).some(item=>item.proposed.trim() || item.reason.trim());
  const signingProblems=[...new Set([
    ...blockers.map(message=>`Complete or check: ${message}.`),
    ...(draft?.outstanding || []).map(explainSigningBlocker),
    ...(pendingCorrections.length ? [explainSigningBlocker('pending_corrections')]:[]),
    ...(unsentChanges ? ['Return to your unfinished corrections and submit them for review, or clear the proposed value and reason if no change is needed.']:[]),
    ...(!signingEnabled ? ['Online signing is currently disabled. Contact the enrolment team.']:[]),
  ])];
  const sectionFields=fieldsForStep(step,layout);
  const sectionChanges=sectionFields.filter(field=>ordinaryFields.has(pathOf(field)) && progress.correctionDrafts[pathOf(field)]);
  const correctionDefinition=layout.flatMap((_,index)=>fieldsForStep(index,layout)).find(field=>pathOf(field)===correctionField);
  const openCorrection=(path:string)=>{
    if(busy || revisionConflict || draft?.document || pendingCorrections.some(item=>item.field===path))return;
    setError('');setCorrectionField(path);
  };
  const focusField=(path?:string)=>{
    const container=path ? document.querySelector<HTMLElement>(`[data-field="${path}"]`) : document.getElementById('contract-section-confirmation');
    for(let parent=container?.parentElement;parent;parent=parent.parentElement) if(parent instanceof HTMLDetailsElement) parent.open=true;
    const target=container?.querySelector<HTMLElement>('input:not(:disabled),select:not(:disabled),textarea:not(:disabled),[tabindex]') || container;
    target?.focus({preventScroll:true});target?.scrollIntoView?.({block:'center',behavior:'smooth'});
  };
  const showValidation=(issues:string[],errors:Record<string,string>={})=>{
    setValidation(issues);setFieldErrors(errors);
    requestAnimationFrame(()=>focusField(Object.keys(errors)[0]));
  };
  const currentFieldErrors=()=>Object.fromEntries(sectionFields.filter(field=>
    !displayKinds.has(field.kind) && fieldApplies(layout[step].fields.find(item=>item.path===pathOf(field))!,answers) &&
    !(field.section==='line_manager' && answers.line_manager?.same_as_representative===true && ['first_name','surname','email','phone'].includes(field.key)) &&
    !(field.section==='functional_skills' && answers.functional_skills?.opt_in!==true && ['english','maths','preferences'].includes(field.key)))
    .map(field=>[pathOf(field),fieldError(field,valueOf(answers,field),requiresField(field,answers))]).filter(([,error])=>error)) as Record<string,string>;
  const invitationId = live ? window.location.pathname.split('/')[2] : previewEnabled ? 'preview-invitation' : '';

  const handleError = (cause: unknown) => {
    if (live && cause instanceof ContractAccessError && cause.code === 'session_expired') {
      showSessionEnded();
      return;
    }
    const problem = cause instanceof Error ? cause.message : 'Something went wrong. Please try again.';
    const fieldProblem=cause instanceof ContractAccessError && cause.code==='invalid' && problem.match(/^([a-z_]+\.[a-z_0-9]+):\s*(.+)$/);
    if (fieldProblem) {
      setFieldErrors(previous=>({...previous,[fieldProblem[1]]:fieldProblem[2]}));
      setError('Please check the highlighted information.');return;
    }
    setError(problem);
    if (cause instanceof ContractAccessError && cause.code === 'session_expired') {
      setMode('resume'); setNotice('Re-verify your email to resume. Unsaved changes remain on this device until this tab closes.');
    }
  };
  const openIssuedPdf = async () => {
    if (!draft?.document || !signingEnabled || revisionConflict) return;
    setBusy(true); setError('');
    try {
      const pdf = await (api as HttpContractApi).openIssuedPdf();
      if (pdf.sha256 !== draft.document.sha256 || pdf.issueId !== draft.document.issueId || pdf.termsVersion !== draft.document.termsVersion) { URL.revokeObjectURL(pdf.url); throw new Error(live ? 'The issued PDF changed. Reopen your invitation.' : 'The issued PDF changed. Re-verify your invitation.'); }
      // This is the same verified immutable issue. Opening it must not discard
      // the representative's mark or their existing explicit declarations.
      setPdfUrl(pdf.url);
    } catch (cause) { handleError(cause); } finally { setBusy(false); }
  };
  useEffect(() => {
    if (mode !== 'ready' || !draft?.signedDocument) return;
    let active = true;
    const expected = draft.signedDocument;
    setSignedStatus(draft.status || 'awaiting_provider_signature');
    (api as HttpContractApi).openSignedPdf().then(pdf => {
      if (!active) { URL.revokeObjectURL(pdf.url); return; }
      if (pdf.sha256 !== expected.sha256 || pdf.issueId !== expected.issueId || pdf.termsVersion !== expected.termsVersion) {
        URL.revokeObjectURL(pdf.url); setError('The signed document changed. Refresh the signed PDF.'); return;
      }
      setPdfUrl(pdf.url);
    }).catch(cause => {
      if (!active) return;
      if (live && cause instanceof ContractAccessError && cause.code === 'session_expired') showSessionEnded();
      else setError(cause instanceof Error ? cause.message : 'Could not open the signed PDF.');
    });
    return () => {active = false;};
  }, [api, draft?.signedDocument?.sha256, live, mode, showSessionEnded]);
  const refreshSignedPdf = async () => {
    if (busy) return;
    setBusy(true); setError('');
    try {
      const fresh = await api.loadDraft();
      draftRef.current = fresh; setDraft(fresh);
      if (!pdfUrl && fresh.signedDocument?.sha256 === draft?.signedDocument?.sha256) {
        const pdf = await (api as HttpContractApi).openSignedPdf();
        const expected = fresh.signedDocument;
        if (!expected || pdf.sha256 !== expected.sha256 || pdf.issueId !== expected.issueId || pdf.termsVersion !== expected.termsVersion) {
          URL.revokeObjectURL(pdf.url); throw new Error('The signed document changed. Refresh the signed PDF.');
        }
        setPdfUrl(pdf.url);
      }
    } catch(cause) {handleError(cause);} finally {setBusy(false);}
  };
  const confirmPdfReview = async () => {
    if (!draft?.document || !pdfUrl || !signingEnabled || revisionConflict) return;
    setBusy(true); setError('');
    try {
      await (api as HttpContractApi).reviewIssuedPdf(draft.document.issueId, draft.document.sha256);
      setReviewedPdf(true); setNotice('Review of this exact issued PDF recorded.');
    } catch (cause) { handleError(cause); } finally { setBusy(false); }
  };
  const signIssuedPdf = async (signature: string, signatureMethod: 'drawn' | 'uploaded' = 'drawn') => {
    if (!draft?.document || !signTerms || !signAuthority || !signingEnabled || revisionConflict || signingInFlight.current) return;
    signingInFlight.current = true; setBusy(true); setError('');
    try {
      const result = await (api as HttpContractApi).signIssuedPdf({ issueId: draft.document.issueId,
        sha256: draft.document.sha256, termsVersion: draft.document.termsVersion,
        signerName: String(answers.representative?.name || ''), signature, signatureMethod,
        acceptedTerms: true, authorityDeclared: true });
      if (result.draft) { draftRef.current = result.draft; setDraft(result.draft); }
      setPdfUrl(''); setSignedStatus(result.status); setNotice(live ? 'Your signature was recorded for this exact document.' : previewEnabled ? 'Fictional preview signature simulated in this browser only.' : '');
    } catch (cause) { handleError(cause); throw cause; } finally { signingInFlight.current = false; setBusy(false); }
  };
  const requestCode = async (resume: boolean) => {
    if (!previewEnabled) return;
    setBusy(true); setError('');
    try {
      if (resume) await api.requestResumeOtp(invitationId);
      else await api.requestOtp(invitationId, tokenRef.current || '');
      setMode(resume ? 'resume-code' : 'code'); setNotice('A verification code was sent in this local preview.');
    } catch (cause) {
      if (!resume && cause instanceof ContractAccessError
          && (cause.code === 'consumed' || (cause.code === 'revision_conflict'
            && cause.message.includes('invitation is invalid')))) {
        tokenRef.current = null; setMode('resume'); setError('');
        setNotice('This invitation link can no longer be used. Request a fresh email code to reopen your saved draft.');
      } else handleError(cause);
    } finally { setBusy(false); }
  };
  const verify = async () => {
    if (!previewEnabled) return;
    setBusy(true); setError('');
    try {
      if (mode === 'resume-code') await api.verifyResumeOtp(invitationId, code);
      else await api.verifyOtp(invitationId, tokenRef.current || '', code);
      tokenRef.current = null; setCode(''); applySavedDraft(await api.loadDraft(), true);
    } catch (cause) { handleError(cause); } finally { setBusy(false); }
  };
  const setValue = (field: FieldDefinition, value: string | number | boolean) => {
    if (draftRef.current?.document || revisionConflict) return;
    const path=pathOf(field);
    setFieldErrors(previous=>{const next={...previous};delete next[path];return next;});
    if (inlineCorrection(field,draftRef.current?.fields[path])) {
      const drafts={...progressRef.current.correctionDrafts};
      if (String(value)===String(answersRef.current[field.section]?.[field.key] ?? '')) delete drafts[path];
      else drafts[path]={proposed:String(value),reason:drafts[path]?.reason || Object.values(drafts).find(item=>item.reason)?.reason || ''};
      updateProgress({...progressRef.current,correctionDrafts:drafts},1000);
      setValidation([]);setNotice('');return;
    }
    const next = copy(answersRef.current);
    (next[field.section] ||= {})[field.key] = value;
    if (field.section === 'line_manager' && ['first_name', 'surname'].includes(field.key)) {
      next.line_manager.name = `${next.line_manager.first_name || ''} ${next.line_manager.surname || ''}`.trim();
    }
    answersRef.current = next; setAnswers(next); editSerial.current += 1;
    autoDelay.current = ['bool', 'date', 'select', 'radio'].includes(field.kind) || field.key === 'agreement_type' ? 0 : 1000;
    setSaveStatus('saving'); setValidation([]); setNotice('');
  };
  const updateProgress = (next: ContractProgress, delay = 0) => {
    if (draftRef.current?.document || revisionConflict) return;
    progressRef.current = next; setProgress(next); editSerial.current += 1;
    autoDelay.current = delay; setSaveStatus('saving');
  };
  const save = async (nextProgress?: ContractProgress, advanceFrom?: number): Promise<ContractDraft | null> => {
    if (autoTimer.current) clearTimeout(autoTimer.current);
    if (retryTimer.current) clearTimeout(retryTimer.current);
    if (saveInFlight.current && !await saveInFlight.current) return null;
    const current = draftRef.current;
    if (!current || revisionConflict) return null;
    if (current.document) return current;
    const patch = answerPatch(answersRef.current, current.answers, current.legal.formLayout || defaultFormLayout);
    const invalid = Object.fromEntries((current.legal.formLayout || defaultFormLayout).flatMap((_,index)=>fieldsForStep(index,current.legal.formLayout || defaultFormLayout))
      .filter(field=>Object.hasOwn(patch[field.section] || {},field.key))
      .map(field=>[pathOf(field),fieldError(field,patch[field.section][field.key])]).filter(([,error])=>error)) as Record<string,string>;
    if (Object.keys(invalid).length) {setFieldErrors(invalid);setSaveStatus('unable');return null;}
    const submittedProgress = nextProgress || progressRef.current;
    const progressChanged = JSON.stringify(submittedProgress) !== JSON.stringify(progressOf(current));
    if (!Object.keys(patch).length && !progressChanged) { setSaveStatus('saved'); return current; }
    const serial = editSerial.current;
    let retryable = false;
    const task = (async (): Promise<ContractDraft | null> => {
      setSaveStatus('saving');
      try {
        const saved = await api.saveDraft(patch, current.revision,
          progressChanged ? copy(submittedProgress) : undefined, advanceFrom);
        draftRef.current = saved; setDraft(saved); setError('');
        retryCount.current = 0;
        if (editSerial.current === serial) {
          answersRef.current = copy(saved.answers); progressRef.current = copy(progressOf(saved));
          setAnswers(answersRef.current); setProgress(progressRef.current); setSaveStatus('saved');
        } else setSaveStatus('saving');
        return saved;
      } catch (cause) {
        if (cause instanceof ContractAccessError && cause.code === 'revision_conflict') setRevisionConflict(true);
        retryable = !(cause instanceof ContractAccessError && ['invalid','revision_conflict', 'session_expired'].includes(cause.code));
        handleError(cause); setSaveStatus('unable'); return null;
      }
    })();
    saveInFlight.current = task;
    const result = await task;
    if (saveInFlight.current === task) saveInFlight.current = null;
    if (!result && retryable) {
      retryCount.current += 1;
      retryTimer.current = setTimeout(() => { void save(); }, Math.min(1000 * 2 ** retryCount.current, 30000));
    }
    return result;
  };
  useEffect(() => {
    if (mode !== 'ready' || !draft || draft.document || revisionConflict || busy || !dirty) return;
    autoTimer.current = setTimeout(() => { void save(); }, autoDelay.current);
    return () => { if (autoTimer.current) clearTimeout(autoTimer.current); };
  // The latest answer, progress and server revision determine the next save.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [answers, progress, draft, mode, revisionConflict, busy, dirty]);
  const confirmCurrent = async () => {
    if(busy || sectionChanges.length)return;
    const section = layout[step]?.key;
    if (section !== 'employer' && section !== 'learner' && section !== 'programme' && section !== 'agreement') return;
    setBusy(true);
    try { const saved=await save();if(!saved)return;
      const confirmed = await api.confirmSection(section, saved.revision);
      draftRef.current = confirmed; answersRef.current = copy(confirmed.answers);
      progressRef.current = copy(progressOf(confirmed)); setDraft(confirmed); setAnswers(answersRef.current);
      setProgress(progressRef.current); setSaveStatus('saved');
      setNotice(live ? 'Section information confirmed.' : previewEnabled ? 'Section information confirmed in local preview memory.' : ''); setValidation([]); }
    catch (cause) { handleError(cause); } finally { setBusy(false); }
  };
  const continueToNext = async () => {
    if (!draft || busy || navigationInFlight.current) return;
    const issues = validationForStep(step, answers, draft.sectionConfirmations, legalApproved, draft.legal.version, layout);
    const invalid=currentFieldErrors();
    if (sectionChanges.length) issues.unshift('Send your updated details for review before continuing.');
    if (issues.length || Object.keys(invalid).length) {showValidation(Object.keys(invalid).length ? ['Check the highlighted fields before continuing.'] : [...new Set(issues)],invalid);return;}
    navigationInFlight.current = true; setBusy(true);
    try {
    const next = Math.min(step + 1, reviewStep);
    const saved = await save({ ...progressRef.current, lastSection: next,
      maxReached: Math.max(progressRef.current.maxReached, next) }, step);
    if (saved) {
      const recheck=validationForStep(step,proposedAnswers(saved,answersRef.current,progressRef.current),saved.sectionConfirmations,legalApproved,saved.legal.version,layout);
      if(recheck.length) {showValidation(recheck);return;}
    }
    if (saved) { setStep(next); setMaxReached(progressRef.current.maxReached); setValidation([]); window.scrollTo({ top: 0, behavior: 'instant' }); }
    } finally {navigationInFlight.current = false; setBusy(false);}
  };
  const goToSection = async (target: number) => {
    if (!draftRef.current || draftRef.current.document || target === step || busy || navigationInFlight.current) return;
    navigationInFlight.current = true; setBusy(true);
    try {
    const saved = await save({ ...progressRef.current, lastSection: target,
      maxReached: Math.max(progressRef.current.maxReached, target) });
    if (saved) { setStep(target); setMaxReached(progressRef.current.maxReached);
      setValidation([]); window.scrollTo({ top: 0, behavior: 'instant' }); }
    } finally {navigationInFlight.current = false; setBusy(false);}
  };
  const saveExit = async () => {
    if(busy)return;
    setBusy(true);
    try {
    if (!await save()) {requestAnimationFrame(()=>{const invalid=document.querySelector<HTMLElement>('[aria-invalid="true"]');invalid?.focus();invalid?.scrollIntoView?.({block:'center'});});return;}
    try {
      if (live) await api.endSession?.();
      else api.expireSession?.();
    } catch (cause) { handleError(cause); return; }
    draftRef.current = null; answersRef.current = {}; progressRef.current = emptyProgress();
    setDraft(null); setAnswers({}); setProgress(progressRef.current); setMode('resume');
    setNotice(live ? 'Your draft was saved. Reopen the private invitation link from your email to continue.' : previewEnabled ? 'Saved in local preview memory. Re-verify to resume this draft.' : '');
    } finally {setBusy(false);}
  };
  const submitCorrection = async (proposed: string, reason: string) => {
    if (!correctionField) return;
    if (!await save()) return;
    try { await api.requestCorrection(correctionField, proposed, reason); const fresh = await api.loadDraft();
      draftRef.current = fresh; answersRef.current = copy(fresh.answers); progressRef.current = copy(progressOf(fresh));
      setDraft(fresh); setAnswers(answersRef.current); setProgress(progressRef.current);
      setCorrectionField(null); setSaveStatus('saved');
      setNotice(live ? 'Correction request sent for staff review.' : previewEnabled ? 'Correction request recorded in local preview memory. Approval is not simulated.' : ''); }
    catch (cause) { handleError(cause); }
  };
  const submitSectionChanges=async()=>{
    const invalid=currentFieldErrors();
    const changes=sectionChanges.map(field=>({field:pathOf(field),...progressRef.current.correctionDrafts[pathOf(field)]}));
    const reason=changes[0]?.reason.trim();
    if (Object.keys(invalid).length) {showValidation(Object.values(invalid),invalid);return;}
    if (!reason) {setValidation(['Tell us why these details need updating.']);document.getElementById('contract-change-reason')?.focus();return;}
    const current=await save();if (!current || !api.requestCorrections) return;
    setBusy(true);setError('');
    try {
      const fresh=await api.requestCorrections(changes.map(item=>({...item,reason})),current.revision);
      draftRef.current=fresh;answersRef.current=copy(fresh.answers);progressRef.current=copy(progressOf(fresh));
      setDraft(fresh);setAnswers(answersRef.current);setProgress(progressRef.current);setSaveStatus('saved');setValidation([]);setFieldErrors({});
      setNotice('Your changes have been sent for review. Your existing records are unchanged.');
    } catch (cause) {handleError(cause);} finally {setBusy(false);}
  };
  const reloadLatest = async () => {
    try {
      const saved = await api.loadDraft();
      draftRef.current = saved; answersRef.current = copy(saved.answers); progressRef.current = copy(progressOf(saved));
      setDraft(saved); setAnswers(answersRef.current); setProgress(progressRef.current);
      setStep(saved.document ? reviewIndexOf(saved) : Math.min(progressRef.current.lastSection, reviewIndexOf(saved)));
      setMaxReached(saved.document ? reviewIndexOf(saved) : Math.min(progressRef.current.maxReached, reviewIndexOf(saved)));
      setRevisionConflict(false); setSaveStatus('saved'); setError('');
    } catch (cause) { handleError(cause); }
  };

  useEffect(()=>{
    if(!live || !signingEnabled || !api.prepareForSigning || mode!=='ready' || !draft ||
        step!==reviewStep || draft.document || dirty || busy || revisionConflict || signingProblems.length)return;
    const key=`${draft.id}:${draft.revision}:${issuanceRetry}`;
    if(issueAttempt.current===key)return;
    issueAttempt.current=key;setPreparingDocument(true);setBusy(true);setIssuanceProblems([]);
    api.prepareForSigning(draft.revision).then(saved=>{
      if(!mounted.current)return;
      if(!saved.document || saved.status!=='awaiting_employer_signature')throw new Error('The agreement PDF was not prepared. Please try again or contact the enrolment team.');
      draftRef.current=saved;answersRef.current=copy(saved.answers);progressRef.current=copy(progressOf(saved));
      setDraft(saved);setAnswers(answersRef.current);setProgress(progressRef.current);setSaveStatus('saved');
      setNotice('Your agreement is ready. You may review the issued PDF before accepting and signing.');
    }).catch(cause=>{
      if(!mounted.current)return;
      if(cause instanceof ContractAccessError && cause.code==='session_expired'){handleError(cause);return;}
      if(cause instanceof ContractAccessError && cause.code==='revision_conflict' && !cause.blockers){
        setRevisionConflict(true);setError('Your agreement changed in another session. Load the latest saved draft before continuing.');
      }
      setIssuanceProblems(cause instanceof ContractAccessError && cause.blockers?.length ?
        cause.blockers.map(explainSigningBlocker):[explainIssuanceError(cause instanceof Error ? cause.message:'The agreement could not be prepared. Please try again.')]);
    }).finally(()=>{if(mounted.current){setPreparingDocument(false);setBusy(false);}});
  },[api,live,signingEnabled,mode,step,reviewStep,draft,dirty,busy,revisionConflict,issuanceRetry]);

  return <div className="contract-page">
    {previewEnabled ? <div className="contract-preview-banner"><ShieldCheck size={16} /> {fictionalSigning ? 'Fictional signing preview · no backend, email or account changes' : 'Local interactive preview · fictional data · no backend, email or signature'}</div>:null}
    <header className="contract-header contract-employer-header">
      <div className="contract-brand">
        <img src="/assets/kbc-logo.png" alt="Kent Business College" width={438} height={201} className="contract-brand-logo" />
        <span className="contract-brand-divider" aria-hidden="true" />
        <span>Contract of Service</span>
      </div>
    </header>
    {mode !== 'ready' ? <main className="contract-access-wrap">
      <div className="contract-access-intro"><h1>Review apprenticeship contract of service.</h1>
        <p>{live ? 'Your employee has provided their details for apprenticeship enrolment. Please review and sign the Contract of Service so we can move their application to the next stage.' : 'Your invitation is protected by a code sent to the designated employer representative. No contract details appear until the email address is verified.'}</p>
        <div className="contract-access-points"><span><ShieldCheck size={18} /> {live ? 'Private invitation' : 'Email verification'}</span><span><FilePenLine size={18} /> Save and return</span></div></div>
      <Panel className="contract-access-card" padding="lg">
        <div className="contract-access-icon"><Mail size={25} /></div>
        {live && mode === 'session-ended' ? <>
          <div role="alert">
            <h2>{draft ? 'Your session has ended' : 'Reopen your invitation'}</h2>
            <p>Open the same link from your invitation email to continue. Any changes you saved will still be there.</p>
          </div>
          <p>If you can’t find the email or the link still won’t open, ask the enrolment team for a new invitation.</p>
        </> : live ? <><h2>{mode === 'opening' ? 'Opening your agreement' : 'Invitation link required'}</h2>
          <p>{mode === 'opening' ? 'Checking your private link…' : 'Open the private link in your latest invitation email. If it still won’t open, ask the enrolment team for a new link.'}</p>
          {error ? <div className="contract-alert error" role="alert"><AlertCircle size={17} /> {error}</div> : null}
          {notice ? <div className="contract-alert info" role="status">{notice}</div> : null}
        </> : <>
        <h2>{mode === 'resume' || mode === 'resume-code' ? 'Resume your saved draft' : 'Verify your email'}</h2>
        <p>{mode === 'resume' || mode === 'resume-code' ? 'The original link is already used. Request a fresh code at the same designated email to continue.' : 'Request a one-time code to open this contract draft.'}</p>
        {error ? <div className="contract-alert error" role="alert"><AlertCircle size={17} /> {error}</div> : null}
        {notice ? <div className="contract-alert info" role="status">{notice}</div> : null}
        {mode === 'access' || mode === 'resume' ? <button className="contract-button-primary contract-full" disabled={busy} onClick={() => requestCode(mode === 'resume')}>{busy ? 'Please wait…' : 'Send verification code'} <ArrowRight size={17} /></button>
          : <><label className="contract-code-label" htmlFor="contract-code">Six-digit verification code</label><input id="contract-code" className="contract-code-input" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code} onChange={event => setCode(event.target.value.replace(/\D/g, ''))} />
            <button className="contract-button-primary contract-full" disabled={busy || code.length !== 6} onClick={verify}>{busy ? 'Checking…' : 'Verify and open draft'} <ArrowRight size={17} /></button>
            <button className="contract-link-button" onClick={() => requestCode(mode === 'resume-code')}>Send another code</button></>}
        {previewEnabled ? <div className="contract-preview-code">Preview code: <strong>123456</strong>. No email is sent.</div> : null}
        </>}
      </Panel>
    </main> : <main className="contract-main">
      <div className="contract-heading"><div><h1>Contract of Service</h1><p>{draft?.document ? 'Review your agreement before signing.' : 'Check your details and complete the agreement. Your changes save automatically.'}</p></div>
        <div className="contract-heading-controls">
          {!draft?.document ? <div className="contract-save-status" role="status" aria-live="polite">{saveStatus === 'unable' ? 'Unable to save' : dirty || saveStatus === 'saving' ? 'Saving' : 'All changes saved'}
            {saveStatus === 'unable' && !revisionConflict ? <button type="button" className="contract-link-button" onClick={() => void save()}>Retry save</button> : null}</div> : null}
          {previewEnabled ? <button type="button" className="contract-link-button" onClick={() => { api.expireSession?.(); setDraft(null); setAnswers({}); setMode('resume'); setNotice('Your saved answers remain available after email re-verification.'); }}>Simulate session expiry</button> : null}</div></div>
      <div className="contract-layout"><nav className="contract-sidebar" aria-label="Contract sections"><p className="contract-sidebar-title">YOUR PROGRESS</p>
        <ol>{[...layout.map(section => ({ key: section.key, short: layout[0]?.key === 'agreement' ? section.title : steps[sectionKeys.indexOf(section.key as typeof sectionKeys[number])]?.short || section.title })), { key: 'review', short: 'Review & Sign' }].map((item, index) => <li key={item.key}><button type="button" className={step === index ? 'active' : ''} aria-current={step===index ? 'step' : undefined} aria-label={item.short} disabled={busy || index > maxReached || Boolean(draft?.document && index !== reviewStep) || revisionConflict} onClick={() => void goToSection(index)}><span className="contract-step-number">{index < maxReached && index < reviewStep && draft && validationForStep(index, answers, draft.sectionConfirmations, legalApproved, draft.legal.version, layout).length === 0 ? <Check size={15} /> : String(index + 1).padStart(2, '0')}</span><span>{item.short}</span></button></li>)}</ol>
        <div className="contract-sidebar-help"><LockKeyhole size={17} /><div><strong>Private draft</strong><span>{live ? 'Keep your invitation link private. It grants access to this agreement.' : 'Only the verified representative can view this invitation.'}</span></div></div>
      </nav><div className="contract-content">
        <Panel className="contract-section-panel" padding="lg"><div className="contract-section-heading"><div><span className="contract-step-overline">SECTION {String(step + 1).padStart(2, '0')} OF {String(reviewStep + 1).padStart(2, '0')}</span><h2>{step < reviewStep ? layout[step]?.title : steps[5].title}</h2><p>{step === reviewStep && draft?.document ? 'Review and sign the exact issued Contract of Service PDF.' : step < reviewStep ? layout[step]?.description : steps[5].description}</p></div><span className="contract-section-icon"><FilePenLine size={21} /></span></div>
          {notice ? <div className="contract-alert info" role="status"><CheckCircle2 size={17} /> {notice}</div> : null}
          {error ? <div className="contract-alert error" role="alert"><AlertCircle size={17} /> {error}
            {revisionConflict ? <button type="button" onClick={() => void reloadLatest()}>Discard local changes and load latest draft</button> : null}</div> : null}
          {validation.length ? <div className="contract-alert error" role="alert"><AlertCircle size={17} /><div><strong>Complete this section before continuing:</strong><ul>{validation.map(item => <li key={item}>{item}</li>)}</ul></div></div> : null}
          {step < reviewStep ? <>
            {sectionKey === 'agreement' && draft?.legal.provider?.length ? <div className="contract-provider-details"><h3>Training Provider</h3><dl>{draft.legal.provider.map(item => <div key={item.label}><dt>{item.label}</dt><dd>{item.value}</dd></div>)}</dl></div> : null}
            {draft?.conflicts.some(conflict => fieldsForStep(step, layout).some(field => conflict.field.startsWith(`${field.section}.`)))
              ? <div className="contract-alert warning"><AlertCircle size={18} /><div><strong>Existing records need review</strong><p>Some saved details disagree. Request a correction or ask staff to review the discrepancy.</p></div></div> : null}
            {semanticStep === 3 && draft?.existingManager ? <div className="contract-note"><FilePenLine size={17} /><span>An existing Line Manager is on record. Confirm their details or enter a replacement. Any manager change requires staff review before submission.</span></div> : null}
            {semanticStep === 4 && draft?.legal.status !== 'approved' ? <div className="contract-alert warning"><AlertCircle size={18} /><div><strong>Terms unavailable for acceptance</strong><p>Your enrolment team needs to prepare the approved agreement terms before you can accept or sign them.</p></div></div> : null}
            {semanticStep === 4 && draft?.legal.sections.length ? <div className="contract-terms"><div className="contract-terms-head"><strong>Terms and Conditions</strong><span>Agreement terms{draft.legal.status !== 'approved' ? ' · not yet available' : previewEnabled ? ' · fictional UI preview only' : ''}</span></div><p className="contract-terms-intro">{draft.legal.status === 'approved' ? 'Read and accept each applicable part before accepting the complete Terms.' : 'These terms cannot be accepted until the agreement is ready.'} Expand each part to view its text.</p>{draft.legal.sections.map(section => {
              const field = fieldsForStep(declarationsStep, layout).find(item => item.key === `terms_part_${section.number}_accepted`);
              return <details key={section.number} className="contract-terms-part"><summary>{section.heading}</summary><VerbatimLegalText text={section.body} className="contract-terms-body" />{field ? <div data-field={pathOf(field)}><label className="contract-part-acceptance"><input type="checkbox" id={`field-${pathOf(field)}`} name={pathOf(field)} checked={valueOf(answers, field) === true} aria-invalid={fieldErrors[pathOf(field)] ? true : undefined} aria-describedby={fieldErrors[pathOf(field)] ? `error-${pathOf(field)}` : undefined} disabled={!legalApproved || revisionConflict || Boolean(draft.document)} onChange={event => setValue(field, event.target.checked)} /> I have read and accept Part {section.number} of this Terms version.</label>{fieldErrors[pathOf(field)] ? <p className="contract-field-error" id={`error-${pathOf(field)}`}>{fieldErrors[pathOf(field)]}</p>:null}</div> : draft.legal.acceptanceStatement ? <div className="contract-part-acceptance">{draft.legal.acceptanceStatement}</div> : null}</details>;
            })}</div> : null}
            {semanticStep === 3 ? <div className="contract-subheading">Line Manager nomination</div> : null}
            {semanticStep === 4 ? <div className="contract-declarations">
              {draft?.legal.privacyStatement ? <section className="contract-declaration-block"><h3>Privacy information</h3><p className="contract-declaration-wording">{draft.legal.privacyStatement}</p></section> : null}
              {(['authority', 'employer', 'terms'] as const).map(key => {
                const field = fieldsForStep(declarationsStep, layout).find(item => key === 'authority' ? item.section === 'representative' && item.key === 'authority_declared' : item.section === 'declarations' && item.key === (key === 'terms' ? 'terms_accepted' : 'employer'));
                if (!field) return null;
                const text = draft?.legal.declarations?.find(item => item.key === key)?.text;
                return <section key={key} className="contract-declaration-block"><h3>{key === 'authority' ? 'Authorised signatory declaration' : key === 'employer' ? 'Employer declaration' : 'Terms acceptance'}</h3>
                  {text && key !== 'terms' ? <p className="contract-declaration-wording">{text}</p> : !text ? <p className="contract-declaration-unavailable">Approved declaration wording is unavailable.</p> : null}
                  <ContractField field={field} value={valueOf(answers, field)} source={draft?.fields[pathOf(field)]}
                    onChange={value => setValue(field, value)} onCorrection={() => openCorrection(pathOf(field))} correctionPending={pendingCorrections.some(item=>item.field===pathOf(field))} legalApproved={legalApproved} error={fieldErrors[pathOf(field)]} levyOptions={draft?.fieldRules?.levyStatuses} editingDisabled={busy || revisionConflict || Boolean(draft.document) || pendingCorrections.some(item=>item.field===pathOf(field))}
                    labelOverride={key === 'authority' ? 'I make the authorised signatory declaration above' : key === 'employer' ? 'I confirm the employer declaration above' : text || 'I accept the Terms and Conditions'} />
                </section>;
              })}
              {fieldsForStep(declarationsStep, layout).filter(field => field.key === 'accuracy').map(field => <ContractField key={pathOf(field)} field={field} value={valueOf(answers, field)} onChange={value => setValue(field, value)} onCorrection={() => {}} legalApproved={legalApproved} error={fieldErrors[pathOf(field)]} levyOptions={draft?.fieldRules?.levyStatuses} editingDisabled={busy || revisionConflict || Boolean(draft.document) || pendingCorrections.some(item=>item.field===pathOf(field))} />)}
              {(['marketing', 'logo'] as const).map(key => draft?.legal.declarations?.some(item => item.key === key) ? <section className="contract-declaration-block contract-optional-permissions" key={key}><h3>{key === 'marketing' ? 'Optional marketing communications' : 'Optional company logo use'}</h3><p>This choice is separate from the contract declarations and is unchecked by default.</p>{fieldsForStep(declarationsStep, layout).filter(field => field.key === (key === 'marketing' ? 'marketing_consent' : 'logo_consent')).map(field => <ContractField key={pathOf(field)} field={field} value={valueOf(answers, field)} onChange={value => setValue(field, value)} onCorrection={() => {}} legalApproved={legalApproved} error={fieldErrors[pathOf(field)]} levyOptions={draft?.fieldRules?.levyStatuses} editingDisabled={busy || revisionConflict || Boolean(draft.document) || pendingCorrections.some(item=>item.field===pathOf(field))} labelOverride={draft.legal.declarations?.find(item => item.key === key)?.text} />)}</section> : null)}
              {fieldsForStep(step, layout).filter(field => field.section === 'custom' && fieldApplies(layout[step].fields.find(item => item.path === pathOf(field))!, answers)).map(field => <ContractField key={pathOf(field)} field={field} value={valueOf(answers, field)} onChange={value => setValue(field, value)} onCorrection={() => {}} legalApproved={legalApproved} error={fieldErrors[pathOf(field)]} levyOptions={draft?.fieldRules?.levyStatuses} editingDisabled={busy || revisionConflict || Boolean(draft.document) || pendingCorrections.some(item=>item.field===pathOf(field))} />)}
            </div> : <div className="contract-field-grid">{fieldsForStep(step, layout).filter(field => {
              const configured = layout[step].fields.find(item => item.path === pathOf(field));
              if (!configured || !fieldApplies(configured, answers)) return false;
              if (pathOf(field) === 'programme.level' && levelInProgrammeTitle(answers.programme?.title, answers.programme?.level)) return false;
              if (sectionKey === 'agreement' && field.section === 'organisation' && addressKeys.has(field.key)) return false;
              if (semanticStep === 3 && answers.line_manager?.same_as_representative === true && field.section === 'line_manager' && ['first_name', 'surname', 'name', 'email', 'phone', 'change_reviewed'].includes(field.key)) return false;
              if (semanticStep === 3 && answers.functional_skills?.opt_in !== true && field.section === 'functional_skills' && ['english', 'maths', 'preferences'].includes(field.key)) return false;
              return true;
            }).map(field => <Fragment key={pathOf(field)}>
              {sectionKey === 'agreement' && pathOf(field) === 'organisation.name' ? <h3 className="contract-form-group-heading">Employer / Organisation</h3> : null}
              {sectionKey === 'agreement' && pathOf(field) === 'representative.name' ? <h3 className="contract-form-group-heading">Employer Representative</h3> : null}
              {sectionKey === 'agreement' && pathOf(field) === 'learner.name' ? <h3 className="contract-form-group-heading">Apprentice</h3> : null}
              {sectionKey === 'agreement' && pathOf(field) === 'organisation.agreement_type' ? <h3 className="contract-form-group-heading">Agreement details</h3> : null}
              <ContractField field={field} value={valueOf(answers, field)} source={draft?.fields[pathOf(field)]}
                onChange={value => setValue(field, value)} onCorrection={() => openCorrection(pathOf(field))} correctionPending={pendingCorrections.some(item=>item.field===pathOf(field))} legalApproved={legalApproved} error={fieldErrors[pathOf(field)]} levyOptions={draft?.fieldRules?.levyStatuses} editingDisabled={busy || revisionConflict || Boolean(draft.document) || pendingCorrections.some(item=>item.field===pathOf(field))} />
              {sectionKey === 'programme' && pathOf(field) === 'programme.title' ? <p className="contract-programme-qualification">The displayed content, duration and price are indicative. Initial Assessment and Recognition of Prior Learning may change them before the individual Training Plan is agreed.</p> : null}
              {sectionKey === 'agreement' && pathOf(field) === 'organisation.name' ? <div className="contract-address-block"><h4>Registered address</h4><div className="contract-address-fields">{fieldsForStep(step, layout).filter(item => item.section === 'organisation' && addressKeys.has(item.key) && fieldApplies(layout[step].fields.find(configured => configured.path === pathOf(item))!, answers)).map(item => <ContractField key={pathOf(item)} field={item} value={valueOf(answers, item)} source={draft?.fields[pathOf(item)]}
                onChange={value => setValue(item, value)} onCorrection={() => openCorrection(pathOf(item))} correctionPending={pendingCorrections.some(correction=>correction.field===pathOf(item))} legalApproved={legalApproved} error={fieldErrors[pathOf(item)]} levyOptions={draft?.fieldRules?.levyStatuses} editingDisabled={busy || revisionConflict || Boolean(draft.document) || pendingCorrections.some(correction=>correction.field===pathOf(item))} />)}</div></div> : null}
            </Fragment>)}</div>}
            {sectionChanges.length ? <section className="contract-change-review" aria-label="Updated details"><h3>Your updated details</h3><p>Send these changes together for the enrolment team to review. Existing records remain protected.</p><ul>{sectionChanges.map(field=><li key={pathOf(field)}><strong>{field.label || labels[pathOf(field)]}</strong><span>{displayValue(draft?.answers[field.section]?.[field.key])} → {displayValue(valueOf(answers,field))}</span></li>)}</ul><label htmlFor="contract-change-reason">Why do these details need updating?</label><textarea id="contract-change-reason" rows={2} maxLength={2000} value={progress.correctionDrafts[pathOf(sectionChanges[0])]?.reason || ''} onChange={event=>{const drafts={...progressRef.current.correctionDrafts};for(const field of sectionChanges) drafts[pathOf(field)]={...drafts[pathOf(field)],reason:event.target.value};updateProgress({...progressRef.current,correctionDrafts:drafts},1000);}}/><button type="button" className="contract-button-secondary" disabled={busy || revisionConflict} onClick={()=>void submitSectionChanges()}>Send changes for review</button></section>:null}
            {(['employer', 'learner', 'programme', 'agreement'].includes(sectionKey)) ? <label id="contract-section-confirmation" className="contract-section-confirmation"><input type="checkbox" checked={!sectionChanges.length && Boolean(draft?.sectionConfirmations[layout[step]?.key])}
              disabled={busy || revisionConflict || Boolean(draft?.document) || !!sectionChanges.length || Boolean(draft?.sectionConfirmations[layout[step]?.key])}
              onChange={() => confirmCurrent()} /><span>I confirm the displayed {sectionKey === 'agreement' ? 'party and agreement' : sectionKey === 'programme' ? 'programme and module' : sectionKey === 'employer' ? 'employer and organisation' : 'learner'} information is correct.</span></label> : null}
            {pendingCorrections.length ? <details className="contract-corrections"><summary>Changes awaiting review ({pendingCorrections.length})</summary><p>You can complete the other sections. The enrolment team must review these changes before the agreement can be signed.</p>{pendingCorrections.map(item => <div key={item.id}><strong>{labels[item.field] || item.field}</strong><span>{displayValue(item.original)} → {item.proposed}</span><small>{item.reason}</small></div>)}</details> : null}
          </> : <>
            <div className="contract-review-banner"><CheckCircle2 size={20} /><div><strong>{draft?.signedDocument ? 'Your signed agreement' : draft?.document ? 'Review the issued contract' : 'Review your draft'}</strong><span>{draft?.document ? 'The details and legal text are frozen in the PDF below.' : 'Check the details below. Your PDF is prepared automatically once the agreement is complete.'}</span></div></div>
            {layout.map((section, index) => <div className="contract-review-group" key={section.key}><div><h3>{section.title}</h3>{!draft?.document ? <button type="button" disabled={busy || revisionConflict} onClick={() => void goToSection(index)}>Edit</button> : null}</div><dl>{fieldsForStep(index, layout).filter(field => !displayKinds.has(field.kind) && fieldApplies(section.fields.find(item => item.path === pathOf(field))!, answers) && field.key !== 'change_reviewed' && !(field.key === 'level' && field.section === 'programme' && levelInProgrammeTitle(answers.programme?.title, answers.programme?.level)) && !(section.key === 'manager' && answers.line_manager?.same_as_representative === true && field.section === 'line_manager' && ['first_name', 'surname', 'name', 'email', 'phone'].includes(field.key))).map(field => <div key={pathOf(field)}><dt>{field.label || labels[pathOf(field)]}</dt><dd>{pathOf(field) === 'programme.schedule' ? ((valueOf(answers, field) as { modules?: { title?: string; weeks?: number }[] } | undefined)?.modules || []).map(module => `${module.title || 'Untitled module'}${module.weeks ? ` (${module.weeks} weeks)` : ''}`).join(', ') || 'Assigned modules unavailable' : reviewValue(field,valueOf(answers, field))}{!draft?.document ? <span className="contract-review-field-actions"><FieldCorrectionAction field={field} source={draft?.fields[pathOf(field)]} pending={pendingCorrections.some(item=>item.field===pathOf(field))} disabled={busy || revisionConflict} onClick={()=>openCorrection(pathOf(field))}/></span>:null}</dd></div>)}</dl></div>)}
            {signedStatus ? <section className="contract-signature-placeholder">
              <div className="contract-alert info" role="status"><CheckCircle2 size={18} />{draft.signedDocument?.kind === 'completed_signed_pdf' ? 'Agreement signed by the employer and KBC.' : 'Employer signature recorded. KBC countersignature is pending.'}</div>
              {draft.signedDocument ? <><a className="contract-button-primary" href={pdfUrl || undefined} aria-disabled={!pdfUrl} target="_blank" rel="noreferrer">Open signed PDF</a><button type="button" className="contract-button-secondary" disabled={busy} onClick={() => void refreshSignedPdf()}>Refresh document</button>
                {pdfUrl ? <><p><a href={pdfUrl} download="signed-contract-of-services.pdf">Download signed PDF</a></p><iframe title="Signed Contract of Service PDF" src={pdfUrl} className="contract-issued-pdf" /></> : <p role="status">Loading your signed agreement…</p>}</> : null}
              </section>
              : signingEnabled && draft?.document && draft.status === 'awaiting_employer_signature' ? <div className="contract-signature-placeholder">
                <h3>Review your agreement</h3>
                <p>You may open the issued PDF whenever you choose. By signing, you accept the terms of this issued agreement. Confirm both declarations and provide your signature to submit.</p>
                <button type="button" className="contract-button-secondary" disabled={busy || revisionConflict} onClick={() => void openIssuedPdf()}>Review issued PDF</button>
                {pdfUrl ? <><p><a href={pdfUrl} target="_blank" rel="noreferrer">Open PDF in a new tab</a></p><iframe title="Exact issued Contract of Service PDF" src={pdfUrl} className="contract-issued-pdf" />

                  <label className="contract-section-confirmation"><input type="checkbox" checked={reviewedPdf} disabled={reviewedPdf || busy || revisionConflict} onChange={() => void confirmPdfReview()} /><span>I have reviewed this exact issued PDF.</span></label></> : null}
                <label className="contract-section-confirmation"><input type="checkbox" checked={signTerms} disabled={busy || revisionConflict} onChange={event => setSignTerms(event.target.checked)} /><span>I accept the Terms and Conditions in the issued PDF.</span></label>
                <label className="contract-section-confirmation"><input type="checkbox" checked={signAuthority} disabled={busy || revisionConflict} onChange={event => setSignAuthority(event.target.checked)} /><span>I confirm that I am authorised to sign for the employer.</span></label>
                <ExternalSignaturePad key={draft.document.issueId} signatoryName={String(answers.representative?.name || '')}
                  disabled={revisionConflict} submissionDisabled={!signTerms || !signAuthority || busy}
                  submissionRequirements={[
                    ...(!signTerms ? ['Accept the Terms and Conditions.'] : []),
                    ...(!signAuthority ? ['Confirm that you are authorised to sign for the employer.'] : []),
                  ]}
                  onCommit={signIssuedPdf} />
              </div> : <div className="contract-signature-placeholder"><div className="contract-signature-line">Employer representative signature</div>{preparingDocument ? <p role="status" aria-live="polite">Preparing your agreement PDF…</p> : signingProblems.length || issuanceProblems.length ? <div role="alert"><p>Before you can sign:</p><ul>{[...new Set([...signingProblems,...issuanceProblems])].map(message=><li key={message}>{message}</li>)}</ul></div> : <p>{live ? 'Your agreement PDF will be prepared securely before signing.' : 'Signing is unavailable in this local preview. No document will be issued.'}</p>}
                {live && api.prepareForSigning && !signingProblems.length && issuanceProblems.length && !revisionConflict ? <button type="button" className="contract-button-secondary" disabled={busy} onClick={()=>setIssuanceRetry(value=>value+1)}>Try preparing PDF again</button>:null}
                <button type="button" disabled className="contract-button-primary">Sign and submit — unavailable</button><button type="button" disabled className="contract-button-secondary">Preview final PDF — unavailable</button></div>}
          </>}
          <div className="contract-actions"><button type="button" className="contract-button-secondary" disabled={step === 0 || busy || Boolean(draft?.document) || revisionConflict} onClick={() => void goToSection(step - 1)}><ArrowLeft size={17} /> Previous</button>
            <div>{!signedStatus ? <button type="button" className="contract-button-secondary" disabled={busy || revisionConflict} onClick={saveExit}><Save size={16} /> Save & Exit</button> : null}
              {step < reviewStep ? <button type="button" className="contract-button-primary" disabled={busy || revisionConflict} onClick={continueToNext}>{busy ? 'Saving…' : 'Continue'} <ArrowRight size={17} /></button> : null}</div></div>
          {semanticStep === 4 && !legalApproved ? <div className="contract-secondary-actions"><button type="button" className="contract-link-button" disabled={revisionConflict} onClick={() => void goToSection(reviewStep)}>Review draft without signing</button></div> : null}
        </Panel>
        <p className="contract-footnote">{fictionalSigning ? 'Fictional preview only. Signatures are simulated in this browser and no account or contract is submitted.' : live ? signingEnabled ? 'Your answers are saved securely. Signing is available only after an approved contract is issued.' : 'Signing is unavailable until an approved contract is issued.' : previewEnabled ? "Preview only. Your changes are held in this browser tab's memory and do not reach a database or employer." : ''}</p>
      </div></div>
    </main>}
    {correctionField && draft && correctionDefinition ? <CorrectionDialog fieldName={correctionDefinition.label || labels[correctionField]}
      original={reviewValue(correctionDefinition,valueOf(draft.answers,correctionDefinition))} error={error}
      value={progress.correctionDrafts[correctionField] || { proposed: '', reason: '' }}
      onChange={value => updateProgress({ ...progressRef.current,
        correctionDrafts: { ...progressRef.current.correctionDrafts, [correctionField]: value } }, 1000)}
      onClose={() => setCorrectionField(null)} onSubmit={submitCorrection} /> : null}
  </div>;
}

export default function ContractInvitationPage() {
  return <ContractFormPage live scenario="employer" createApi={() => new HttpContractApi()} />;
}
