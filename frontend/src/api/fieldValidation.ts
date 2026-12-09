/** Field details returned by a failed enrolment request. */
export class FieldValidationError extends Error {
  readonly fields: Record<string, string | string[]>;
  constructor(message: string, fields: Record<string, string | string[]>) {
    super(message);
    this.name = 'FieldValidationError';
    this.fields = fields;
  }
}

export function fieldValidationError(message: string, payload: unknown): Error {
  if (!payload || typeof payload !== 'object') return new Error(message);
  const data = payload as Record<string, unknown>;
  const raw = data.fields ?? data.field_errors ?? data.errors;
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return new Error(message);
  const fields: Record<string, string | string[]> = {};
  for (const [key, value] of Object.entries(raw)) {
    if (typeof value === 'string' || (Array.isArray(value) && value.every((part) => typeof part === 'string')))
      fields[key] = value as string | string[];
  }
  return Object.keys(fields).length ? new FieldValidationError(message, fields) : new Error(message);
}
