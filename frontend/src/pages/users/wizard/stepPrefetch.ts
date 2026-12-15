/** Avoid competing with the current form on constrained devices and links. */
export function mayPrefetchWizardStep(): boolean {
  if (typeof navigator === 'undefined' || typeof document === 'undefined' || document.hidden) return false;
  const connection = (navigator as Navigator & {
    connection?: { saveData?: boolean; effectiveType?: string };
    deviceMemory?: number;
  }).connection;
  if (connection?.saveData || ['slow-2g', '2g'].includes(connection?.effectiveType ?? '')) return false;
  const memory = (navigator as Navigator & { deviceMemory?: number }).deviceMemory;
  return memory === undefined || memory > 2;
}

/** Only the published next step; the caller retains all progression gates. */
export function nextWizardStepSlug(steps: readonly { slug: string }[], currentIndex: number): string | null {
  return steps[currentIndex + 1]?.slug ?? null;
}
