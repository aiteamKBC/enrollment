import { useCallback, useEffect, useRef, useState } from 'react';
import type { RagLevel } from '../../types';
import { RadarResultError } from '../RadarNavigation';

type Ratings = Record<string, RagLevel>;
type Pending = { scope: string; ratings: Ratings; error?: string; resultFailed?: boolean };
const DEBOUNCE_MS = 120;
const EMPTY: Ratings = {};

/** Coalesce confirmations and serialize each snapshot through the same writer. */
export function useRadarAutosave(scope: string, save: (ratings: Ratings) => Promise<void>) {
  const [job, setJob] = useState<Pending>();
  const [savingScope, setSavingScope] = useState<string>();
  const latest = useRef<Pending | undefined>(undefined);
  const currentScope = useRef(scope);
  currentScope.current = scope;
  const writer = useRef(save);
  writer.current = save;
  const inFlight = useRef<{ scope: string; promise: Promise<void> } | undefined>(undefined);
  const timer = useRef<number | undefined>(undefined);
  const pending = job?.scope === scope ? job : undefined;

  const update = useCallback((value: Pending | undefined) => {
    latest.current = value;
    setJob(value);
  }, []);

  const saveNext = useCallback(() => {
    if (inFlight.current?.scope === scope) return inFlight.current.promise;
    const batch = latest.current;
    if (batch?.scope !== scope) return Promise.resolve();
    const saveBatch = writer.current;
    setSavingScope(scope);
    if (batch.error) update({ ...batch, error: undefined });
    const promise = Promise.resolve().then(() => saveBatch(batch.ratings)).then(() => {
      const current = latest.current;
      if (current?.scope !== scope || currentScope.current !== scope) return;
      const ratings = Object.fromEntries(Object.entries(current.ratings).filter(([id, level]) => batch.ratings[id] !== level));
      update(Object.keys(ratings).length ? { scope, ratings } : undefined);
    }).catch((reason: unknown) => {
      const current = latest.current;
      if (current?.scope === scope && currentScope.current === scope) update({ ...current,
        error: reason instanceof Error ? reason.message : 'Please try again.',
        resultFailed: reason instanceof RadarResultError });
      throw reason;
    }).finally(() => {
      if (inFlight.current?.promise === promise) inFlight.current = undefined;
      setSavingScope(current => current === scope ? undefined : current);
    });
    inFlight.current = { scope, promise };
    return promise;
  }, [scope, update]);

  const flush = useCallback(async () => {
    while (currentScope.current === scope && latest.current?.scope === scope) {
      window.clearTimeout(timer.current);
      await saveNext();
    }
    if (currentScope.current !== scope) throw new Error('The active Skills Radar changed.');
  }, [scope, saveNext]);

  useEffect(() => {
    if (!pending || pending.error || savingScope === scope) return;
    timer.current = window.setTimeout(() => { void saveNext().catch(() => {}); }, DEBOUNCE_MS);
    return () => window.clearTimeout(timer.current);
  }, [pending, savingScope, scope, saveNext]);

  useEffect(() => () => {
    if (currentScope.current === scope && latest.current?.scope === scope && !latest.current.error) {
      void flush().catch(() => {});
    }
  }, [scope, flush]);

  return {
    ratings: pending?.ratings ?? EMPTY,
    pending: Boolean(pending),
    error: pending?.error,
    resultFailed: pending?.resultFailed,
    confirm: (id: string, level: RagLevel) => update({ scope,
      ratings: { ...(latest.current?.scope === scope ? latest.current.ratings : {}), [id]: level } }),
    flush,
    retry: () => { void flush().catch(() => {}); },
    discard: () => {
      if (latest.current?.scope === scope && latest.current.error && !latest.current.resultFailed) update(undefined);
    },
  };
}
