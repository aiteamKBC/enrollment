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

const UK_CONTACT_NUMBER = /^(?:01(?:1[3-8]\d{7}|[2-9]\d{8})|02[03489]\d{8}|03[0347]\d{8}|07[1-57-9]\d{8}|0800\d{6,7}|0808\d{7})$/;
// UK geographic areas with nine-digit national numbers, as listed in libphonenumber's GB fixed-line metadata.
const UK_SHORT_LANDLINE_AREAS = [
  '01204', '01208', '01254', '01276', '01297', '01298', '01363', '01364', '01384', '01386',
  '01404', '01420', '01460', '01461', '01480', '01488', '01524', '01527', '01562', '01566',
  '01606', '01629', '01635', '01647', '01659', '01695', '016977', '01726', '01744', '01750', '01768',
  '01827', '01837', '01884', '01900', '01905', '01935', '01946', '01949', '01963', '01995',
];
const UK_CONTACT_FORMAT = 'Enter a full UK phone number, including the area code for a landline. For an international number, include the country code.';

export function eligibilityPhoneError(value: string): string {
  const text = value.trim();
  if (!text) return '';
  if (!/^\+?[0-9\s().-]+$/.test(text)) return 'Use digits, spaces, brackets or hyphens. Put a + at the start for an international number.';

  const compact = text.replace(/[^0-9+]/g, '').replace(/^00/, '+');
  if (compact.startsWith('+') && !compact.startsWith('+44')) {
    return /^\+[1-9]\d{9,14}$/.test(compact) ? '' : 'Enter the full international number, including the country code.';
  }

  const national = `0${compact.replace(/^(?:\+440?|0)/, '')}`;
  if (UK_CONTACT_NUMBER.test(national) || (national.length === 10 && UK_SHORT_LANDLINE_AREAS.some(area => national.startsWith(area)))) return '';
  if (national.length <= 10) {
    return 'This number looks incomplete. Enter the full number, for example 07700 900982 or 020 7946 0123. The leading 0 is optional.';
  }
  return UK_CONTACT_FORMAT;
}
