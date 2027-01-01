import { useCallback, useMemo, useRef, useState, type RefObject } from 'react';
import { checkCvAnswers, type CvAnswerFeedback, type CvAnswerReview } from '@/api/cvAnswerReview';
import type { LearnerKind } from '@/api/extendedIlr';
import type { WizardDraft } from '../types';

type CvDraft = Pick<WizardDraft, 'cvJob' | 'custom'>;

interface FieldReview {
  scope: string;
  session: number;
  answer: string;
  pending?: Promise<void>;
  result?: CvAnswerReview;
}

function answerAt(draft: CvDraft, key: string) {
  return key.startsWith('cf_') ? draft.custom?.[key] : draft.cvJob[key as keyof CvDraft['cvJob']];
}

export function useCvAnswerReview({ kind, userId, layoutVersion, layoutToken, programme, enabled, draft, currentDraft, sessionVersion }: {
  kind: LearnerKind;
  userId: string;
  layoutVersion: number | null;
  layoutToken: string | null;
  programme: string;
  enabled: boolean;
  draft: CvDraft;
  currentDraft: RefObject<CvDraft>;
  sessionVersion: RefObject<number>;
}) {
  const scope = JSON.stringify([kind, userId, layoutVersion, layoutToken, programme, enabled]);
  const activeScope = useRef(scope);
  activeScope.current = scope;
  const fields = useRef<Record<string, FieldReview>>({});
  const [fieldReviews, setFieldReviews] = useState(fields.current);
  const [finalReview, setFinalReview] = useState<{ scope: string; session: number; draft: CvDraft; result: CvAnswerReview }>();
  const session = sessionVersion.current;
  const currentFinal = finalReview?.scope === scope && finalReview.session === session ? finalReview : undefined;
  const updateField = useCallback((key: string, review: FieldReview) => {
    fields.current = { ...fields.current, [key]: review };
    setFieldReviews(fields.current);
  }, []);

  const checkField = useCallback((key: string) => {
    if (!enabled) return;
    const snapshot = currentDraft.current;
    const session = sessionVersion.current;
    const answer = answerAt(snapshot, key);
    if (typeof answer !== 'string' || !answer.trim()) return;
    if (currentFinal?.result.reviewTokens?.[key] && answerAt(currentFinal.draft, key) === answer) return;
    const existing = fields.current[key];
    if (existing?.scope === scope && existing.session === session && existing.answer === answer &&
        (existing.pending || (existing.result && !existing.result.aiUnavailable))) return;

    const review: FieldReview = { scope, session, answer };
    const settle = (result?: CvAnswerReview) => {
      if (fields.current[key] === review && activeScope.current === scope && sessionVersion.current === session) {
        updateField(key, { scope, session, answer, result });
      }
    };
    review.pending = checkCvAnswers(kind, userId, snapshot, layoutVersion, layoutToken, { fieldKey: key })
      .then(settle, () => settle());
    updateField(key, review);
  }, [enabled, currentDraft, sessionVersion, kind, userId, layoutVersion, layoutToken, scope, currentFinal, updateField]);

  const reviewAll = useCallback(async () => {
    const snapshot = currentDraft.current;
    const session = sessionVersion.current;
    const matchingFields = () => Object.entries(fields.current).filter(([key, review]) =>
      review.scope === scope && review.session === session && review.answer === answerAt(snapshot, key));
    const ensureCurrent = () => {
      if (activeScope.current !== scope || sessionVersion.current !== session ||
          snapshot.cvJob !== currentDraft.current.cvJob || snapshot.custom !== currentDraft.current.custom) {
        throw new Error('Your answers changed during the check. Select Next to check them again.');
      }
    };

    const pending = matchingFields().flatMap(([, review]) => review.pending ? [review.pending] : []);
    if (pending.length) await Promise.all(pending);
    ensureCurrent();
    const previousTokens = currentFinal ? Object.entries(currentFinal.result.reviewTokens ?? {}).filter(([key]) =>
      answerAt(currentFinal.draft, key) === answerAt(snapshot, key)) : [];
    const reviewTokens = Object.fromEntries([...previousTokens, ...matchingFields().flatMap(([key, review]) =>
      review.result?.reviewToken ? [[key, review.result.reviewToken]] : [])]);
    const result = await checkCvAnswers(kind, userId, snapshot, layoutVersion, layoutToken, { reviewTokens });
    ensureCurrent();
    setFinalReview({ scope, session, draft: snapshot, result });
    return result;
  }, [currentDraft, sessionVersion, kind, userId, layoutVersion, layoutToken, scope, currentFinal]);

  const { feedback, checking } = useMemo(() => {
    const feedback: Record<string, CvAnswerFeedback> = {};
    const checking = new Set<string>();
    for (const [key, review] of Object.entries(fieldReviews)) {
      if (review.scope !== scope || review.session !== session || review.answer !== answerAt(draft, key)) continue;
      if (review.pending) checking.add(key);
      const result = review.result?.feedback[key];
      if (result) feedback[key] = result;
    }
    if (currentFinal) {
      for (const [key, result] of Object.entries(currentFinal.result.feedback)) {
        if (answerAt(currentFinal.draft, key) === answerAt(draft, key)) feedback[key] = result;
      }
    }
    return { feedback, checking };
  }, [currentFinal, draft, fieldReviews, scope, session]);

  return { checkField: enabled ? checkField : undefined, reviewAll, feedback, checking };
}
