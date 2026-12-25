// Small helpers shared by server actions and their forms.
import type { RowError } from "./api/errors.ts";

/** What every form's server action returns; `message` reports success. */
export interface FormState {
  error: string | null;
  message: string | null;
  rowErrors: RowError[];
  /** Messages for single fields, by input name; shown next to the field. */
  fieldErrors?: FieldErrors;
}

export type FieldErrors = Record<string, string>;

export const INITIAL_FORM_STATE: FormState = { error: null, message: null, rowErrors: [] };

export function failure(error: string, rowErrors: RowError[] = []): FormState {
  return { error, message: null, rowErrors };
}

export function success(message: string): FormState {
  return { error: null, message, rowErrors: [] };
}

/** Errors that belong to one or more fields: they are shown there, not under the button. */
export function fieldFailure(fieldErrors: FieldErrors): FormState {
  return { ...INITIAL_FORM_STATE, fieldErrors };
}

/** A failed save: a name that is already taken goes next to the name, anything else under the button. */
export function saveFailure(status: number, message: string, thing: string): FormState {
  if (status === 409 && /already exists/.test(message)) {
    return fieldFailure({ name: `This project already has a ${thing} with that name.` });
  }
  return failure(message);
}

/** The parts of the browser's ValidityState used below. */
type Validity = Partial<
  Pick<ValidityState, "badInput" | "rangeOverflow" | "rangeUnderflow" | "stepMismatch" | "tooLong" | "valueMissing">
>;

/**
 * What to do about an invalid field, for a noun such as "name" or "collection". The browser's own bubbles
 * come in its language, one at a time, and vanish; these stay next to the field.
 */
export function fieldProblem(
  noun: string,
  validity: Validity,
  limits: { min?: string; max?: string; type?: string } = {},
): string {
  const subject = noun.charAt(0).toUpperCase() + noun.slice(1);
  if (validity.badInput) return limits.type === "date" ? `${subject} must be a real date.` : `${subject} must be a number.`;
  if (validity.valueMissing) return `Enter a ${noun}.`;
  if (validity.rangeUnderflow || validity.rangeOverflow) {
    if (limits.min && limits.max) return `${subject} must be between ${limits.min} and ${limits.max}.`;
    return limits.min ? `${subject} must be ${limits.min} or more.` : `${subject} must be ${limits.max} or less.`;
  }
  if (validity.stepMismatch) return `${subject} must be a whole number.`;
  return `Check the ${noun}.`;
}

/** A trimmed text field ("" when missing or when it is a file). */
export function textField(formData: FormData, name: string): string {
  const value = formData.get(name);
  return typeof value === "string" ? value.trim() : "";
}

/** Holdout fraction as entered in percent (0–50); null when out of range or not a number. */
export function parseHoldoutPercent(value: string): number | null {
  if (value === "") return 0.2;
  const percent = Number(value);
  if (!Number.isFinite(percent) || percent < 0 || percent > 50) return null;
  return percent / 100;
}

/** A positive integer from a query-string value, else null (`?version=abc` is ignored). */
export function parseVersionParam(value: string | string[] | undefined): number | null {
  const raw = Array.isArray(value) ? value[0] : value;
  if (raw === undefined || !/^\d+$/.test(raw)) return null;
  const number = Number(raw);
  return number >= 1 ? number : null;
}
