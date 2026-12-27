/** The contact-number rule shared by Eligibility and the onboarding wizard. */
export const PHONE_RE = /^\+?[\d\s().-]{9,}$/;
export const digitsOf = (value: string) => value.replace(/\D/g, '');

export function phoneError(value: string): string {
  const trimmed = value.trim();
  if (!trimmed) return '';
  if (!PHONE_RE.test(trimmed)) return 'Enter a valid phone number, digits only';
  const digits = digitsOf(trimmed);
  return digits.length < 10 || digits.length > 15
    ? 'Enter a valid phone number (10–15 digits)' : '';
}
