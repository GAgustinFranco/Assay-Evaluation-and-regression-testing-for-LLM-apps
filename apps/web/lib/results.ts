// Pure helpers for the results of a run: grouped by case, ranked, averaged by category and split into pages.
import { filterResults, type ResultFilter, type Run, type RunResult } from "./runs.ts";

/** One dataset case with all its repetitions. The case is the unit the API's intervals are computed over. */
export interface CaseSummary {
  id: string;
  key: string;
  category: string;
  input: string;
  expected: string;
  repetitions: RunResult[];
  /** Repetitions whose generation failed; they have no score, checks, latency or cost. */
  failed: number;
  score: number | null;
  checksPassed: number;
  checksTotal: number;
  latencyMs: number | null;
  costUsd: number | null;
}

function mean(values: number[]): number | null {
  return values.length === 0 ? null : values.reduce((sum, value) => sum + value, 0) / values.length;
}

const isNumber = (value: number | null): value is number => value !== null;

/** Groups results by case, in the order each case first appears. */
export function groupByCase(results: RunResult[]): CaseSummary[] {
  const groups = new Map<string, RunResult[]>();
  for (const result of results) {
    const group = groups.get(result.case_id);
    if (group) group.push(result);
    else groups.set(result.case_id, [result]);
  }
  return [...groups.values()].map((group) => {
    const repetitions = group.toSorted((a, b) => a.repetition - b.repetition);
    const first = repetitions[0]!;
    const generated = repetitions.filter((result) => result.status === "completed");
    const checked = generated.filter((result) => result.checks_passed !== null);
    return {
      id: first.case_id,
      key: first.case_key,
      category: first.category,
      input: first.input,
      expected: first.expected_answer,
      repetitions,
      failed: repetitions.length - generated.length,
      score: mean(generated.map((result) => result.judge_score).filter(isNumber)),
      checksPassed: checked.filter((result) => result.checks_passed).length,
      checksTotal: checked.length,
      latencyMs: mean(generated.map((result) => result.latency_ms)),
      costUsd: mean(generated.map((result) => result.cost_usd)),
    };
  });
}

/** Share of checked repetitions that passed (0–1); null when nothing was checked. */
export function passRate(item: CaseSummary): number | null {
  return item.checksTotal === 0 ? null : item.checksPassed / item.checksTotal;
}

const KEY_ORDER = new Intl.Collator("en", { numeric: true }); // "kb-9" before "kb-10"

/** Cases that need a look come first: failed generations, then low scores, then failed checks. */
export function weakestFirst(cases: CaseSummary[]): CaseSummary[] {
  return cases.toSorted(
    (a, b) =>
      b.failed - a.failed ||
      (a.score ?? 2) - (b.score ?? 2) || // 2: above any score, so cases without one go last
      (passRate(a) ?? 2) - (passRate(b) ?? 2) ||
      KEY_ORDER.compare(a.key, b.key),
  );
}

/** The repetition worth previewing: a failed one, else the lowest score, else the first failed check. */
export function weakestRepetition(item: CaseSummary): RunResult {
  const rank = (result: RunResult) =>
    result.status === "failed" ? -1 : (result.judge_score ?? 1) + (result.checks_passed === false ? 0 : 0.001);
  return item.repetitions.reduce((weakest, result) => (rank(result) < rank(weakest) ? result : weakest));
}

/** Cases with at least one repetition that matches. A matching case keeps all its repetitions, for context. */
export function filterCases(cases: CaseSummary[], filter: ResultFilter): CaseSummary[] {
  return cases.filter((item) => filterResults(item.repetitions, filter).length > 0);
}

export interface CategoryScore {
  category: string;
  mean: number;
  cases: number;
}

/** Mean of the case means per category, lowest first: the same averaging the API uses for the whole run. */
export function scoreByCategory(cases: CaseSummary[], value: (item: CaseSummary) => number | null): CategoryScore[] {
  const groups = new Map<string, number[]>();
  for (const item of cases) {
    const score = value(item);
    if (score === null || !item.category) continue;
    groups.set(item.category, [...(groups.get(item.category) ?? []), score]);
  }
  return [...groups]
    .map(([category, scores]) => ({ category, mean: mean(scores) ?? 0, cases: scores.length }))
    .sort((a, b) => a.mean - b.mean || KEY_ORDER.compare(a.category, b.category));
}

export interface Page<T> {
  items: T[];
  page: number;
  pages: number;
  /** 1-based positions of the first and last item shown; both 0 when there are none. */
  from: number;
  to: number;
  total: number;
}

/** Slice for a `?page=` value. Anything invalid or out of range goes to the nearest real page. */
export function paginate<T>(items: T[], query: string | string[] | undefined, size: number): Page<T> {
  const pages = Math.max(1, Math.ceil(items.length / size));
  const wanted = Number(Array.isArray(query) ? query[0] : query);
  const page = Number.isInteger(wanted) ? Math.min(pages, Math.max(1, wanted)) : 1;
  const start = (page - 1) * size;
  const shown = items.slice(start, start + size);
  return { items: shown, page, pages, from: shown.length && start + 1, to: start + shown.length, total: items.length };
}

/** URL of a run page view. Filters and page live in the URL, so a view can be shared or reloaded. */
export function runHref(runId: string, view: Partial<ResultFilter> & { page?: number } = {}): string {
  const query = new URLSearchParams();
  if (view.category) query.set("category", view.category);
  if (view.status) query.set("status", view.status);
  if (view.page && view.page > 1) query.set("page", String(view.page));
  const text = query.toString();
  return `/runs/${runId}${text && `?${text}`}`;
}

/** Start and end for a run's duration: a run that is still going counts up to `now`. */
export function runSpan(run: Pick<Run, "status" | "started_at" | "finished_at">, now = Date.now()): [string | null, string | null] {
  return [run.started_at, run.status === "running" ? new Date(now).toISOString() : run.finished_at];
}
