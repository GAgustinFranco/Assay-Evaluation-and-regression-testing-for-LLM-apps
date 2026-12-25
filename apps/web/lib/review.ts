// Pure helpers for the blind human review queue: borderline detection, a seeded stratified sample
// and the view a reviewer sees (which never contains the judge's score).
import type { Schemas } from "./api/client.ts";
import { hashString, seededShuffle } from "./compare.ts";
import type { RunResult } from "./runs.ts";

export type HumanLabelValue = Schemas["HumanLabelValue"];
export type HumanLabel = Schemas["LabelOut"];

export const LABELS: readonly HumanLabelValue[] = ["correct", "partial", "incorrect"];

export const DEFAULT_SAMPLE_SIZE = 20;
export const MAX_SAMPLE_SIZE = 200;

/** Judge scores in this band read as "partial": the cases where a judge and a human most often disagree. */
const PARTIAL_LOW = 1 / 3;
const PARTIAL_HIGH = 2 / 3;

/** Labels as shown on screen. */
export const LABEL_TEXT: Record<HumanLabelValue, string> = {
  correct: "Correct",
  partial: "Partial",
  incorrect: "Incorrect",
};

/**
 * A result most worth a human look: the judge said "partial", needed a repair retry or failed
 * (low confidence), or the deterministic checks disagree with a confident judge verdict.
 * Results without a judge verdict or checks are never borderline.
 */
export function isBorderline(result: RunResult): boolean {
  if (result.judge_error || result.judge_attempts > 1) return true;
  const score = result.judge_score;
  if (score === null || score === undefined) return false;
  if (score >= PARTIAL_LOW && score <= PARTIAL_HIGH) return true;
  if (result.checks_passed === false && score > PARTIAL_HIGH) return true;
  return result.checks_passed === true && score < PARTIAL_LOW;
}

/**
 * Split `size` across groups proportionally (largest remainder), giving every non-empty group at
 * least one slot when there is room for that, and never more than a group has.
 */
export function allocateQuotas(groupSizes: readonly number[], size: number): number[] {
  const total = groupSizes.reduce((sum, count) => sum + count, 0);
  if (size >= total) return [...groupSizes];
  const exact = groupSizes.map((count) => (count / total) * size);
  const quotas = exact.map((share) => Math.floor(share)); // never above a group's size
  if (size >= groupSizes.filter((count) => count > 0).length) {
    groupSizes.forEach((count, index) => {
      if (count > 0 && quotas[index] === 0) quotas[index] = 1;
    });
  }
  const sum = () => quotas.reduce((a, b) => a + b, 0);
  // The minimum-one bumps can overshoot: take back from the largest quotas.
  while (sum() > size) {
    const largest = quotas.indexOf(Math.max(...quotas));
    quotas[largest]--;
  }
  // Hand out what is left by largest remainder (ties: the bigger group), skipping full groups.
  const order = groupSizes
    .map((count, index) => ({
      index,
      count,
      remainder: exact[index] - Math.floor(exact[index]),
    }))
    .sort((a, b) => b.remainder - a.remainder || b.count - a.count || a.index - b.index);
  while (sum() < size) {
    for (const { index, count } of order) {
      if (sum() < size && quotas[index] < count) quotas[index]++;
    }
  }
  return quotas;
}

/** Take one item from each list in turn, so consecutive items come from different categories. */
function roundRobin<T>(lists: T[][]): T[] {
  const out: T[] = [];
  const longest = Math.max(0, ...lists.map((list) => list.length));
  for (let index = 0; index < longest; index++) {
    for (const list of lists) if (index < list.length) out.push(list[index]);
  }
  return out;
}

/**
 * The review queue: a sample of `size` results stratified by category (each category keeps its
 * share), with borderline results preferred inside each category. The queue is then shuffled inside each
 * category: a borderline result in a known place would tell the reviewer what the judge thought of it.
 * Only results with an output can be reviewed. Seeded, so the same run gives the same queue on
 * every render, and labelling does not reshuffle it.
 */
export function buildReviewQueue(results: readonly RunResult[], size: number, seed: string): RunResult[] {
  const reviewable = [...results]
    .filter((result) => result.status === "completed" && result.output !== null)
    .sort((a, b) => a.id.localeCompare(b.id)); // input order must not change the sample
  const byCategory = new Map<string, RunResult[]>();
  for (const result of reviewable) {
    const key = result.category ?? "";
    byCategory.set(key, [...(byCategory.get(key) ?? []), result]);
  }
  const categories = [...byCategory.keys()].sort();
  const ranked = categories.map((category) => {
    const group = byCategory.get(category) ?? [];
    const groupSeed = hashString(`${seed}:${category}`);
    return [
      ...seededShuffle(
        group.filter((result) => isBorderline(result)),
        groupSeed,
      ),
      ...seededShuffle(
        group.filter((result) => !isBorderline(result)),
        groupSeed,
      ),
    ];
  });
  const quotas = allocateQuotas(
    ranked.map((group) => group.length),
    size,
  );
  return roundRobin(
    ranked.map((group, index) =>
      seededShuffle(group.slice(0, quotas[index]), hashString(`${seed}:${categories[index]}:order`)),
    ),
  );
}

/** What the reviewer sees: no judge score, criteria or check results, so the label is independent. */
export interface ReviewItem {
  resultId: string;
  caseKey: string;
  category: string;
  repetition: number;
  input: string;
  output: string;
  expectedAnswer: string;
}

export function toReviewItem(result: RunResult): ReviewItem {
  return {
    resultId: result.id,
    caseKey: result.case_key ?? "",
    category: result.category ?? "",
    repetition: result.repetition,
    input: result.input,
    output: result.output ?? "",
    expectedAnswer: result.expected_answer ?? "",
  };
}

/** The item to show: the one asked for (if it is in the queue), else the first not yet labelled. */
export function currentItem(
  queue: readonly RunResult[],
  labelled: ReadonlyMap<string, HumanLabelValue>,
  requested: string | null,
): RunResult | null {
  if (requested) {
    const found = queue.find((result) => result.id === requested);
    if (found) return found;
  }
  return queue.find((result) => !labelled.has(result.id)) ?? null;
}

/** The next item without a label after `currentId`, going round once; null when no other is left. */
export function nextUnlabelled(
  queue: readonly RunResult[],
  labelled: ReadonlyMap<string, HumanLabelValue>,
  currentId: string,
): RunResult | null {
  const position = queue.findIndex((result) => result.id === currentId);
  const rest = [...queue.slice(position + 1), ...queue.slice(0, Math.max(0, position))];
  return rest.find((result) => !labelled.has(result.id)) ?? null;
}

/** The label saved last for a result of the queue, so a slip can be corrected. */
export function lastSaved(queue: readonly RunResult[], labels: readonly HumanLabel[]): HumanLabel | null {
  const inQueue = new Set(queue.map((result) => result.id));
  return labels
    .filter((label) => inQueue.has(label.result_id))
    .reduce<HumanLabel | null>(
      (last, label) => (last && Date.parse(last.updated_at) >= Date.parse(label.updated_at) ? last : label),
      null,
    );
}

export function parseLabel(value: string): HumanLabelValue | null {
  return (LABELS as readonly string[]).includes(value) ? (value as HumanLabelValue) : null;
}

/** Keyboard shortcuts of the review: 1 correct, 2 partial, 3 incorrect, Enter saves, P goes back, S skips. */
export function shortcutFor(key: string): HumanLabelValue | "save" | "previous" | "skip" | null {
  if (key === "Enter") return "save";
  if (key === "p" || key === "P") return "previous";
  if (key === "s" || key === "S") return "skip";
  return /^[1-3]$/.test(key) ? LABELS[Number(key) - 1] : null;
}

type QueryValue = string | string[] | undefined;

function first(value: QueryValue): string {
  return (Array.isArray(value) ? value[0] : value) ?? "";
}

export interface ReviewQuery {
  run: string | null;
  size: number;
  result: string | null;
  /** Test-retest mode: re-label a sample of results you already labelled. */
  retest: boolean;
}

/** Reads `?run=&size=&result=&retest=1`; a bad size falls back to the default, a huge one is capped. */
export function parseReviewQuery(query: Record<string, QueryValue>): ReviewQuery {
  const rawSize = first(query.size);
  const size =
    /^\d+$/.test(rawSize) && Number(rawSize) >= 1 ? Math.min(Number(rawSize), MAX_SAMPLE_SIZE) : DEFAULT_SAMPLE_SIZE;
  return {
    run: first(query.run) || null,
    size,
    result: first(query.result) || null,
    retest: first(query.retest) === "1",
  };
}

/** URL of a review queue, optionally at one of its results. */
export function reviewHref(query: Omit<ReviewQuery, "result">, result?: string | null): string {
  const params = new URLSearchParams({ run: query.run ?? "", size: String(query.size) });
  if (query.retest) params.set("retest", "1");
  if (result) params.set("result", result);
  return `/review?${params}`;
}
