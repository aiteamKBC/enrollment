import { Fragment, useEffect, useMemo, useRef, useState } from 'react';
import { AlertCircle, ArrowLeft, ArrowRight, Check, CheckCircle2, Clock3, FilePenLine, LockKeyhole, Mail, Save, ShieldCheck } from 'lucide-react';
import { Panel } from '@/components/ui/Panel';
import { ExternalSignaturePad } from './ExternalSignaturePad';
import { HttpContractApi } from './httpClient';
import { contractSigningUiEnabled } from './featureFlags';
import { VerbatimLegalText } from './VerbatimLegalText';
import { displayValue, fieldsForStep, isReadOnlyField, labels, levelInProgrammeTitle, pathOf, programmeDisplayValue, steps, validationForStep, valueOf } from './fields';
import { ContractAccessError } from './types';
import { defaultFormLayout, displayKinds, fieldApplies, sectionKeys, visibleSections } from './formLayout';
import type { FormSection } from './formLayout';
import type { ContractAnswers, ContractApi, ContractDraft, ContractProgress, FieldDefinition, FieldSource } from './types';
import './contract.css';

type Mode = 'access' | 'code' | 'resume' | 'resume-code' | 'ready';
const copy = <T,>(value: T): T => structuredClone(value);
const emptyProgress = (): ContractProgress => ({ lastSection: 0, maxReached: 0, correctionDrafts: {} });
const progressOf = (draft: ContractDraft): ContractProgress => draft.progress || emptyProgress();
const reviewIndexOf = (draft: ContractDraft) => visibleSections(draft.legal.formLayout || defaultFormLayout).length;
const addressKeys = new Set(['address_1', 'address_2', 'city', 'county', 'postcode']);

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

function ContractField({ field, value, source, onChange, onCorrection, legalApproved, labelOverride, editingDisabled }: {
  field: FieldDefinition;
  value: unknown;
  source?: FieldSource;
  onChange: (value: string | number | boolean) => void;
  onCorrection: () => void;
  legalApproved: boolean;
  labelOverride?: string;
  editingDisabled?: boolean;
}) {
  const path = pathOf(field);
  const label = labelOverride || field.label || labels[path] || path;
  if (field.kind === 'headline') return <h3 className="contract-subheading">{label}</h3>;
  if (field.kind === 'description') return <p className="contract-field-hint">{label}{field.description ? ` ${field.description}` : ''}</p>;
  if (field.kind === 'divider') return <hr className="contract-form-divider" />;
  const locked = isReadOnlyField(field, source);
  const masterSource = Boolean(source && ['representative', 'organisation', 'learner', 'programme'].includes(field.section));
  const tag = source ? 'Prefilled' : field.mode === 'system' ? 'From system' : 'To complete';
  if (path === 'funding.option') {
    return <fieldset className="contract-funding-options" data-field={path} disabled={editingDisabled}>
      <legend>{label}{field.required ? ' *' : ''}</legend>
      {field.options?.map(option => <label className={`contract-funding-card ${value === option.value ? 'selected' : ''}`} key={option.value}>
        <input type="radio" name="contract-funding-option" value={option.value} checked={value === option.value}
          onChange={() => onChange(option.value)} />
        <span><strong>{option.label}</strong><small>{option.description}</small></span>
      </label>)}
    </fieldset>;
  }
  if (path === 'programme.schedule') {
    const schedule = value && typeof value === 'object' ? value as { modules?: { title?: string; description?: string; weeks?: number }[] } : {};
    return <div className="contract-field contract-module-block" data-field={path}><h3>{label}</h3>
      {Array.isArray(schedule.modules) && schedule.modules.length ? <div className="contract-module-table-wrap"><table className="contract-module-table"><thead><tr><th scope="col">Module</th><th scope="col">Description</th><th scope="col">Duration</th></tr></thead><tbody>{schedule.modules.map((module, index) =>
        <tr key={`${module.title}-${index}`}><th scope="row">{module.title || 'Module details unavailable'}</th><td>{module.description || 'Description not available'}</td><td>{module.weeks ? `${module.weeks} weeks` : 'Not available'}</td></tr>)}</tbody></table></div>
        : <p className="contract-field-hint">Assigned modules need staff review before this agreement can be issued.</p>}</div>;
  }
  if (path === 'functional_skills.opt_in') return <fieldset className="contract-funding-options" data-field={path} disabled={editingDisabled}>
    <legend>{label} *</legend><p className="contract-field-hint">{field.description}</p>
    {([{ choice: true, title: 'Yes', detail: 'Additional fully funded English and/or Maths, with two extra hours of classes per week, subject to funding rules.' },
       { choice: false, title: 'No', detail: 'I do not wish to opt in for Functional Skills for this learner.' }] as const).map(option =>
      <label className={`contract-funding-card ${value === option.choice ? 'selected' : ''}`} key={option.title}><input type="radio" name="functional-skills-opt-in" checked={value === option.choice} onChange={() => onChange(option.choice)} /><span><strong>{option.title}</strong><small>{option.detail}</small></span></label>)}</fieldset>;
  if (field.kind === 'bool') {
    return <div className="contract-check-row" data-field={path}>
      <label className="contract-check">
        <input type="checkbox" name={path} checked={value === true} disabled={editingDisabled || locked || (!legalApproved && ['declarations.employer', 'declarations.terms_accepted', 'declarations.logo_consent', 'representative.authority_declared'].includes(path))}
          onChange={event => onChange(event.target.checked)} />
        <span>{label}{field.required ? <em aria-label="required"> *</em> : null}</span>
      </label>
      {source ? <span className="contract-field-hint">{locked ? <LockKeyhole size={13} aria-label="Read only" /> : null}{tag}</span> : null}
    </div>;
  }
  if (field.kind === 'radio') return <fieldset className="contract-funding-options" data-field={path} disabled={editingDisabled}>
    <legend>{label}{field.required ? ' *' : ''}</legend>{field.options?.map(option => <label className="contract-funding-card" key={option.value}>
      <input type="radio" name={path} value={option.value} checked={value === option.value} onChange={() => onChange(option.value)} />
      <span><strong>{option.label}</strong>{option.description ? <small>{option.description}</small> : null}</span></label>)}</fieldset>;
  return <div className="contract-field" data-field={path}>
    <div className="contract-field-top"><label htmlFor={`field-${path}`}>{label}{field.required ? <em aria-label="required"> *</em> : null}</label>
      <span className="contract-tag">{locked ? <LockKeyhole size={13} aria-label="Read only" /> : null}{tag}</span></div>
    {field.description ? <p className="contract-field-hint">{field.description}</p> : null}
    {locked || field.kind === 'object' ? <div id={`field-${path}`} className="contract-readonly">{field.section === 'programme' ? programmeDisplayValue(path, value) : displayValue(value)}</div>
      : field.kind === 'select' ? <select id={`field-${path}`} name={path} autoComplete="off" disabled={editingDisabled} value={String(value || '')} onChange={event => onChange(event.target.value)}><option value="">Select an option</option>{field.options?.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}</select>
      : field.key === 'agreement_type' ? <select id={`field-${path}`} name={path} autoComplete="off" disabled={editingDisabled} value={String(value || '')} onChange={event => onChange(event.target.value)}>
          <option value="">Select agreement type</option>{(field.options?.length ? field.options : [{ value: 'fixed', label: 'Fixed programme' }, { value: 'multiple', label: 'Multiple programmes — staff review required' }]).map(option => <option key={option.value} value={option.value} disabled={option.value === 'multiple'}>{option.label}</option>)}
        </select>
      : <input id={`field-${path}`} name={path} autoComplete="off" disabled={editingDisabled} type={field.kind === 'email' ? 'email' : field.kind === 'phone' ? 'tel' : field.kind === 'integer' ? 'number' : field.kind === 'date' ? 'date' : 'text'}
          min={path === 'organisation.size' ? 1 : field.kind === 'integer' ? 0 : undefined} step={field.kind === 'integer' ? 1 : undefined} value={value === null || value === undefined ? '' : String(value)}
          onChange={event => onChange(field.kind === 'integer' ? event.target.value === '' ? '' : Number(event.target.value) : event.target.value)} />}
    {masterSource ? <p className="contract-field-hint">From existing records. Review the details shown.</p> : null}
    {masterSource && field.mode !== 'system' ? <button type="button" className="contract-link-button" disabled={editingDisabled} onClick={onCorrection}>Request a correction</button> : null}
  </div>;
}

function CorrectionDialog({ field, original, value, onChange, onClose, onSubmit }: {
  field: string; original: unknown; value: { proposed: string; reason: string };
  onChange: (value: { proposed: string; reason: string }) => void;
  onClose: () => void; onSubmit: (proposed: string, reason: string) => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  return <div className="contract-modal-backdrop" role="presentation">
    <div className="contract-modal" role="dialog" aria-modal="true" aria-labelledby="correction-title">
      <div className="contract-modal-heading"><h2 id="correction-title">Request a correction</h2><button type="button" onClick={onClose} aria-label="Close correction dialog">×</button></div>
      <p>Staff review correction requests. The existing master record stays unchanged until a controlled update is completed.</p>
      <div className="contract-correction-original"><span>Current value</span><strong>{displayValue(original)}</strong></div>
      <label className="contract-modal-field">Proposed value<input value={value.proposed} onChange={event => onChange({ ...value, proposed: event.target.value })} /></label>
      <label className="contract-modal-field">Reason for change<textarea value={value.reason} rows={3} onChange={event => onChange({ ...value, reason: event.target.value })} /></label>
      <div className="contract-modal-actions"><button type="button" className="contract-button-secondary" onClick={onClose}>Cancel</button>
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
  const initialLinkToken = useRef(window.location.hash.includes('t='));
  const tokenRef = useRef<string | null>(new URLSearchParams(window.location.hash.replace(/^#/, '')).get('t') ||
    (previewEnabled && scenario !== 'consumed' ? 'preview-token' : null));
  const [mode, setMode] = useState<Mode>(live && !window.location.hash.includes('t=') || previewEnabled && scenario === 'consumed' ? 'resume' : 'access');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [draft, setDraft] = useState<ContractDraft | null>(null);
  const [answers, setAnswers] = useState<ContractAnswers>({});
  const [step, setStep] = useState(0);
  const [maxReached, setMaxReached] = useState(0);
  const [progress, setProgress] = useState<ContractProgress>(emptyProgress);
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
  const saveInFlight = useRef<Promise<ContractDraft | null> | null>(null);
  const [validation, setValidation] = useState<string[]>([]);
  const [correctionField, setCorrectionField] = useState<string | null>(null);
  const [pdfUrl, setPdfUrl] = useState('');
  const [reviewedPdf, setReviewedPdf] = useState(false);
  const [signTerms, setSignTerms] = useState(false);
  const [signAuthority, setSignAuthority] = useState(false);
  const [showPad, setShowPad] = useState(false);
  const [signedStatus, setSignedStatus] = useState('');
  const dirty = Boolean(draft && (
    JSON.stringify(answers) !== JSON.stringify(draft.answers)
    || JSON.stringify(progress) !== JSON.stringify(progressOf(draft))));

  useEffect(() => {
    if (window.location.hash) window.history.replaceState(null, '', window.location.pathname + window.location.search);
  }, []);
  useEffect(() => () => { if (pdfUrl) URL.revokeObjectURL(pdfUrl); }, [pdfUrl]);
  useEffect(() => {
    if (!live || initialLinkToken.current) return;
    let active = true;
    api.loadDraft().then(saved => {
      if (active) {
        draftRef.current = saved; answersRef.current = copy(saved.answers); progressRef.current = copy(progressOf(saved));
        setDraft(saved); setAnswers(answersRef.current); setProgress(progressRef.current); setMode('ready');
        setStep(saved.document ? reviewIndexOf(saved) : Math.min(progressRef.current.lastSection, reviewIndexOf(saved)));
        setMaxReached(saved.document ? reviewIndexOf(saved) : Math.min(progressRef.current.maxReached, reviewIndexOf(saved)));
      }
    }).catch(() => { if (active) setMode('resume'); });
    return () => { active = false; };
  }, [api, live]);
  useEffect(() => {
    const guard = (event: BeforeUnloadEvent) => { if (dirty) { event.preventDefault(); event.returnValue = ''; } };
    window.addEventListener('beforeunload', guard);
    return () => window.removeEventListener('beforeunload', guard);
  }, [dirty]);
  useEffect(() => () => {
    if (autoTimer.current) clearTimeout(autoTimer.current);
    if (retryTimer.current) clearTimeout(retryTimer.current);
  }, []);

  const legalApproved = draft?.legal.status === 'approved';
  const layout = visibleSections(draft?.legal.formLayout || defaultFormLayout);
  const reviewStep = layout.length;
  const sectionKey = layout[step]?.key;
  const semanticStep = step >= reviewStep ? 5 : ({ agreement: 0, employer: 0, learner: 1,
    programme: 2, manager: 3, responsibilities: 6, declarations: 4 } as Record<string, number>)[sectionKey] ?? -1;
  const declarationsStep = layout.findIndex(row => row.key === 'declarations');
  const blockers = useMemo(() => draft && !draft.document ? layout.flatMap((_, index) => validationForStep(index, answers, draft.sectionConfirmations, legalApproved, draft.legal.version, layout)) : [], [draft, answers, legalApproved, layout]);
  const pendingCorrections = draft?.corrections.filter(item => ['pending', 'approved', 'stale'].includes(item.status)) || [];
  const invitationId = live ? window.location.pathname.split('/')[2] : previewEnabled ? 'preview-invitation' : '';

  const handleError = (cause: unknown) => {
    const problem = cause instanceof Error ? cause.message : 'Something went wrong. Please try again.';
    setError(problem);
    if (cause instanceof ContractAccessError && cause.code === 'session_expired') {
      setMode('resume'); setNotice('Re-verify your email to resume. Unsaved changes remain on this device until this tab closes.');
    }
  };
  const load = async () => {
    const saved = await api.loadDraft();
    const prior = draftRef.current;
    const pending = Boolean(prior && !prior.document && (
      JSON.stringify(answersRef.current) !== JSON.stringify(prior.answers)
      || JSON.stringify(progressRef.current) !== JSON.stringify(progressOf(prior))));
    draftRef.current = saved; setDraft(saved); setMode('ready');
    if (pending && (prior?.revision !== saved.revision || Boolean(saved.document))) {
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
    setRevisionConflict(false); setError(''); setNotice('Your saved draft is ready.');
    if (saved.document) { setReviewedPdf(false); setSignTerms(false); setSignAuthority(false); setPdfUrl(''); }
  };
  const openIssuedPdf = async () => {
    if (!draft?.document || !signingEnabled || revisionConflict) return;
    setBusy(true); setError('');
    try {
      const pdf = await (api as HttpContractApi).openIssuedPdf();
      if (pdf.sha256 !== draft.document.sha256) { URL.revokeObjectURL(pdf.url); throw new Error('The issued PDF changed. Re-verify your invitation.'); }
      setPdfUrl(pdf.url); setReviewedPdf(false); setSignTerms(false); setSignAuthority(false);
    } catch (cause) { handleError(cause); } finally { setBusy(false); }
  };
  const confirmPdfReview = async () => {
    if (!draft?.document || !pdfUrl || !signingEnabled || revisionConflict) return;
    setBusy(true); setError('');
    try {
      await (api as HttpContractApi).reviewIssuedPdf(draft.document.issueId, draft.document.sha256);
      setReviewedPdf(true); setNotice('Review of this exact issued PDF recorded.');
    } catch (cause) { handleError(cause); } finally { setBusy(false); }
  };
  const signIssuedPdf = async (signature: string) => {
    if (!draft?.document || !reviewedPdf || !signTerms || !signAuthority || !signingEnabled || revisionConflict) return;
    setBusy(true); setError('');
    try {
      const result = await (api as HttpContractApi).signIssuedPdf({ issueId: draft.document.issueId,
        sha256: draft.document.sha256, termsVersion: draft.document.termsVersion,
        signerName: String(answers.representative?.name || ''), signature,
        acceptedTerms: true, authorityDeclared: true });
      setShowPad(false); setSignedStatus(result.status); setNotice(live ? 'Your signature was recorded for this exact document.' : previewEnabled ? 'Fictional preview signature simulated in this browser only.' : '');
    } catch (cause) { handleError(cause); } finally { setBusy(false); }
  };
  const requestCode = async (resume: boolean) => {
    setBusy(true); setError('');
    try {
      if (resume) await api.requestResumeOtp(invitationId);
      else await api.requestOtp(invitationId, tokenRef.current || '');
      setMode(resume ? 'resume-code' : 'code'); setNotice(live ? 'A verification code has been requested for the designated representative email.' : previewEnabled ? 'A verification code was sent in this local preview.' : '');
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
    setBusy(true); setError('');
    try {
      if (mode === 'resume-code') await api.verifyResumeOtp(invitationId, code);
      else await api.verifyOtp(invitationId, tokenRef.current || '', code);
      tokenRef.current = null; setCode(''); await load();
    } catch (cause) { handleError(cause); } finally { setBusy(false); }
  };
  const setValue = (field: FieldDefinition, value: string | number | boolean) => {
    if (draftRef.current?.document || revisionConflict) return;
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
  const save = async (): Promise<ContractDraft | null> => {
    if (autoTimer.current) clearTimeout(autoTimer.current);
    if (retryTimer.current) clearTimeout(retryTimer.current);
    if (saveInFlight.current && !await saveInFlight.current) return null;
    const current = draftRef.current;
    if (!current || revisionConflict) return null;
    if (current.document) return current;
    const patch = answerPatch(answersRef.current, current.answers, current.legal.formLayout || defaultFormLayout);
    const progressChanged = JSON.stringify(progressRef.current) !== JSON.stringify(progressOf(current));
    if (!Object.keys(patch).length && !progressChanged) { setSaveStatus('saved'); return current; }
    const serial = editSerial.current;
    let retryable = false;
    const task = (async (): Promise<ContractDraft | null> => {
      setSaveStatus('saving');
      try {
        const saved = await api.saveDraft(patch, current.revision,
          progressChanged ? copy(progressRef.current) : undefined);
        draftRef.current = saved; setDraft(saved); setError('');
        retryCount.current = 0;
        if (editSerial.current === serial) {
          answersRef.current = copy(saved.answers); progressRef.current = copy(progressOf(saved));
          setAnswers(answersRef.current); setProgress(progressRef.current); setSaveStatus('saved');
        } else setSaveStatus('saving');
        return saved;
      } catch (cause) {
        if (cause instanceof ContractAccessError && cause.code === 'revision_conflict') setRevisionConflict(true);
        retryable = !(cause instanceof ContractAccessError && ['revision_conflict', 'session_expired'].includes(cause.code));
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
    if (mode !== 'ready' || !draft || draft.document || revisionConflict || !dirty) return;
    autoTimer.current = setTimeout(() => { void save(); }, autoDelay.current);
    return () => { if (autoTimer.current) clearTimeout(autoTimer.current); };
  // The latest answer, progress and server revision determine the next save.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [answers, progress, draft, mode, revisionConflict, dirty]);
  const confirmCurrent = async () => {
    const section = layout[step]?.key;
    if (section !== 'employer' && section !== 'learner' && section !== 'programme' && section !== 'agreement') return;
    const saved = await save();
    if (!saved) return;
    setBusy(true);
    try { const confirmed = await api.confirmSection(section, saved.revision);
      draftRef.current = confirmed; answersRef.current = copy(confirmed.answers);
      progressRef.current = copy(progressOf(confirmed)); setDraft(confirmed); setAnswers(answersRef.current);
      setProgress(progressRef.current); setSaveStatus('saved');
      setNotice(live ? 'Section information confirmed.' : previewEnabled ? 'Section information confirmed in local preview memory.' : ''); setValidation([]); }
    catch (cause) { handleError(cause); } finally { setBusy(false); }
  };
  const continueToNext = async () => {
    if (!draft) return;
    const issues = validationForStep(step, answers, draft.sectionConfirmations, legalApproved, draft.legal.version, layout);
    if (issues.length) { setValidation(issues); return; }
    const next = Math.min(step + 1, reviewStep);
    updateProgress({ ...progressRef.current, lastSection: next,
      maxReached: Math.max(progressRef.current.maxReached, next) });
    const saved = await save();
    if (saved) { setStep(next); setMaxReached(progressRef.current.maxReached); setValidation([]); window.scrollTo({ top: 0, behavior: 'smooth' }); }
  };
  const goToSection = async (target: number) => {
    if (!draftRef.current || draftRef.current.document || target === step) return;
    updateProgress({ ...progressRef.current, lastSection: target,
      maxReached: Math.max(progressRef.current.maxReached, target) });
    const saved = await save();
    if (saved) { setStep(target); setMaxReached(progressRef.current.maxReached);
      setValidation([]); window.scrollTo({ top: 0, behavior: 'smooth' }); }
  };
  const saveExit = async () => {
    if (!await save()) return;
    try {
      if (live) await api.endSession?.();
      else api.expireSession?.();
    } catch (cause) { handleError(cause); return; }
    draftRef.current = null; answersRef.current = {}; progressRef.current = emptyProgress();
    setDraft(null); setAnswers({}); setProgress(progressRef.current); setMode('resume');
    setNotice(live ? 'Your draft was saved. Re-verify your email to resume.' : previewEnabled ? 'Saved in local preview memory. Re-verify to resume this draft.' : '');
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

  return <div className="contract-page">
    <div className="contract-preview-banner"><ShieldCheck size={16} /> {fictionalSigning ? 'Fictional signing preview · no backend, email or account changes' : live ? 'Secure employer invitation' : previewEnabled ? 'Local interactive preview · fictional data · no backend, email or signature' : ''}</div>
    <header className="contract-header"><div className="contract-brand"><span className="contract-brand-mark">K</span><div><strong>Kent Business College</strong><span>Contract of Services</span></div></div>
      <span className="contract-header-secure"><LockKeyhole size={14} /> Private invitation</span></header>
    {mode !== 'ready' ? <main className="contract-access-wrap">
      <div className="contract-access-intro"><span className="contract-eyebrow">SECURE CONTRACT ACCESS</span><h1>Review your contract with confidence.</h1>
        <p>Your invitation is protected by a code sent to the designated employer representative. No contract details appear until the email address is verified.</p>
        <div className="contract-access-points"><span><ShieldCheck size={18} /> Email verification</span><span><Clock3 size={18} /> Short session</span><span><FilePenLine size={18} /> Save and return</span></div></div>
      <Panel className="contract-access-card" padding="lg">
        <div className="contract-access-icon"><Mail size={25} /></div>
        <h2>{mode === 'resume' || mode === 'resume-code' ? 'Resume your saved draft' : 'Verify your email'}</h2>
        <p>{mode === 'resume' || mode === 'resume-code' ? 'The original link is already used. Request a fresh code at the same designated email to continue.' : 'Request a one-time code to open this contract draft.'}</p>
        {error ? <div className="contract-alert error" role="alert"><AlertCircle size={17} /> {error}</div> : null}
        {notice ? <div className="contract-alert info" role="status">{notice}</div> : null}
        {mode === 'access' || mode === 'resume' ? <button className="contract-button-primary contract-full" disabled={busy} onClick={() => requestCode(mode === 'resume')}>{busy ? 'Please wait…' : 'Send verification code'} <ArrowRight size={17} /></button>
          : <><label className="contract-code-label" htmlFor="contract-code">Six-digit verification code</label><input id="contract-code" className="contract-code-input" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code} onChange={event => setCode(event.target.value.replace(/\D/g, ''))} />
            <button className="contract-button-primary contract-full" disabled={busy || code.length !== 6} onClick={verify}>{busy ? 'Checking…' : 'Verify and open draft'} <ArrowRight size={17} /></button>
            <button className="contract-link-button" onClick={() => requestCode(mode === 'resume-code')}>Send another code</button></>}
        {previewEnabled ? <div className="contract-preview-code">Preview code: <strong>123456</strong>. No email is sent.</div> : null}
      </Panel>
    </main> : <main className="contract-main">
      <div className="contract-heading"><div><span className="contract-eyebrow">{draft?.document ? 'EMPLOYER AGREEMENT · ISSUED FOR SIGNATURE' : 'EMPLOYER AGREEMENT · DRAFT'}</span><h1>Contract of Services</h1><p>{draft?.document ? 'Review the exact issued PDF and its version before signing.' : 'Editable answers and correction drafts save automatically. You can also use Save & Exit.'}</p></div>
        <div className="contract-heading-controls"><div className="contract-heading-status"><span className="contract-status-dot" /> {draft?.document ? 'Issued' : 'Draft'} · Revision {draft?.revision}</div>
          {!draft?.document ? <div className="contract-save-status" role="status" aria-live="polite">{saveStatus === 'unable' ? 'Unable to save' : dirty || saveStatus === 'saving' ? 'Saving' : 'All changes saved'}
            {saveStatus === 'unable' && !revisionConflict ? <button type="button" className="contract-link-button" onClick={() => void save()}>Retry save</button> : null}</div> : null}
          {previewEnabled ? <button type="button" className="contract-link-button" onClick={() => { api.expireSession?.(); setDraft(null); setAnswers({}); setMode('resume'); setNotice('Your saved answers remain available after email re-verification.'); }}>Simulate session expiry</button> : null}</div></div>
      <div className="contract-layout"><aside className="contract-sidebar" aria-label="Contract sections"><p className="contract-sidebar-title">YOUR PROGRESS</p>
        <ol>{[...layout.map(section => ({ key: section.key, short: layout[0]?.key === 'agreement' ? section.title : steps[sectionKeys.indexOf(section.key as typeof sectionKeys[number])]?.short || section.title })), { key: 'review', short: 'Review & Sign' }].map((item, index) => <li key={item.key}><button type="button" className={step === index ? 'active' : ''} disabled={index > maxReached || Boolean(draft?.document && index !== reviewStep) || revisionConflict} onClick={() => void goToSection(index)}><span className="contract-step-number">{index < maxReached && index < reviewStep && draft && validationForStep(index, answers, draft.sectionConfirmations, legalApproved, draft.legal.version, layout).length === 0 ? <Check size={15} /> : String(index + 1).padStart(2, '0')}</span><span>{item.short}</span></button></li>)}</ol>
        <div className="contract-sidebar-help"><LockKeyhole size={17} /><div><strong>Private draft</strong><span>Only the verified representative can view this invitation.</span></div></div>
      </aside><div className="contract-content">
        <Panel className="contract-section-panel" padding="lg"><div className="contract-section-heading"><div><span className="contract-step-overline">SECTION {String(step + 1).padStart(2, '0')} OF {String(reviewStep + 1).padStart(2, '0')}</span><h2>{step < reviewStep ? layout[step]?.title : steps[5].title}</h2><p>{step === reviewStep && draft?.document ? 'Review and sign the exact issued Contract of Services PDF.' : step < reviewStep ? layout[step]?.description : steps[5].description}</p></div><span className="contract-section-icon"><FilePenLine size={21} /></span></div>
          {notice ? <div className="contract-alert info" role="status"><CheckCircle2 size={17} /> {notice}</div> : null}
          {error ? <div className="contract-alert error" role="alert"><AlertCircle size={17} /> {error}
            {revisionConflict ? <button type="button" onClick={() => void reloadLatest()}>Discard local changes and load latest draft</button> : null}</div> : null}
          {validation.length ? <div className="contract-alert error" role="alert"><AlertCircle size={17} /><div><strong>Complete this section before continuing:</strong><ul>{validation.map(item => <li key={item}>{item}</li>)}</ul></div></div> : null}
          {step < reviewStep ? <>
            {sectionKey === 'agreement' && draft?.legal.provider?.length ? <div className="contract-provider-details"><h3>Training Provider</h3><dl>{draft.legal.provider.map(item => <div key={item.label}><dt>{item.label}</dt><dd>{item.value}</dd></div>)}</dl></div> : null}
            {semanticStep === 0 ? <div className="contract-note"><ShieldCheck size={17} /><span>The representative is an organisation contact. An account is not created for signing this draft.</span></div> : null}
            {semanticStep === 0 ? <button type="button" className="contract-link-button" disabled={revisionConflict} onClick={() => setCorrectionField('organisation.legal_entity')}>Wrong legal employer? Request a staff review</button> : null}
            {draft?.conflicts.some(conflict => fieldsForStep(step, layout).some(field => conflict.field.startsWith(`${field.section}.`)))
              ? <div className="contract-alert warning"><AlertCircle size={18} /><div><strong>Existing records need review</strong><p>Some saved details disagree. Request a correction or ask staff to review the discrepancy.</p></div></div> : null}
            {semanticStep === 3 && draft?.existingManager ? <div className="contract-note"><FilePenLine size={17} /><span>An existing Line Manager is on record. Confirm their details or enter a replacement. Any manager change requires staff review before submission.</span></div> : null}
            {semanticStep === 4 && draft?.legal.status !== 'approved' ? <div className="contract-alert warning"><AlertCircle size={18} /><div><strong>Terms unavailable for acceptance</strong><p>{draft?.legal.sections.length ? 'The source wording is available for legal review, but this draft is unapproved.' : 'The complete approved legal template has not been published.'} You cannot accept terms or sign.</p>{draft?.legal.missingClauses?.length ? <ul>{draft.legal.missingClauses.map(item => <li key={item}>{item}</li>)}</ul> : null}</div></div> : null}
            {semanticStep === 4 && draft?.legal.sections.length ? <div className="contract-terms"><div className="contract-terms-head"><strong>Terms and Conditions</strong><span>Document version: {draft.legal.version}{draft.legal.status !== 'approved' ? ' · unapproved draft' : previewEnabled ? ' · fictional UI preview only' : ''}</span></div><p className="contract-terms-intro">{draft.legal.status === 'approved' ? 'Read and accept each applicable part before accepting the complete Terms.' : 'Source wording is shown for legal review; outstanding items are listed above.'} Expand each part to view its text.</p>{draft.legal.sections.map(section => {
              const field = fieldsForStep(declarationsStep, layout).find(item => item.key === `terms_part_${section.number}_accepted`);
              return <details key={section.number} className="contract-terms-part"><summary>{section.heading}</summary><VerbatimLegalText text={section.body} className="contract-terms-body" />{field ? <label className="contract-part-acceptance"><input type="checkbox" name={pathOf(field)} checked={valueOf(answers, field) === true} disabled={!legalApproved || revisionConflict || Boolean(draft.document)} onChange={event => setValue(field, event.target.checked)} /> I have read and accept Part {section.number} of this Terms version.</label> : draft.legal.acceptanceStatement ? <div className="contract-part-acceptance">{draft.legal.acceptanceStatement}</div> : null}</details>;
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
                    onChange={value => setValue(field, value)} onCorrection={() => setCorrectionField(pathOf(field))} legalApproved={legalApproved} editingDisabled={revisionConflict || Boolean(draft.document)}
                    labelOverride={key === 'authority' ? 'I make the authorised signatory declaration above' : key === 'employer' ? 'I confirm the employer declaration above' : text || 'I accept the Terms and Conditions'} />
                </section>;
              })}
              {fieldsForStep(declarationsStep, layout).filter(field => field.key === 'accuracy').map(field => <ContractField key={pathOf(field)} field={field} value={valueOf(answers, field)} onChange={value => setValue(field, value)} onCorrection={() => {}} legalApproved={legalApproved} editingDisabled={revisionConflict || Boolean(draft.document)} />)}
              {(['marketing', 'logo'] as const).map(key => draft?.legal.declarations?.some(item => item.key === key) ? <section className="contract-declaration-block contract-optional-permissions" key={key}><h3>{key === 'marketing' ? 'Optional marketing communications' : 'Optional company logo use'}</h3><p>This choice is separate from the contract declarations and is unchecked by default.</p>{fieldsForStep(declarationsStep, layout).filter(field => field.key === (key === 'marketing' ? 'marketing_consent' : 'logo_consent')).map(field => <ContractField key={pathOf(field)} field={field} value={valueOf(answers, field)} onChange={value => setValue(field, value)} onCorrection={() => {}} legalApproved={legalApproved} editingDisabled={revisionConflict || Boolean(draft.document)} labelOverride={draft.legal.declarations?.find(item => item.key === key)?.text} />)}</section> : null)}
              {fieldsForStep(step, layout).filter(field => field.section === 'custom' && fieldApplies(layout[step].fields.find(item => item.path === pathOf(field))!, answers)).map(field => <ContractField key={pathOf(field)} field={field} value={valueOf(answers, field)} onChange={value => setValue(field, value)} onCorrection={() => {}} legalApproved={legalApproved} editingDisabled={revisionConflict || Boolean(draft.document)} />)}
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
                onChange={value => setValue(field, value)} onCorrection={() => setCorrectionField(pathOf(field))} legalApproved={legalApproved} editingDisabled={revisionConflict || Boolean(draft.document)} />
              {sectionKey === 'programme' && pathOf(field) === 'programme.title' ? <p className="contract-programme-qualification">The displayed content, duration and price are indicative. Initial Assessment and Recognition of Prior Learning may change them before the individual Training Plan is agreed.</p> : null}
              {sectionKey === 'agreement' && pathOf(field) === 'organisation.name' ? <div className="contract-address-block"><h4>Registered address</h4><div className="contract-address-fields">{fieldsForStep(step, layout).filter(item => item.section === 'organisation' && addressKeys.has(item.key) && fieldApplies(layout[step].fields.find(configured => configured.path === pathOf(item))!, answers)).map(item => <ContractField key={pathOf(item)} field={item} value={valueOf(answers, item)} source={draft?.fields[pathOf(item)]}
                onChange={value => setValue(item, value)} onCorrection={() => setCorrectionField(pathOf(item))} legalApproved={legalApproved} editingDisabled={revisionConflict || Boolean(draft.document)} />)}</div></div> : null}
            </Fragment>)}</div>}
            {(['employer', 'learner', 'programme', 'agreement'].includes(sectionKey)) ? <label className="contract-section-confirmation"><input type="checkbox" checked={Boolean(draft?.sectionConfirmations[layout[step]?.key])}
              disabled={busy || revisionConflict || Boolean(draft?.document) || Boolean(draft?.sectionConfirmations[layout[step]?.key])}
              onChange={() => confirmCurrent()} /><span>I confirm the displayed {sectionKey === 'agreement' ? 'party and agreement' : sectionKey === 'programme' ? 'programme and module' : sectionKey === 'employer' ? 'employer and organisation' : 'learner'} information is correct.</span></label> : null}
            {semanticStep === 3 ? <p className="contract-manager-note">The nominated manager may receive an account activation invitation after a valid contract is submitted. No account is created while editing this draft.</p> : null}
            {draft?.corrections.length ? <div className="contract-corrections"><h3>Correction requests</h3>{draft.corrections.map(item => <div key={item.id}><strong>{labels[item.field] || item.field}</strong><span>{displayValue(item.original)} → {item.proposed}</span><small>{item.reason} · {item.status}</small></div>)}</div> : null}
          </> : <>
            <div className="contract-review-banner"><CheckCircle2 size={20} /><div><strong>{draft?.document ? 'Review the issued contract' : 'Review your draft'}</strong><span>{draft?.document ? 'The details and legal text are frozen in the PDF below.' : 'Check every section before a future signing step is enabled.'}</span></div></div>
            {layout.map((section, index) => <div className="contract-review-group" key={section.key}><div><h3>{section.title}</h3>{!draft?.document ? <button type="button" disabled={revisionConflict} onClick={() => void goToSection(index)}>Edit</button> : null}</div><dl>{fieldsForStep(index, layout).filter(field => !displayKinds.has(field.kind) && fieldApplies(section.fields.find(item => item.path === pathOf(field))!, answers) && field.key !== 'change_reviewed' && !(field.key === 'level' && field.section === 'programme' && levelInProgrammeTitle(answers.programme?.title, answers.programme?.level)) && !(section.key === 'manager' && answers.line_manager?.same_as_representative === true && field.section === 'line_manager' && ['first_name', 'surname', 'name', 'email', 'phone'].includes(field.key))).map(field => <div key={pathOf(field)}><dt>{field.label || labels[pathOf(field)]}</dt><dd>{pathOf(field) === 'programme.schedule' ? ((valueOf(answers, field) as { modules?: { title?: string; weeks?: number }[] } | undefined)?.modules || []).map(module => `${module.title || 'Untitled module'}${module.weeks ? ` (${module.weeks} weeks)` : ''}`).join(', ') || 'Assigned modules unavailable' : displayValue(valueOf(answers, field))}</dd></div>)}</dl></div>)}
            {blockers.length ? <div className="contract-alert warning"><AlertCircle size={18} /><div><strong>This draft is not ready for signature.</strong><p>{blockers.slice(0, 5).join(' · ')}{blockers.length > 5 ? ` · and ${blockers.length - 5} more` : ''}</p></div></div> : null}
            {pendingCorrections.length ? <div className="contract-alert warning"><AlertCircle size={18} /><div><strong>Correction review is still pending.</strong><p>All requested corrections must be resolved before the contract can be issued or signed.</p></div></div> : null}
            {signedStatus ? <div className="contract-alert info" role="status"><CheckCircle2 size={18} /> Employer signature recorded. Status: {signedStatus.replaceAll('_', ' ')}.</div>
              : signingEnabled && draft?.document && draft.status === 'awaiting_employer_signature' ? <div className="contract-signature-placeholder">
                <div className="contract-signature-line">Employer representative signature</div>
                <p>Issued {new Date(draft.document.issuedAt).toLocaleString('en-GB')} · Terms version {draft.document.termsVersion} · Issue {draft.document.issueId}</p>
                <button type="button" className="contract-button-secondary" disabled={busy || revisionConflict} onClick={() => void openIssuedPdf()}>Open exact issued PDF</button>
                {pdfUrl ? <><p><a href={pdfUrl} target="_blank" rel="noreferrer">Open PDF in a new tab</a></p><iframe title="Exact issued Contract of Services PDF" src={pdfUrl} className="contract-issued-pdf" />
                  <p className="contract-field-hint">Document SHA-256: {draft.document.sha256}</p>
                  <label className="contract-section-confirmation"><input type="checkbox" checked={reviewedPdf} disabled={reviewedPdf || busy || revisionConflict} onChange={() => void confirmPdfReview()} /><span>I have reviewed this exact issued PDF.</span></label></> : null}
                {reviewedPdf ? <><label className="contract-section-confirmation"><input type="checkbox" checked={signTerms} disabled={revisionConflict} onChange={event => setSignTerms(event.target.checked)} /><span>I accept the Terms and Conditions in the issued PDF, version {draft.document.termsVersion}.</span></label>
                  <label className="contract-section-confirmation"><input type="checkbox" checked={signAuthority} disabled={revisionConflict} onChange={event => setSignAuthority(event.target.checked)} /><span>I confirm that I am authorised to sign for the employer.</span></label>
                  {!showPad ? <button type="button" className="contract-button-primary" disabled={!signTerms || !signAuthority || busy || revisionConflict} onClick={() => setShowPad(true)}>Continue to signature</button> : <ExternalSignaturePad signatoryName={String(answers.representative?.name || '')} onCommit={signIssuedPdf} onCancel={() => setShowPad(false)} />}</> : null}
              </div> : <div className="contract-signature-placeholder"><div className="contract-signature-line">Employer representative signature</div><p>{draft?.document ? 'The issued contract is not available for signing in this preview.' : 'The complete legal template must be approved and the contract issued before signing.'}</p><button type="button" disabled className="contract-button-primary">Sign and submit — unavailable</button><button type="button" disabled className="contract-button-secondary">Preview final PDF — unavailable</button></div>}
          </>}
          <div className="contract-actions"><button type="button" className="contract-button-secondary" disabled={step === 0 || busy || Boolean(draft?.document) || revisionConflict} onClick={() => void goToSection(step - 1)}><ArrowLeft size={17} /> Previous</button>
            <div>{!signedStatus ? <button type="button" className="contract-button-secondary" disabled={busy || revisionConflict} onClick={saveExit}><Save size={16} /> Save & Exit</button> : null}
              {step < reviewStep ? <button type="button" className="contract-button-primary" disabled={busy || revisionConflict} onClick={continueToNext}>Continue <ArrowRight size={17} /></button> : null}</div></div>
          {semanticStep === 4 && !legalApproved ? <div className="contract-secondary-actions"><button type="button" className="contract-link-button" disabled={revisionConflict} onClick={() => void goToSection(reviewStep)}>Review draft without signing</button></div> : null}
        </Panel>
        <p className="contract-footnote">{fictionalSigning ? 'Fictional preview only. Signatures are simulated in this browser and no account or contract is submitted.' : live ? signingEnabled ? 'Your answers are saved securely. Signing is available only after an approved contract is issued.' : 'Signing is unavailable until an approved contract is issued.' : previewEnabled ? "Preview only. Your changes are held in this browser tab's memory and do not reach a database or employer." : ''}</p>
      </div></div>
    </main>}
    {correctionField && draft ? <CorrectionDialog field={correctionField} original={correctionField === 'organisation.legal_entity' ? answers.organisation?.name : answers[correctionField.split('.')[0]]?.[correctionField.split('.')[1]]}
      value={progress.correctionDrafts[correctionField] || { proposed: '', reason: '' }}
      onChange={value => updateProgress({ ...progressRef.current,
        correctionDrafts: { ...progressRef.current.correctionDrafts, [correctionField]: value } }, 1000)}
      onClose={() => setCorrectionField(null)} onSubmit={submitCorrection} /> : null}
  </div>;
}

export default function ContractInvitationPage() {
  return <ContractFormPage live scenario="employer" createApi={() => new HttpContractApi()} />;
}
