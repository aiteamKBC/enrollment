import { createContext } from 'react';

export class RadarResultError extends Error {}

export const RadarNavigationContext = createContext<((prepare: () => Promise<void>) => () => void) | null>(null);
