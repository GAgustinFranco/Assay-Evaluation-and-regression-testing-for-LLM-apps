import assert from "node:assert/strict";
import { test } from "node:test";

import {
  blindRunLabel,
  formatCount,
  formatDifference,
  formatDuration,
  formatMeasure,
  humanize,
  niceMax,
  runLabel,
} from "./format.ts";

test("identifiers become sentence-case text", () => {
  assert.equal(humanize("no_hallucination"), "No hallucination");
  assert.equal(humanize("pass"), "Pass");
  assert.equal(humanize(""), "");
});

test("durations show the two largest units", () => {
  const start = "2026-12-24T10:00:00Z";
  assert.equal(formatDuration(start, "2026-12-24T10:00:42Z"), "42s");
  assert.equal(formatDuration(start, "2026-12-24T10:04:05Z"), "4m 5s");
  assert.equal(formatDuration(start, "2026-12-24T12:41:14Z"), "2h 41m");
  assert.equal(formatDuration(start, "2026-12-29T10:00:00Z"), "5d 0h");
  assert.equal(formatDuration(start, start), "0s");
});

test("durations need both ends and never go negative", () => {
  assert.equal(formatDuration(null, "2026-12-24T10:00:00Z"), null);
  assert.equal(formatDuration("2026-12-24T10:00:00Z", null), null);
  assert.equal(formatDuration("2026-12-24T10:00:01Z", "2026-12-24T10:00:00Z"), "0s");
});

test("measures stay readable at the extremes", () => {
  assert.equal(formatCount(1234567), "1,234,567");
  assert.equal(formatMeasure("latency_ms", 1033.8), "1,034 ms");
  assert.equal(formatMeasure("latency_ms", 1204000), "1,204 s");
  assert.equal(formatMeasure("cost_usd", 0), "$0.00");
  assert.equal(formatMeasure("cost_usd", 0.0000012), "<$0.00001");
  assert.equal(formatMeasure("cost_usd", 98765.43), "$98,765.43");
  assert.equal(formatMeasure("judge_score", 0.5), "0.500");
});

test("axis ends round up to a readable number", () => {
  assert.equal(niceMax(1033.8), 2000);
  assert.equal(niceMax(1000), 1000);
  assert.equal(niceMax(0.6), 1);
  assert.equal(niceMax(21), 25);
  assert.equal(niceMax(0), 1);
});

test("run labels name the model, except for a blind task", () => {
  const run = { id: "a4f439b3-c602", model: "gemma3", created_at: "2026-12-20T10:00:00Z", status: "failed" } as const;
  assert.match(runLabel(run), /^gemma3, .+, a4f439b3, failed$/);
  assert.doesNotMatch(blindRunLabel(run), /gemma/);
});

test("differences always show their direction", () => {
  assert.ok(formatDifference("judge_score", 0.12).startsWith("+"));
  assert.ok(formatDifference("latency_ms", -340).startsWith("−"));
  assert.equal(formatDifference("latency_ms", 0), formatMeasure("latency_ms", 0));
  assert.equal(formatDifference("cost_usd", 0.000001), "<+$0.00001");
  assert.equal(formatDifference("cost_usd", -0.000001), ">−$0.00001");
});
