import assert from "node:assert/strict";
import { test } from "node:test";

import { CHART_GROUPS, formatMetricValue, metricBars, toMetricBar, type Metric } from "./charts.ts";

function metric(name: string, mean: number, ci_low: number, ci_high: number): Metric {
  return { name, mean, ci_low, ci_high, n_cases: 10, n_values: 30, std: 0.1, within_case_std: 0 };
}

test("a bar carries the distance from the mean to each CI end", () => {
  const bar = toMetricBar(metric("judge_score", 0.7, 0.6, 0.85));
  assert.equal(bar.label, "Judge score");
  assert.equal(bar.mean, 0.7);
  assert.ok(Math.abs(bar.error[0] - 0.1) < 1e-9);
  assert.ok(Math.abs(bar.error[1] - 0.15) < 1e-9);
});

test("error offsets are never negative", () => {
  assert.deepEqual(toMetricBar(metric("x", 0.5, 0.51, 0.49)).error, [0, 0]);
});

test("bars follow the group order and skip missing metrics", () => {
  const metrics = [metric("latency_ms", 120, 100, 140), metric("checks_pass_rate", 0.5, 0.2, 0.8)];
  const quality = CHART_GROUPS.find((group) => group.id === "quality")!;
  assert.deepEqual(
    metricBars(metrics, quality.metrics).map((bar) => bar.name),
    ["checks_pass_rate"], // no judge configured
  );
  assert.deepEqual(metricBars([], quality.metrics), []);
});

test("RAG metrics are part of the quality group, with readable names", () => {
  const quality = CHART_GROUPS.find((group) => group.id === "quality")!;
  const metrics = [metric("faithfulness", 0.9, 0.8, 1), metric("judge_score", 0.7, 0.6, 0.8)];
  assert.deepEqual(
    metricBars(metrics, quality.metrics).map((bar) => bar.label),
    ["Judge score", "Faithfulness"],
  );
});

test("values are formatted per unit", () => {
  assert.equal(formatMetricValue("latency_ms", 123.6), "124 ms");
  assert.equal(formatMetricValue("cost_usd", 0), "$0.00");
  assert.equal(formatMetricValue("cost_usd", 0.00042), "$0.00042");
  assert.equal(formatMetricValue("judge_score", 0.5), "0.500");
});
