import assert from "node:assert/strict";
import { test } from "node:test";

import {
  filterCases,
  groupByCase,
  paginate,
  passRate,
  runHref,
  runSpan,
  scoreByCategory,
  weakestFirst,
  weakestRepetition,
} from "./results.ts";
import type { RunResult } from "./runs.ts";

function result(key: string, repetition: number, extra: Partial<RunResult> = {}): RunResult {
  return {
    id: `${key}-${repetition}`,
    case_id: key,
    case_key: key,
    category: "billing",
    expected_answer: "",
    repetition,
    status: "completed",
    input: "",
    output: "ok",
    error: null,
    latency_ms: 100,
    cost_usd: 0,
    checks: [],
    checks_passed: null,
    judge_score: null,
    ...extra,
  } as RunResult;
}

const FAILED: Partial<RunResult> = { status: "failed", output: null, latency_ms: 0 };

test("repetitions of a case are grouped and sorted, whatever order they arrive in", () => {
  const cases = groupByCase([
    result("a", 1, { judge_score: 0.5, checks_passed: false }),
    result("b", 0),
    result("a", 0, { judge_score: 1, checks_passed: true }),
  ]);
  assert.deepEqual(cases.map((item) => item.key), ["a", "b"]);
  assert.deepEqual(cases[0]!.repetitions.map((item) => item.repetition), [0, 1]);
  assert.equal(cases[0]!.score, 0.75);
  assert.equal(passRate(cases[0]!), 0.5);
  assert.equal(cases[1]!.score, null);
  assert.equal(passRate(cases[1]!), null);
});

test("a failed generation is counted but never averaged in", () => {
  const [item] = groupByCase([result("a", 0, { judge_score: 0.8 }), result("a", 1, FAILED)]);
  assert.equal(item!.failed, 1);
  assert.equal(item!.score, 0.8);
  assert.equal(item!.latencyMs, 100);
  assert.equal(groupByCase([result("a", 0, FAILED)])[0]!.latencyMs, null);
});

test("weakest first: failures, low scores, failed checks, then natural key order", () => {
  const cases = groupByCase([
    result("kb-10", 0, { judge_score: 1 }),
    result("kb-9", 0, { judge_score: 1 }),
    result("unchecked", 0),
    result("checks", 0, { judge_score: 1, checks_passed: false }),
    result("low", 0, { judge_score: 0 }),
    result("broken", 0, FAILED),
  ]);
  assert.deepEqual(
    weakestFirst(cases).map((item) => item.key),
    ["broken", "low", "checks", "kb-9", "kb-10", "unchecked"],
  );
});

test("the preview shows the repetition that went worst", () => {
  const pick = (...results: RunResult[]) => weakestRepetition(groupByCase(results)[0]!).repetition;
  assert.equal(pick(result("a", 0, { judge_score: 1 }), result("a", 1, { judge_score: 0.3 })), 1);
  assert.equal(pick(result("a", 0, { judge_score: 0 }), result("a", 1, FAILED)), 1);
  assert.equal(pick(result("a", 0, { checks_passed: true }), result("a", 1, { checks_passed: false })), 1);
  assert.equal(pick(result("a", 0), result("a", 1)), 0);
});

test("filtering keeps every repetition of a matching case", () => {
  const cases = groupByCase([result("a", 0), result("a", 1, FAILED), result("b", 0)]);
  const shown = filterCases(cases, { category: null, status: "failed" });
  assert.deepEqual(shown.map((item) => item.repetitions.length), [2]);
  assert.equal(filterCases(cases, { category: "other", status: null }).length, 0);
});

test("category means average cases, not repetitions, and rank lowest first", () => {
  const cases = groupByCase([
    result("a", 0, { judge_score: 1 }),
    result("a", 1, { judge_score: 1 }),
    result("a", 2, { judge_score: 1 }),
    result("b", 0, { judge_score: 0 }),
    result("c", 0, { judge_score: 0.2, category: "shipping" }),
    result("d", 0, { judge_score: 0.9, category: "" }),
    result("e", 0, { category: "unscored" }),
  ]);
  assert.deepEqual(
    scoreByCategory(cases, (item) => item.score),
    [
      { category: "shipping", mean: 0.2, cases: 1 },
      { category: "billing", mean: 0.5, cases: 2 },
    ],
  );
});

test("pages are clamped to the ones that exist", () => {
  const items = [1, 2, 3, 4, 5];
  assert.deepEqual(paginate(items, "2", 2), { items: [3, 4], page: 2, pages: 3, from: 3, to: 4, total: 5 });
  assert.equal(paginate(items, "99", 2).page, 3);
  for (const query of [undefined, "", "x", "-1", "1.5"]) assert.equal(paginate(items, query, 2).page, 1);
  assert.deepEqual(paginate([], "3", 2), { items: [], page: 1, pages: 1, from: 0, to: 0, total: 0 });
});

test("run links carry only what is set and escape it", () => {
  assert.equal(runHref("r1"), "/runs/r1");
  assert.equal(runHref("r1", { category: "a&b", status: "failed", page: 1 }), "/runs/r1?category=a%26b&status=failed");
  assert.equal(runHref("r1", { category: null, page: 2 }), "/runs/r1?page=2");
});

test("a running run counts up to now, a finished one to its end", () => {
  const start = "2026-01-01T00:00:00.000Z";
  const now = Date.parse("2026-01-01T00:01:00.000Z");
  assert.deepEqual(runSpan({ status: "running", started_at: start, finished_at: null }, now), [start, "2026-01-01T00:01:00.000Z"]);
  assert.deepEqual(runSpan({ status: "cancelled", started_at: start, finished_at: null }, now), [start, null]);
});
