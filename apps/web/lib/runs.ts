// Pure helpers for the runs pages: form parsing, progress and result filtering.
import type { Schemas } from "./api/client.ts";

export type Run = Schemas["RunOut"];
export type RunResult = Schemas["ResultOut"];
export type RunCreateBody = Schemas["RunCreate"];

const TERMINAL = new Set<Run["status"]>(["completed", "failed", "cancelled"]);

/** A finished run never changes again, so the page can stop polling. */
export function isTerminal(status: Run["status"]): boolean {
  return TERMINAL.has(status);
}

export interface Progress {
  stored: number;
  failed: number;
  expected: number;
  percent: number; // 0–100, rounded down so 100 only shows when everything is stored
}

/** Each case runs `repetitions` times, so a run expects total_cases * repetitions results. */
export function runProgress(run: Pick<Run, "done_cases" | "failed_cases" | "total_cases" | "repetitions">): Progress {
  const expected = run.total_cases * run.repetitions;
  const stored = run.done_cases ?? 0;
  const percent = expected === 0 ? 100 : Math.min(100, Math.floor((stored / expected) * 100));
  return { stored, failed: run.failed_cases ?? 0, expected, percent };
}

/** Widths (0–100, % of expected) of the progress bar's two fills: results that succeeded and failed ones. */
export function progressSegments(progress: Progress): { ok: number; failed: number } {
  if (progress.expected === 0) return { ok: 100, failed: 0 };
  const scale = (count: number) => (Math.max(0, count) / progress.expected) * 100;
  // `failed` is a subset of `stored`; cap both so the bar never overflows its track.
  const failed = Math.min(100, scale(progress.failed));
  const ok = Math.min(100 - failed, scale(progress.stored - progress.failed));
  return { ok, failed };
}

/** Form values for the "new run" form; empty strings mean "use the default". */
export interface RunFormValues {
  dataset_id: string;
  dataset_version: string;
  prompt_id: string;
  prompt_version: string;
  model: string;
  temperature: string;
  repetitions: string;
  rubric_id: string;
}

export type ParsedRunForm = { ok: true; body: RunCreateBody } | { ok: false; error: string };

function optionalInt(value: string, min: number, max: number): number | null | undefined {
  if (value === "") return undefined; // not given: the API picks its default
  if (!/^\d+$/.test(value)) return null; // invalid
  const number = Number(value);
  return number >= min && number <= max ? number : null;
}

/** Validates the form the same way the API does, so most mistakes never leave the server. */
export function parseRunForm(values: RunFormValues): ParsedRunForm {
  if (!values.dataset_id) return { ok: false, error: "Choose a dataset." };
  if (!values.prompt_id) return { ok: false, error: "Choose a prompt." };
  const datasetVersion = optionalInt(values.dataset_version, 1, Number.MAX_SAFE_INTEGER);
  const promptVersion = optionalInt(values.prompt_version, 1, Number.MAX_SAFE_INTEGER);
  if (datasetVersion === null || promptVersion === null) {
    return { ok: false, error: "Versions must be whole numbers starting at 1." };
  }
  const repetitions = optionalInt(values.repetitions, 1, 20);
  if (repetitions === null) return { ok: false, error: "Repetitions must be between 1 and 20." };
  const temperature = values.temperature === "" ? 0 : Number(values.temperature);
  if (!Number.isFinite(temperature) || temperature < 0 || temperature > 2) {
    return { ok: false, error: "Temperature must be between 0 and 2." };
  }
  const body: RunCreateBody = {
    dataset_id: values.dataset_id,
    prompt_id: values.prompt_id,
    temperature,
    repetitions: repetitions ?? 1,
    // The web form only starts plain model runs; these are the API defaults for that target.
    target: "llm",
    rag_k: 5,
    rag_max_retries: 2,
  };
  if (datasetVersion !== undefined) body.dataset_version = datasetVersion;
  if (promptVersion !== undefined) body.prompt_version = promptVersion;
  if (values.model) body.model = values.model;
  if (values.rubric_id) body.rubric_id = values.rubric_id;
  return { ok: true, body };
}

/** "completed"/"failed" are the generation status; "checks_failed" = generated but a check failed. */
export const RESULT_STATUSES = ["completed", "failed", "checks_failed"] as const;
export type ResultStatusFilter = (typeof RESULT_STATUSES)[number];

export interface ResultFilter {
  category: string | null;
  status: ResultStatusFilter | null;
}

type QueryValue = string | string[] | undefined;

function first(value: QueryValue): string {
  return (Array.isArray(value) ? value[0] : value) ?? "";
}

/** Reads `?category=...&status=...`; unknown statuses are ignored instead of hiding everything. */
export function parseResultFilter(query: { category?: QueryValue; status?: QueryValue }): ResultFilter {
  const category = first(query.category);
  const status = first(query.status);
  return {
    category: category || null,
    status: (RESULT_STATUSES as readonly string[]).includes(status) ? (status as ResultStatusFilter) : null,
  };
}

function matchesStatus(result: RunResult, status: ResultStatusFilter): boolean {
  if (status === "checks_failed") return result.status === "completed" && result.checks_passed === false;
  return result.status === status;
}

export function filterResults(results: RunResult[], filter: ResultFilter): RunResult[] {
  return results.filter(
    (result) =>
      (filter.category === null || result.category === filter.category) &&
      (filter.status === null || matchesStatus(result, filter.status)),
  );
}

/** Sorted distinct categories, for the filter's <select>. */
export function resultCategories(results: RunResult[]): string[] {
  return [...new Set(results.map((result) => result.category ?? "").filter(Boolean))].sort();
}
