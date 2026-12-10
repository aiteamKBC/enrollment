import { afterEach, describe, expect, it, vi } from 'vitest';
import { focusFirstInvalid } from '../validationFocus';

afterEach(() => { document.body.innerHTML = ''; });

describe('focusFirstInvalid', () => {
  it('opens disclosures and focuses the first invalid control in DOM order', () => {
    document.body.innerHTML = '<div id="step"><details><summary>Section</summary><input id="first" aria-invalid="true"></details><input id="second" aria-invalid="true"></div>';
    const step = document.getElementById('step')!;
    const first = document.getElementById('first')!;
    first.scrollIntoView = vi.fn();

    expect(focusFirstInvalid(step)).toBe(true);
    expect(step.querySelector('details')).toHaveAttribute('open');
    expect(document.activeElement).toBe(first);
    expect(first.scrollIntoView).toHaveBeenCalledWith({ block: 'center', behavior: 'smooth' });
  });

  it('skips disabled invalid controls', () => {
    document.body.innerHTML = '<div id="step"><input aria-invalid="true" disabled><button id="next" aria-invalid="true">Answer</button></div>';
    const step = document.getElementById('step')!;
    expect(focusFirstInvalid(step)).toBe(true);
    expect(document.activeElement).toBe(document.getElementById('next'));
  });
});
