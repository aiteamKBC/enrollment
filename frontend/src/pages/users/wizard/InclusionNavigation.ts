import { createContext, useContext } from 'react';

/** Uses the wizard's normal Next path, including validation and saved answers. */
export const InclusionNextContext = createContext<(() => void) | null>(null);

export const useInclusionNext = () => useContext(InclusionNextContext);
