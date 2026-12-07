import assert from "node:assert/strict";
import { test } from "node:test";

import {
  abOrder,
  choiceFromPick,
  filterPairs,
  hashString,
  pairCases,
  pairCategories,
  parseCompareQuery,
  parsePick,
  pickFromChoice,
  seededShuffle,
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
  assert.deepEqual([...once].sort((a, b) => a - b), items);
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
  });
  const prefs = [{ choice: "tie" }, { choice: "candidate" }, { choice: "candidate" }] as Preference[];
  assert.deepEqual(tallyPreferences(prefs), { baseline: 0, candidate: 2, tie: 1 });
});
