// Pure helpers for the blind side-by-side comparator: pairing, seeded A/B order, filters, picks.
import type { Schemas } from "./api/client.ts";
import type { RunResult } from "./runs.ts";

export type PreferenceChoice = Schemas["PreferenceChoice"];
export type Preference = Schemas["PreferenceOut"];
export type Side = "baseline" | "candidate";
export type Pick = "A" | "B" | "tie";

/** One dataset case answered by both runs (every repetition, ordered). */
export interface CasePair {
  caseId: string;
  caseKey: string;
  category: string;
  input: string;
  baseline: RunResult[];
  candidate: RunResult[];
}

function byCase(results: RunResult[]): Map<string, RunResult[]> {
  const groups = new Map<string, RunResult[]>();
  for (const result of results) {
    const group = groups.get(result.case_id) ?? [];
    group.push(result);
    groups.set(result.case_id, group);
  }
  for (const group of groups.values()) group.sort((a, b) => a.repetition - b.repetition);
  return groups;
}

/** Cases present in both runs, sorted by case key (cases only one run has cannot be compared). */
export function pairCases(baseline: RunResult[], candidate: RunResult[]): CasePair[] {
  const base = byCase(baseline);
  const pairs: CasePair[] = [];
  for (const [caseId, cand] of byCase(candidate)) {
    const other = base.get(caseId);
    if (!other) continue;
    const first = cand[0];
    pairs.push({
      caseId,
      caseKey: first.case_key ?? "",
      category: first.category ?? "",
      input: first.input,
      baseline: other,
      candidate: cand,
    });
  }
  return pairs.sort((a, b) => a.caseKey.localeCompare(b.caseKey) || a.caseId.localeCompare(b.caseId));
}

/** FNV-1a: a tiny, stable 32-bit string hash (same input → same number, everywhere). */
export function hashString(text: string): number {
  let hash = 0x811c9dc5;
  for (let index = 0; index < text.length; index++) {
    hash ^= text.charCodeAt(index);
    hash = Math.imul(hash, 0x01000193) >>> 0;
  }
  return hash;
}

/** mulberry32: a seeded pseudo-random generator returning floats in [0, 1). */
export function seededRandom(seed: number): () => number {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let value = state;
    value = Math.imul(value ^ (value >>> 15), value | 1);
    value ^= value + Math.imul(value ^ (value >>> 7), value | 61);
    return ((value ^ (value >>> 14)) >>> 0) / 4294967296;
  };
}

/** Fisher–Yates with a seeded generator: a random-looking order that is the same on every render. */
export function seededShuffle<T>(items: readonly T[], seed: number): T[] {
  const copy = [...items];
  const random = seededRandom(seed);
  for (let index = copy.length - 1; index > 0; index--) {
    const other = Math.floor(random() * (index + 1));
    [copy[index], copy[other]] = [copy[other], copy[index]];
  }
  return copy;
}

/**
 * Which run is shown as "A" and which as "B" for a case. Seeded by the run pair and the case, so
 * it is random across cases but stable across reloads, and the server can recompute it when a
 * pick arrives (the browser never sends which side was which).
 */
export function abOrder(baselineId: string, candidateId: string, caseId: string): [Side, Side] {
  const seed = hashString(`${baselineId}:${candidateId}:${caseId}`);
  return seededShuffle<Side>(["baseline", "candidate"], seed) as [Side, Side];
}

/** A blind pick ("A is better") translated to the run it really refers to. */
export function choiceFromPick(pick: Pick, order: [Side, Side]): PreferenceChoice {
  if (pick === "tie") return "tie";
  return pick === "A" ? order[0] : order[1];
}

/** A stored choice shown back as A/B, so the page does not reveal the runs. */
export function pickFromChoice(choice: PreferenceChoice, order: [Side, Side]): Pick {
  if (choice === "tie") return "tie";
  return order[0] === choice ? "A" : "B";
}

export function parsePick(value: string): Pick | null {
  return value === "A" || value === "B" || value === "tie" ? value : null;
}

/** A side "failed" a case if any repetition failed to generate or failed a check. */
export function sideFailed(results: RunResult[]): boolean {
  return results.some((result) => result.status === "failed" || result.checks_passed === false);
}

export interface CompareFilter {
  category: string | null;
  failedOnly: boolean;
  unratedOnly: boolean;
}

type QueryValue = string | string[] | undefined;

function first(value: QueryValue): string {
  return (Array.isArray(value) ? value[0] : value) ?? "";
}

export interface CompareQuery extends CompareFilter {
  baseline: string | null;
  candidate: string | null;
}

/** Reads `?baseline=&candidate=&category=&failed=1&unrated=1`. */
export function parseCompareQuery(query: Record<string, QueryValue>): CompareQuery {
  return {
    baseline: first(query.baseline) || null,
    candidate: first(query.candidate) || null,
    category: first(query.category) || null,
    failedOnly: first(query.failed) === "1",
    unratedOnly: first(query.unrated) === "1",
  };
}

/** "Failed" keeps cases where either run failed, the ones most worth a human look. */
export function filterPairs(pairs: CasePair[], filter: CompareFilter, rated: ReadonlySet<string>): CasePair[] {
  return pairs.filter(
    (pair) =>
      (filter.category === null || pair.category === filter.category) &&
      (!filter.failedOnly || sideFailed(pair.baseline) || sideFailed(pair.candidate)) &&
      (!filter.unratedOnly || !rated.has(pair.caseId)),
  );
}

export function pairCategories(pairs: CasePair[]): string[] {
  return [...new Set(pairs.map((pair) => pair.category).filter(Boolean))].sort();
}

export interface PreferenceTally {
  baseline: number;
  candidate: number;
  tie: number;
}

export function tallyPreferences(preferences: Preference[]): PreferenceTally {
  const tally: PreferenceTally = { baseline: 0, candidate: 0, tie: 0 };
  for (const preference of preferences) tally[preference.choice]++;
  return tally;
}
