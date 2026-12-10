/** Reveal and focus the first invalid control in rendered (layout) order. */
export function focusFirstInvalid(container: HTMLElement | null): boolean {
  if (!container) return false;
  const invalid = Array.from(container.querySelectorAll<HTMLElement>('[aria-invalid="true"]'));
  const first = invalid.find((field) => !field.hasAttribute('disabled'));
  if (!first) return false;

  // Native disclosure panels may contain the first error. Open them from the
  // outside in before scrolling, so the target has a real position on screen.
  const panels: HTMLDetailsElement[] = [];
  for (let parent = first.parentElement; parent && parent !== container; parent = parent.parentElement) {
    if (parent instanceof HTMLDetailsElement) panels.unshift(parent);
  }
  panels.forEach((panel) => { panel.open = true; });
  first.scrollIntoView?.({ block: 'center', behavior: 'smooth' });
  first.focus({ preventScroll: true });
  return true;
}
