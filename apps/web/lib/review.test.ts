import assert from "node:assert/strict";
import { test } from "node:test";

import {
  allocateQuotas,
  buildReviewQueue,
  currentItem,
  isBorderline,
  lastSaved,
  nextUnlabelled,
  parseLabel,
  parseReviewQuery,
  reviewHref,
  shortcutFor,
  toReviewItem,
  type HumanLabelValue,
} from "./review.ts";
import type { RunResult } from "./runs.ts";

function result(overrides: Partial<RunResult>): RunResult {
  return {
    id: "r",
    case_id: "c",
    case_key: "k",
    category: "general",
    expected_answer: "expected",
    status: "completed",
    checks_passed: null,
    repetition: 0,
    input: "Q",
    output: "out",
    judge_score: 1,
    judge_attempts: 1,
    judge_error: null,
    ...overrides,
  } as RunResult;
}

test("borderline: partial judge scores, low-confidence verdicts and checks-vs-judge disagreement", () => {
  assert.equal(isBorderline(result({ judge_score: 0.5 })), true);
  assert.equal(isBorderline(result({ judge_score: 0.9 })), false);
  assert.equal(isBorderline(result({ judge_score: 0.1 })), false);
  assert.equal(isBorderline(result({ judge_attempts: 2 })), true); // needed a repair retry
  assert.equal(isBorderline(result({ judge_score: null, judge_error: "bad json" })), true);
  assert.equal(isBorderline(result({ judge_score: 0.9, checks_passed: false })), true);
  assert.equal(isBorderline(result({ judge_score: 0.1, checks_passed: true })), true);
  assert.equal(isBorderline(result({ judge_score: null, judge_attempts: 0 })), false); // no judge
});

test("quotas are proportional, give every category a slot and never exceed a group", () => {
  assert.deepEqual(allocateQuotas([10, 10], 4), [2, 2]);
  assert.deepEqual(allocateQuotas([18, 1, 1], 5), [3, 1, 1]); // small categories still appear
  assert.deepEqual(allocateQuotas([3, 1], 10), [3, 1]); // fewer results than asked: take all
  assert.deepEqual(allocateQuotas([5, 5, 5], 2), [1, 1, 0]); // not enough room for one each
  assert.deepEqual(allocateQuotas([2, 8], 6), [1, 5]);
  for (const sizes of [
    [7, 3, 1],
    [1, 1, 1, 9],
    [4, 0, 6],
  ]) {
    for (let size = 0; size <= 12; size++) {
      const quotas = allocateQuotas(sizes, size);
      const total = sizes.reduce((a, b) => a + b, 0);
      assert.equal(
        quotas.reduce((a, b) => a + b, 0),
        Math.min(size, total),
      );
      quotas.forEach((quota, index) => assert.ok(quota <= sizes[index]));
    }
  }
});

function many(category: string, count: number, borderline: number): RunResult[] {
  return Array.from({ length: count }, (_, index) =>
    result({
      id: `${category}-${String(index).padStart(2, "0")}`,
      category,
      judge_score: index < borderline ? 0.5 : 1,
    }),
  );
}

test("the queue samples borderline results first but does not show them first", () => {
  const results = [...many("math", 12, 2), ...many("geo", 6, 1), ...many("art", 2, 0)];
  const queue = buildReviewQueue(results, 10, "run-1");
  assert.equal(queue.length, 10);
  const counts = new Map<string, number>();
  for (const item of queue) counts.set(item.category ?? "", (counts.get(item.category ?? "") ?? 0) + 1);
  assert.deepEqual(Object.fromEntries(counts), { art: 1, geo: 3, math: 6 });
  // All 3 are in the sample, but their place must not tell the reviewer what the judge thought.
  assert.equal(queue.filter((item) => isBorderline(item)).length, 3);
  const orders = ["run-1", "run-2", "run-3", "run-4"].map(
    (seed) =>
      buildReviewQueue(results, 10, seed)
        .slice(0, 3)
        .filter((item) => isBorderline(item)).length,
  );
  assert.ok(orders.some((leading) => leading < 3));
  assert.notEqual(queue[0].category, queue[1].category); // categories interleave
});

test("the queue is seeded: same input gives the same order, whatever the input order", () => {
  const results = [...many("math", 12, 2), ...many("geo", 6, 1)];
  const queue = buildReviewQueue(results, 8, "run-1").map((item) => item.id);
  assert.deepEqual(
    buildReviewQueue([...results].reverse(), 8, "run-1").map((item) => item.id),
    queue,
  );
  assert.notDeepEqual(
    buildReviewQueue(results, 8, "run-2").map((item) => item.id),
    queue,
  );
});

test("failed generations are not reviewable", () => {
  const queue = buildReviewQueue(
    [result({ id: "ok" }), result({ id: "failed", status: "failed", output: null })],
    5,
    "s",
  );
  assert.deepEqual(
    queue.map((item) => item.id),
    ["ok"],
  );
});

test("the reviewer view hides the judge score and checks", () => {
  const item = toReviewItem(result({ id: "r1", judge_score: 0.4, case_key: "q1", output: "Paris" }));
  assert.deepEqual(item, {
    resultId: "r1",
    caseKey: "q1",
    category: "general",
    repetition: 0,
    input: "Q",
    output: "Paris",
    expectedAnswer: "expected",
  });
  assert.equal(JSON.stringify(item).includes("0.4"), false);
});

test("current item: the requested one, else the first unlabelled, else none", () => {
  const queue = [result({ id: "a" }), result({ id: "b" }), result({ id: "c" })];
  const labelled = new Map<string, HumanLabelValue>([["a", "correct"]]);
  assert.equal(currentItem(queue, labelled, null)?.id, "b");
  assert.equal(currentItem(queue, labelled, "a")?.id, "a"); // revisit to re-label
  assert.equal(currentItem(queue, labelled, "not-in-queue")?.id, "b");
  const all = new Map<string, HumanLabelValue>(queue.map((item) => [item.id, "partial"]));
  assert.equal(currentItem(queue, all, null), null);
});

test("labels, keyboard shortcuts and query parsing", () => {
  assert.equal(parseLabel("partial"), "partial");
  assert.equal(parseLabel("great"), null);
  assert.deepEqual(["1", "2", "3", "4", "Enter", "p", "S", "Tab"].map(shortcutFor), [
    "correct",
    "partial",
    "incorrect",
    null,
    "save",
    "previous",
    "skip",
    null,
  ]);
  assert.deepEqual(parseReviewQuery({ run: "r1", size: "5", result: "x", retest: "1" }), {
    run: "r1",
    size: 5,
    result: "x",
    retest: true,
  });
  assert.deepEqual(parseReviewQuery({ size: "abc" }), {
    run: null,
    size: 20,
    result: null,
    retest: false,
  });
  assert.equal(parseReviewQuery({ size: "0" }).size, 20);
  assert.equal(parseReviewQuery({ size: "9999" }).size, 200);
});

test("after a label: the next output without one, wrapping to the start, else none", () => {
  const queue = [result({ id: "a" }), result({ id: "b" }), result({ id: "c" })];
  const labelled = new Map<string, HumanLabelValue>([["b", "correct"]]);
  assert.equal(nextUnlabelled(queue, labelled, "a")?.id, "c");
  assert.equal(nextUnlabelled(queue, labelled, "c")?.id, "a");
  labelled.set("a", "partial");
  assert.equal(nextUnlabelled(queue, labelled, "c"), null); // the one being saved does not count
});

test("the last saved label is the newest one of this queue", () => {
  const queue = [result({ id: "a" }), result({ id: "b" })];
  const label = (result_id: string, updated_at: string) => ({ result_id, updated_at, label: "correct" }) as const;
  assert.equal(lastSaved(queue, []), null);
  const labels = [
    label("a", "2026-12-20T10:00:00Z"),
    label("b", "2026-12-20T09:00:00Z"),
    label("x", "2026-12-21T09:00:00Z"),
  ];
  assert.equal(lastSaved(queue, labels as unknown as Parameters<typeof lastSaved>[1])?.result_id, "a");
});

test("review links keep the run, size and mode", () => {
  const query = { run: "r1", size: 5, result: "old", retest: true };
  assert.deepEqual(parseReviewQuery(Object.fromEntries(new URL(reviewHref(query, "r9"), "http://x").searchParams)), {
    ...query,
    result: "r9",
  });
  assert.equal(new URL(reviewHref(query), "http://x").searchParams.get("result"), null);
});
