import { useEffect, useRef, useState } from 'react';
import { ModalContentSkeleton } from '@/components/feature/Skeletons';
import type { LearnerKind } from '@/api/extendedIlr';
import { btnPrimary, btnSecondary, inputClass } from '@/pages/users/components/ui';
import { saveAssessment } from './api';
import { AssessmentQuestions } from './AssessmentQuestions';
import { RecommendationResult } from './RecommendationResult';
import { completion, selectionConfirmed } from './useSuitability';
import { SubmittedAnswers } from './SubmittedAnswers';
import { alternativeProgramme, recommendedProgramme } from './recommendation';
import type { AssessmentChanges, AssessmentState, Pathway, ProgrammeId } from './types';
import { FieldValidationError } from '@/api/fieldValidation';
import { focusFirstInvalid } from '@/pages/users/wizard/validationFocus';
import { useUnsavedAssessment, UNSAVED_ASSESSMENT_MESSAGE } from './useUnsavedAssessment';

export function AssessmentDialog({ initial, initialAlternative, kind, learnerId, onClose, onConfirmed, onSubmitted, onSaved, loading = false, loadError = '', onRetry, readOnly = false }: {
  readOnly?: boolean;
  initialAlternative?: ProgrammeId | null;
  initial: AssessmentState | null; kind: LearnerKind; learnerId: string; onClose: () => void;
  onConfirmed: (state: AssessmentState) => void; onSubmitted?: (state: AssessmentState) => void;
  onSaved?: (state: AssessmentState) => void; loading?: boolean; loadError?: string; onRetry?: () => Promise<AssessmentState | null> | void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [state, setState] = useState(initial);
  const [stage, setStage] = useState<'pathway' | 'questions' | 'result' | 'answers' | 'reason'>(initialAlternative && initial && completion(initial) === 'SUBMITTED' && !selectionConfirmed(initial) ? 'reason' : initial?.pathway ? (completion(initial) === 'SUBMITTED' ? 'result' : 'questions') : 'pathway');
  const [alternativeId, setAlternativeId] = useState<ProgrammeId | null>(initialAlternative ?? null);
  const [selectionReason, setSelectionReason] = useState('');
  const [reasonError, setReasonError] = useState('');
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  useUnsavedAssessment(!readOnly && dirty);
  const requestClose = () => { if (!busy && (!dirty || window.confirm(UNSAVED_ASSESSMENT_MESSAGE))) onClose(); };
  const [error, setError] = useState('');
  const [missing, setMissing] = useState<string[]>([]);
  const [fieldMessages, setFieldMessages] = useState<Record<string, string>>({});
  const [validationAttempt, setValidationAttempt] = useState(0);
  const inFlight = useRef(false);
  const retry = useRef<(() => void) | null>(null);
  useEffect(() => { dialog.current?.showModal(); }, []);
  useEffect(() => {
    if (!validationAttempt) return;
    const timer = window.setTimeout(() => focusFirstInvalid(dialog.current), 0);
    return () => window.clearTimeout(timer);
  }, [validationAttempt]);
  useEffect(() => {
    if (!state && initial) {
      setState(initial);
      setStage(initialAlternative && completion(initial) === 'SUBMITTED' && !selectionConfirmed(initial)
        ? 'reason' : initial.pathway ? (completion(initial) === 'SUBMITTED' ? 'result' : 'questions') : 'pathway');
    }
  }, [initial, initialAlternative, state]);
  const config = state?.configuration;
  const questions = config?.questions.filter((q) => q.pathway === state?.pathway) ?? [];
  const canConfirm = !readOnly && completion(state) === 'SUBMITTED' && !selectionConfirmed(state);
  const recommended = state ? recommendedProgramme(state) : undefined;
  const alternative = config?.programmes.find((p) => p.id === alternativeId);

  const persist = async (changes: AssessmentChanges, done?: (saved: AssessmentState) => void) => {
    if (readOnly || inFlight.current || !state) return null;
    inFlight.current = true;
    setBusy(true); setError('');
    const sending = changes.responses || changes.pathway ? { ...changes, selectedProgramme: '' as const } : changes;
    const candidate = { ...state, ...sending, ...(changes.responses || changes.pathway ? { result: null } : {}) };
    if (!changes.action || changes.action === 'draft') setState(candidate);
    retry.current = () => { void persist(changes, done); };
    try {
      const saved = await saveAssessment(kind, learnerId, state, sending);
      if (changes.action === 'submit' && completion(saved) !== 'SUBMITTED') throw new Error('The server has not confirmed your assessment submission. Please retry.');
      if (['select', 'continue'].includes(changes.action ?? '') && !selectionConfirmed(saved)) throw new Error('The server has not confirmed your programme selection. Please retry.');
      setState(saved);
      setDirty(false);
      onSaved?.(saved);
      retry.current = null;
      done?.(saved);
      return saved;
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save the assessment.');
      if (e instanceof FieldValidationError) {
        const messages = Object.fromEntries(Object.entries(e.fields).flatMap(([key, value]) => {
          const id = key.replace(/^(responses|questions)\./, '');
          return questions.some((question) => question.id === id)
            ? [[id, Array.isArray(value) ? value.join(' ') : value]] : [];
        }));
        if (Object.keys(messages).length) {
          setStage('questions');
          setFieldMessages(messages);
          setMissing(Object.keys(messages));
          setValidationAttempt((n) => n + 1);
        }
      }
      if (e instanceof Error && 'status' in e && e.status === 409) retry.current = () => {
        void Promise.resolve(onRetry?.()).then((fresh) => {
          if (fresh && completion(fresh) !== 'SUBMITTED' && fresh.configurationVersion === state.configurationVersion) {
            setState(current => current ? { ...current, revision: fresh.revision } : current);
            setError('Your answers are preserved. Review them and select Save and Submit again.'); retry.current = null;
          }
        });
      };
      return null;
    }
    finally { inFlight.current = false; setBusy(false); }
  };
  const submit = () => {
    if (!state || !state.pathway) return;
    const unanswered = questions.filter((q) => q.required && !(q.id in state.responses)).map((q) => q.id);
    setMissing(unanswered);
    if (unanswered.length) { setError('Answer each required question or choose none apply.'); setValidationAttempt((n) => n + 1); return; }
    void persist({ action: 'submit', confirm: true, selectedProgramme: '', pathway: state.pathway, responses: state.responses }, (saved) => {
      if (completion(saved) !== 'SUBMITTED') throw new Error('The server has not confirmed your assessment submission. Please retry.');
      setStage('result'); onSubmitted?.(saved);
    });
  };
  const confirmProgramme = (selectedProgramme?: ProgrammeId, alternativeSelectionReason?: string) => {
    if (!canConfirm) return;
    void persist(selectedProgramme ? { action: 'select', selectedProgramme, alternativeSelectionReason } : { action: 'continue' }, (saved) => {
      if (!selectionConfirmed(saved)) throw new Error('The server has not confirmed your programme selection. Please retry.');
      setStage('result');
      onConfirmed(saved);
    });
  };
  const requestAlternative = (id: ProgrammeId) => {
    if (!canConfirm || !state || alternativeProgramme(state)?.id !== id) return;
    setAlternativeId(id); setSelectionReason(''); setReasonError(''); setError(''); retry.current = null;
    setStage('reason');
  };
  const cancelReason = () => {
    if (busy) return;
    setStage('result'); setAlternativeId(null); setSelectionReason(''); setReasonError(''); setError(''); retry.current = null;
  };
  return <dialog ref={dialog} aria-labelledby="suitability-dialog-title" onCancel={(e) => { e.preventDefault(); if (!busy) { if (stage === 'reason') cancelReason(); else requestClose(); } }}
    className={`m-auto max-h-[90dvh] w-[calc(100%_-_2rem)] ${stage === 'reason' ? 'max-w-2xl' : stage === 'result' ? 'max-w-3xl' : 'max-w-5xl'} overflow-y-auto rounded-2xl border border-foreground-200 bg-white p-5 text-foreground-800 shadow-xl backdrop:bg-black/40 md:p-7`}>
    <div className="mb-4 flex items-start justify-between gap-3">
      <div><h2 id="suitability-dialog-title" className="text-xl font-semibold">{stage === 'reason' ? 'Reason for Choosing an Alternative Programme' : 'CV & Programme Suitability'}</h2>
        {stage !== 'reason' && <p className="mt-1 text-sm text-foreground-500">{stage === 'pathway' ? '1. Choose a pathway' : stage === 'questions' ? '2. Your actual responsibilities' : '3. Your assessment result'}</p>}</div>
      {stage !== 'reason' && <button type="button" className={btnSecondary} disabled={busy} onClick={requestClose} aria-label="Close assessment">Close</button>}
    </div>
    {config && (stage === 'pathway' || stage === 'questions') && <p className="mb-5 text-sm">{config.introduction}</p>}
    {(error || loadError) && <div role="alert" className="mb-4 rounded-lg bg-red-50 p-3 text-sm text-red-700">
      <p>{error || loadError}</p><button type="button" className={`${btnSecondary} mt-2`} disabled={busy || loading}
        onClick={() => { if (retry.current) retry.current(); else onRetry?.(); }}>Retry</button>
    </div>}
    {!config && (loading ? <ModalContentSkeleton fields={4} /> :
      <p role="status">{loadError ? 'The assessment could not be loaded.' : 'No published assessment is available.'}</p>)}
    {config && state && <fieldset disabled={busy} className="min-w-0 space-y-4 disabled:opacity-70">
      {readOnly && (stage === 'pathway' || stage === 'questions') && <SubmittedAnswers state={state} />}
      {!readOnly && stage === 'pathway' && <div className="grid gap-3 sm:grid-cols-2">{(['marketing', 'project-controls'] as Pathway[]).map((pathway) =>
        <button key={pathway} type="button" className={`${btnSecondary} min-h-24 justify-center`}
          onClick={() => { setStage('questions'); setDirty(true); setState({ ...state, pathway,
            ...(pathway !== state.pathway ? { responses: {}, selectedProgramme: '', result: null } : {}) }); }}>
          {pathway === 'marketing' ? 'Marketing' : 'Project Controls'}
        </button>)}</div>}
      {!readOnly && stage === 'questions' && <>
        <AssessmentQuestions questions={questions} responses={state.responses} missing={missing} fieldMessages={fieldMessages}
          onChange={(responses) => {
            setMissing((current) => current.filter((id) => !(id in responses)));
            setFieldMessages((current) => Object.fromEntries(Object.entries(current).filter(([id]) => !(id in responses))));
            setState(current => current ? { ...current, responses, selectedProgramme: '', result: null } : current);
            setDirty(true);
          }} />
        <p className="text-xs text-foreground-500">Your answers are kept here until you select Save and Submit. Selecting none apply is valid and contributes no programme points.</p>
        <div className="flex flex-wrap justify-between gap-3">
          <button type="button" className={btnSecondary} onClick={() => setStage('pathway')}>Back to pathways</button>
          <button type="button" className={btnPrimary} onClick={submit}>Save and Submit</button>
        </div>
      </>}
      {stage === 'result' && state.result && <>
        {canConfirm ? <RecommendationResult mode="confirmation" state={state} onSelect={requestAlternative} /> : <RecommendationResult state={state} />}
        <div className="flex flex-wrap justify-between gap-3">
          <button type="button" className={btnSecondary} onClick={() => setStage('answers')}>Show Answers</button>
          {canConfirm && <button type="button" className={btnPrimary} disabled={recommended?.catalogueAvailable === false} onClick={() => confirmProgramme()}>Confirm</button>}
        </div>
      </>}
      {stage === 'answers' && <>
        <SubmittedAnswers state={state} />
        <button type="button" className={btnSecondary} onClick={() => setStage('result')}>Back to Result</button>
      </>}
      {stage === 'reason' && canConfirm && recommended && alternative && <>
        <p className="text-sm">Why would you prefer {alternative.title} Level {alternative.level} instead of the recommended {recommended.title} Level {recommended.level}?</p>
        <label className="block space-y-2 text-sm">
          <span>Please explain your reason for choosing this programme.</span>
          <textarea required autoFocus rows={5} maxLength={1000} value={selectionReason} aria-invalid={Boolean(reasonError)}
            aria-describedby={reasonError ? 'alternative-reason-error' : undefined} className={`${inputClass}${reasonError ? ' !border-red-500' : ''}`}
            placeholder="Tell us why you feel this programme is more suitable for your goals and current role..."
            onChange={(e) => { setSelectionReason(e.target.value); setReasonError(''); }} />
        </label>
        {reasonError && <p id="alternative-reason-error" role="alert" className="text-sm text-red-700">{reasonError}</p>}
        <div className="flex flex-wrap justify-between gap-3">
          <button type="button" className={btnSecondary} onClick={cancelReason}>Cancel</button>
          <button type="button" className={btnPrimary} onClick={() => {
            if (!selectionReason.trim() || selectionReason.length > 1000) { setReasonError('Please explain your reason for choosing this programme (maximum 1000 characters).'); setValidationAttempt((n) => n + 1); return; }
            confirmProgramme(alternative.id, selectionReason);
          }}>Submit Reason &amp; Continue</button>
        </div>
      </>}
    </fieldset>}
    <p role="status" aria-live="polite" className="mt-3 text-xs text-foreground-500">{busy ? 'Saving your assessment…' : stage === 'result' ? 'Your assessment result is saved.' : 'Your saved CV and job information is kept separately.'}</p>
  </dialog>;
}
