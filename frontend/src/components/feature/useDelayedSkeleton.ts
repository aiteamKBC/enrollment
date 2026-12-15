import { useEffect, useState } from 'react';

/** Delay only the placeholder's appearance; successful content is never delayed. */
export function useDelayedSkeleton(loading: boolean, key: string, delay = 150): boolean {
  const [revealedKey, setRevealedKey] = useState('');
  useEffect(() => {
    if (!loading) {
      setRevealedKey('');
      return;
    }
    const timer = window.setTimeout(() => setRevealedKey(key), delay);
    return () => window.clearTimeout(timer);
  }, [loading, key, delay]);
  return loading && revealedKey === key;
}
