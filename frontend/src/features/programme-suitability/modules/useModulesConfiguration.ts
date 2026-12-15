import { useEffect, useRef, useState } from 'react';
import type { LearnerKind } from '@/api/extendedIlr';
import { getModules } from './api';
import type { ModulesState, ModuleSelectionCommit } from './configuration';

export function useModulesConfiguration(kind: LearnerKind, id: string, confirmed: boolean, publicationVersion?: number | null, refreshOnReturn = true, confirmedProgramme?: string) {
  const [snapshot, setSnapshot] = useState<{ key: string; data: ModulesState } | null>(null);
  const [error, setError] = useState('');
  const [attempt, retry] = useState(0);
  const key = JSON.stringify([kind, id, publicationVersion, confirmedProgramme]);
  const initialRead = useRef<{ key: string; promise: Promise<ModulesState> } | null>(null);
  useEffect(() => {
    if (!confirmed) { initialRead.current = null; return; }
    let active = true;
    let requestNumber = 0;
    setError('');
    const refresh = (initial = false) => {
      if (document.visibilityState === 'hidden') return;
      const request = ++requestNumber;
      const requestKey = `${key}:${attempt}:${refreshOnReturn}`;
      if (initial && initialRead.current?.key !== requestKey) initialRead.current = { key: requestKey, promise: getModules(kind, id) };
      const pending = initial ? initialRead.current!.promise : getModules(kind, id);
      pending.then((data) => { if (active && request === requestNumber) {
        setSnapshot((previous) => previous?.key === key && (previous.data.selectionRevision ?? 0) > (data.selectionRevision ?? 0) ? previous : { key, data }); setError('');
      } })
        .catch((e: Error) => { if (active && request === requestNumber) setError(e.message); });
    };
    refresh(true);
    const refreshOnFocus = () => refresh();
    if (refreshOnReturn) {
      window.addEventListener('focus', refreshOnFocus);
      document.addEventListener('visibilitychange', refreshOnFocus);
    }
    return () => { active = false; window.removeEventListener('focus', refreshOnFocus); document.removeEventListener('visibilitychange', refreshOnFocus); };
  }, [kind, id, key, confirmed, attempt, refreshOnReturn]);
  return { data: snapshot?.key === key ? snapshot.data : null, error, retry: () => retry((n) => n + 1),
    acceptSaved: (result: ModuleSelectionCommit) => setSnapshot((previous) => previous?.key === key && (previous.data.selectionRevision ?? 0) <= result.selectionRevision ? { key,
      data: { ...previous.data, savedSelection: result.selection, selectionRevision: result.selectionRevision,
        selectionComplete: result.selectionComplete, curriculumCoverage: undefined, curriculumContext: undefined } } : previous) };
}

export type ModulesController = ReturnType<typeof useModulesConfiguration>;
