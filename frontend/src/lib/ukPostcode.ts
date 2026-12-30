const UK_POSTCODE = /^[A-Z]{1,2}[0-9][A-Z0-9]?[0-9][A-Z]{2}$/;

export const INVALID_POSTCODE = 'Enter a valid UK postcode.';

/** Uppercase without spaces so equivalent input uses the same lookup key. */
export const compactPostcode = (value: string) => value.replace(/\s+/g, '').toUpperCase();

export const isUkPostcode = (value: string) => UK_POSTCODE.test(compactPostcode(value));
