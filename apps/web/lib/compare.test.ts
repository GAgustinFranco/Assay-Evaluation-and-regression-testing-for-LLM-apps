import assert from "node:assert/strict";
import { test } from "node:test";

import {
  abOrder,
  choiceFromPick,
  compareHref,
  filterPairs,
  groupAnswers,
  hashString,
  pairCases,
  pairCategories,
  parseCompareQuery,
  parsePick,
  pickFromChoice,
  readDifference,
  repetitionsLabel,
  seededShuffle,
  sharedRepetitions,
  tallyPreferences,
  type CasePair,
  type Preference,
} from "./compare.ts";
import type { RunResult } from "./runs.ts";

function result(overrides: Partial<RunResult>): RunResult {
  return {
    status: "completed",
    category: "general",
    checks_passed: true,
    repetition: 0,
    input: "Q",
    output: "out",
    ...overrides,
  } as RunResult;
}

test("pairs only cases both runs answered, repetitions ordered, sorted by case key", () => {
  const baseline = [
    result({ case_id: "c2", case_key: "b", repetition: 1, output: "b2" }),
    result({ case_id: "c2", case_key: "b", repetition: 0, output: "b1" }),
    result({ case_id: "c1", case_key: "a" }),
    result({ case_id: "only-baseline", case_key: "z" }),
  ];
  const candidate = [result({ case_id: "c2", case_key: "b" }), result({ case_id: "c1", case_key: "a" })];
  const pairs = pairCases(baseline, candidate);
  assert.deepEqual(
    pairs.map((pair) => pair.caseKey),
    ["a", "b"],
  );
  assert.deepEqual(
    pairs[1].baseline.map((r) => r.output),
    ["b1", "b2"],
  );
});

test("seeded shuffle is deterministic, a permutation, and varies with the seed", () => {
  const items = [1, 2, 3, 4, 5, 6, 7, 8];
  const once = seededShuffle(items, 42);
  assert.deepEqual(seededShuffle(items, 42), once);
  assert.deepEqual(
    [...once].sort((a, b) => a - b),
    items,
  );
  assert.deepEqual(items, [1, 2, 3, 4, 5, 6, 7, 8]); // input untouched
  assert.notDeepEqual(seededShuffle(items, 7), once);
  assert.equal(hashString("abc"), hashString("abc"));
  assert.notEqual(hashString("abc"), hashString("abd"));
});

test("A/B order is stable per case and both orders occur across cases", () => {
  const order = abOrder("base", "cand", "case-1");
  assert.deepEqual(abOrder("base", "cand", "case-1"), order);
  assert.deepEqual([...order].sort(), ["baseline", "candidate"]);
  const firsts = new Set(Array.from({ length: 40 }, (_, i) => abOrder("base", "cand", `case-${i}`)[0]));
  assert.deepEqual([...firsts].sort(), ["baseline", "candidate"]);
});

test("blind picks map to runs and back without leaking the order", () => {
  for (const order of [
    ["baseline", "candidate"],
    ["candidate", "baseline"],
  ] as const) {
    const mutable: ["baseline" | "candidate", "baseline" | "candidate"] = [order[0], order[1]];
    assert.equal(choiceFromPick("A", mutable), order[0]);
    assert.equal(choiceFromPick("B", mutable), order[1]);
    assert.equal(choiceFromPick("tie", mutable), "tie");
    for (const pick of ["A", "B", "tie"] as const) {
      assert.equal(pickFromChoice(choiceFromPick(pick, mutable), mutable), pick);
    }
  }
  assert.equal(parsePick("A"), "A");
  assert.equal(parsePick("baseline"), null);
});

test("filters by category, failed cases (either side) and unrated cases", () => {
  const pair = (caseId: string, category: string, failed: Partial<RunResult> = {}): CasePair => ({
    caseId,
    caseKey: caseId,
    category,
    input: "Q",
    baseline: [result({ case_id: caseId })],
    candidate: [result({ case_id: caseId, ...failed })],
  });
  const pairs = [
    pair("1", "math"),
    pair("2", "math", { status: "failed" }),
    pair("3", "geo", { checks_passed: false }),
    pair("4", "geo"),
  ];
  const none = { category: null, failedOnly: false, unratedOnly: false };
  const ids = (list: CasePair[]) => list.map((p) => p.caseId);
  assert.deepEqual(ids(filterPairs(pairs, none, new Set())), ["1", "2", "3", "4"]);
  assert.deepEqual(ids(filterPairs(pairs, { ...none, category: "math" }, new Set())), ["1", "2"]);
  assert.deepEqual(ids(filterPairs(pairs, { ...none, failedOnly: true }, new Set())), ["2", "3"]);
  assert.deepEqual(ids(filterPairs(pairs, { ...none, category: "geo", failedOnly: true }, new Set())), ["3"]);
  assert.deepEqual(ids(filterPairs(pairs, { ...none, unratedOnly: true }, new Set(["1", "3"]))), ["2", "4"]);
  assert.deepEqual(pairCategories(pairs), ["geo", "math"]);
});

test("query parsing and preference tally", () => {
  assert.deepEqual(parseCompareQuery({ baseline: "b", candidate: ["c", "x"], failed: "1", category: "" }), {
    baseline: "b",
    candidate: "c",
    category: null,
    failedOnly: true,
    unratedOnly: false,
    totals: false,
  });
  const prefs = [{ choice: "tie" }, { choice: "candidate" }, { choice: "candidate" }] as Preference[];
  assert.deepEqual(tallyPreferences(prefs), { baseline: 0, candidate: 2, tie: 1 });
});

test("equal answers are merged and failures carry no error text", () => {
  const results = [
    result({ output: "4" }),
    result({ output: "5" }),
    result({ output: "4" }),
    result({ output: "", status: "failed", error: "gemini: quota exceeded" }),
  ];
  assert.deepEqual(groupAnswers(results, 4), [
    { text: "4", repetitions: [1, 3] },
    { text: "5", repetitions: [2] },
    { text: null, repetitions: [4] },
  ]);
  assert.equal(groupAnswers(results, 1).length, 1);
});

test("only repetitions both runs have are shown, so the count does not tell them apart", () => {
  const pair = { baseline: [result({}), result({}), result({})], candidate: [result({})] } as CasePair;
  assert.equal(sharedRepetitions(pair), 1);
});

test("repetition labels", () => {
  assert.equal(repetitionsLabel([1, 2, 3], 3), "All 3 repetitions");
  assert.equal(repetitionsLabel([2], 3), "Repetition 2");
  assert.equal(repetitionsLabel([1, 3], 3), "Repetitions 1 and 3");
});

test("a difference reads by its interval and by which way is better", () => {
  const read = (name: string, difference: number, significant = true) =>
    readDifference({ name, difference, significant });
  assert.equal(read("judge_score", 0.2), "Candidate is better");
  assert.equal(read("judge_score", -0.2), "Candidate is worse");
  assert.equal(read("latency_ms", 200), "Candidate is worse");
  assert.equal(read("cost_usd", -0.1), "Candidate is better");
  assert.equal(read("judge_score", 0.2, false), "No clear difference");
});

test("compare links survive a round trip through the query", () => {
  const query = {
    baseline: "b",
    candidate: "c",
    category: "math & logic",
    failedOnly: true,
    unratedOnly: true,
    totals: true,
  };
  const url = new URL(compareHref({ ...query, page: 3 }), "http://x");
  assert.deepEqual(parseCompareQuery(Object.fromEntries(url.searchParams)), query);
  assert.equal(url.searchParams.get("page"), "3");
});
