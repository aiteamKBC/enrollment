import { describe, expect, it } from 'vitest';
import { fieldValidationError, FieldValidationError } from '@/api/fieldValidation';
import { activeServerEntries, serverFieldEntries } from '../backendValidation';
import { defaultLayout } from '../layout/resolve';
import type { WizardDraft } from '../../types';

describe('backend field validation', () => {
  it('maps server keys to published fields and clears only the changed value', () => {
    const draft = { personalDetails: { email: 'taken@example.com', dob: '2000-01-01' } } as WizardDraft;
    const error = fieldValidationError('Correct the highlighted answers', {
      fields: { 'pd.email': 'Email is already used', 'pd.dob': ['Enter a valid date'] },
    });
    expect(error).toBeInstanceOf(FieldValidationError);
    const entries = serverFieldEntries(error, draft, defaultLayout());
    expect(entries.map(({ stepIndex }) => stepIndex)).toEqual([2, 2]);
    expect(activeServerEntries(entries, draft)).toEqual([
      'Email — Email is already used', 'Date of Birth — Enter a valid date',
    ]);
    expect(activeServerEntries(entries, { ...draft, personalDetails: { ...draft.personalDetails, email: 'new@example.com' } }))
      .toEqual(['Date of Birth — Enter a valid date']);
  });
});
