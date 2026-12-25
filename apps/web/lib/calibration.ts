// Pure helpers for the calibration page (judge vs human, human test-retest) and the retest queue.
import type { Schemas } from "./api/client.ts";
import { hashString, seededShuffle } from "./compare.ts";
import type { HumanLabel } from "./review.ts";
import type { RunResult } from "./runs.ts";

export type Calibration = Schemas["CalibrationOut"];
export type VersionCalibration = Schemas["VersionCalibration"];
export type Agreement = Schemas["AgreementOut"];

export function formatPercent(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : `${(value * 100).toFixed(1)}%`;
}

export function formatKappa(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : value.toFixed(2).replace("-", "−");
}

/** The usual Landis & Koch reading of kappa; a rule of thumb, not a statistical test. */
export function kappaBand(kappa: number | null | undefined): string {
  if (kappa === null || kappa === undefined) return "undefined";
  if (kappa < 0) return "worse than chance";
  if (kappa === 0) return "no better than chance";
  if (kappa <= 0.2) return "slight";
  if (kappa <= 0.4) return "fair";
  if (kappa <= 0.6) return "moderate";
  if (kappa <= 0.8) return "substantial";
  return "almost perfect";
}

/** Pairs on the diagonal: how many times both gave the same label. */
export function agreed(matrix: readonly (readonly number[])[]): number {
  return matrix.reduce((sum, row, index) => sum + (row[index] ?? 0), 0);
}

export const rowTotal = (row: readonly number[]): number => row.reduce((sum, count) => sum + count, 0);

/** The version to detail: the one asked for, else the newest with judge-vs-human pairs, else the newest. */
export function selectVersion(
  versions: readonly VersionCalibration[],
  requested: number | null,
): VersionCalibration | null {
  const asked = versions.find((version) => version.version === requested);
  return asked ?? versions.find((version) => version.judge_vs_human.n > 0) ?? versions[0] ?? null;
}

/** Share of the row (0..1) in one cell: how often each true class was read as each other class. */
export function rowShare(matrix: readonly (readonly number[])[], row: number, column: number): number {
  const total = rowTotal(matrix[row]);
  return total === 0 ? 0 : matrix[row][column] / total;
}

/**
 * The test-retest queue: a seeded sample of results the user already labelled (first pass), in an
 * order unrelated to the review queue so they are less likely to remember their first answer.
 */
export function buildRetestQueue(
  results: readonly RunResult[],
  labels: readonly HumanLabel[],
  size: number,
  seed: string,
): RunResult[] {
  const labelled = new Set(labels.filter((label) => !label.is_retest).map((label) => label.result_id));
  const eligible = results.filter((result) => labelled.has(result.id)).sort((a, b) => a.id.localeCompare(b.id));
  return seededShuffle(eligible, hashString(`${seed}:retest`)).slice(0, size);
}

type QueryValue = string | string[] | undefined;

function first(value: QueryValue): string {
  return (Array.isArray(value) ? value[0] : value) ?? "";
}

export interface CalibrationQuery {
  rubric: string | null;
  version: number | null;
}

export function parseCalibrationQuery(query: Record<string, QueryValue>): CalibrationQuery {
  const version = first(query.version);
  return {
    rubric: first(query.rubric) || null,
    version: /^\d+$/.test(version) ? Number(version) : null,
  };
}
