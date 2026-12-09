import assert from "node:assert/strict";
import { test } from "node:test";

import {
  differenceDomain,
  failureRate,
  formatInterval,
  formatValue,
  intervalGeometry,
  parseReport,
  type MetricComparison,
  type RunEntry,
} from "./case-study.ts";

test("parseReport accepts schema 1 and rejects missing, broken or foreign files", () => {
  const report = { schema_version: 1, runs: [], comparisons: [], findings: ["x"] };
  assert.deepEqual(parseReport(JSON.stringify(report)), report);
  assert.equal(parseReport(null), null);
  assert.equal(parseReport("{not json"), null);
  assert.equal(parseReport(JSON.stringify({ ...report, schema_version: 2 })), null);
  assert.equal(parseReport(JSON.stringify({ schema_version: 1 })), null);
});

test("values are shown in each metric's unit", () => {
  assert.equal(formatValue("judge_score", 0.6234), "0.62");
  assert.equal(formatValue("judge_score", 0.12, true), "+0.12");
  assert.equal(formatValue("judge_score", -0.12, true), "-0.12");
  assert.equal(formatValue("checks_pass_rate", 0.875), "88%");
  assert.equal(formatValue("latency_ms", 1530), "1.53 s");
  assert.equal(formatValue("judge_score", null), "—");
  assert.equal(formatInterval("judge_score", -0.05, 0.1, true), "[-0.05, +0.10]");
});

test("interval geometry maps values onto the track and marks zero", () => {
  assert.deepEqual(intervalGeometry(0.2, 0.6, 0.4, 0, 1), { left: 20, width: 40, point: 40, zero: null });
  const diff = intervalGeometry(-0.1, 0.3, 0.1, -0.5, 0.5);
  assert.equal(diff.zero, 50);
  assert.ok(Math.abs(diff.left - 40) < 1e-9 && Math.abs(diff.width - 40) < 1e-9);
  // Out-of-domain values are clamped to the track.
  assert.deepEqual(intervalGeometry(-2, 2, 0, 0, 1), { left: 0, width: 100, point: 0, zero: null });
});

test("difference domain is symmetric, tidy and never empty", () => {
  const comparison = (low: number, high: number): MetricComparison => ({
    n_cases: 10,
    baseline_mean: 0,
    candidate_mean: 0,
    difference: (low + high) / 2,
    ci_low: low,
    ci_high: high,
    significant: false,
  });
  assert.deepEqual(differenceDomain([comparison(-0.05, 0.32)]), [-0.4, 0.4]);
  assert.deepEqual(differenceDomain([]), [-0.1, 0.1]);
});

test("failure rate needs counts", () => {
  const run = { counts: { results: 200, failed: 10, judge_errors: 0, input_tokens: 0, output_tokens: 0 } };
  assert.equal(failureRate(run as RunEntry), 0.05);
  assert.equal(failureRate({ counts: null } as RunEntry), null);
});
