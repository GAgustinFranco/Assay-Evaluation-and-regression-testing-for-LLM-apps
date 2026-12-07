// Small helpers shared by server actions and their forms.
import type { RowError } from "./api/errors.ts";

/** What every form's server action returns; `message` reports success. */
export interface FormState {
  error: string | null;
  message: string | null;
  rowErrors: RowError[];
}

export const INITIAL_FORM_STATE: FormState = { error: null, message: null, rowErrors: [] };

export function failure(error: string, rowErrors: RowError[] = []): FormState {
  return { error, message: null, rowErrors };
}

export function success(message: string): FormState {
  return { error: null, message, rowErrors: [] };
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
