import { useContext, useEffect } from 'react';
import { UNSAFE_NavigationContext } from 'react-router-dom';

export const UNSAVED_ASSESSMENT_MESSAGE = 'Your assessment answers have not been submitted. Leave and discard these answers?';

/** BrowserRouter-compatible protection while the modal owns unsaved answers. */
export function useUnsavedAssessment(dirty: boolean) {
  const routing = useContext(UNSAFE_NavigationContext);
  useEffect(() => {
    if (!dirty) return;
    const unload = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
    const navigator = routing?.navigator;
    const push = navigator?.push;
    const replace = navigator?.replace;
    const go = navigator?.go;
    let approvedPop = false;
    if (navigator && push && replace && go) {
      navigator.push = (...args) => { if (window.confirm(UNSAVED_ASSESSMENT_MESSAGE)) push.apply(navigator, args); };
      navigator.replace = (...args) => { if (window.confirm(UNSAVED_ASSESSMENT_MESSAGE)) replace.apply(navigator, args); };
      navigator.go = (...args) => { if (window.confirm(UNSAVED_ASSESSMENT_MESSAGE)) { approvedPop = true; go.apply(navigator, args); } };
    }
    const index = window.history.state?.idx;
    let restoring = false;
    const pop = (event: PopStateEvent) => {
      if (approvedPop) { approvedPop = false; return; }
      if (restoring) { restoring = false; return; }
      if (window.confirm(UNSAVED_ASSESSMENT_MESSAGE)) return;
      const target = event.state?.idx;
      if (typeof index === 'number' && typeof target === 'number' && index !== target) {
        event.stopImmediatePropagation(); restoring = true; window.history.go(index - target);
      }
    };
    window.addEventListener('beforeunload', unload);
    window.addEventListener('popstate', pop, true);
    return () => {
      window.removeEventListener('beforeunload', unload);
      window.removeEventListener('popstate', pop, true);
      if (navigator && push && replace && go) { navigator.push = push; navigator.replace = replace; navigator.go = go; }
    };
  }, [dirty, routing?.navigator]);
}
