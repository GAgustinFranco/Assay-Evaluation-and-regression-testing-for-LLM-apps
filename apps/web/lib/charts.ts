// Shapes run metrics (mean + bootstrap CI from the API) into the rows of the metrics table.
import type { Schemas } from "./api/client.ts";

export type Metric = Schemas["MetricOut"];

/** One bar: the mean, plus the distance down/up to the CI ends (Recharts' ErrorBar format). */
export interface MetricBar {
  name: string;
  label: string;
  mean: number;
  ciLow: number;
  ciHigh: number;
  error: [number, number];
  nCases: number;
}

/** Charts group metrics with the same unit, so every chart keeps a single y-axis. */
export const CHART_GROUPS = [
  {
    id: "quality",
    title: "Quality (0–1)",
    // The last three only exist on RAG runs.
    metrics: ["judge_score", "checks_pass_rate", "faithfulness", "context_relevance", "citation_correctness"],
  },
  { id: "latency", title: "Latency (ms per call)", metrics: ["latency_ms"] },
  { id: "cost", title: "Cost (USD per call)", metrics: ["cost_usd"] },
] as const;

export const METRIC_LABELS: Record<string, string> = {
  judge_score: "Judge score",
  checks_pass_rate: "Checks pass rate",
  faithfulness: "Faithfulness",
  context_relevance: "Context relevance",
  citation_correctness: "Citation correctness",
  latency_ms: "Latency",
  cost_usd: "Cost",
};

export function toMetricBar(metric: Metric): MetricBar {
  // Clamp at 0: rounding can leave the mean a hair outside its own interval.
  const below = Math.max(0, metric.mean - metric.ci_low);
  const above = Math.max(0, metric.ci_high - metric.mean);
  return {
    name: metric.name,
    label: METRIC_LABELS[metric.name] ?? metric.name,
    mean: metric.mean,
    ciLow: metric.ci_low,
    ciHigh: metric.ci_high,
    error: [below, above],
    nCases: metric.n_cases,
  };
}

/** Bars for one chart group, in the group's order; metrics the run did not produce are skipped. */
export function metricBars(metrics: Metric[], names: readonly string[]): MetricBar[] {
  const byName = new Map(metrics.map((metric) => [metric.name, metric]));
  return names.flatMap((name) => {
    const metric = byName.get(name);
    return metric ? [toMetricBar(metric)] : [];
  });
}

/** Short value text for tooltips and the table view. */
export function formatMetricValue(name: string, value: number): string {
  if (name === "latency_ms") return `${Math.round(value)} ms`;
  if (name === "cost_usd") return `$${value.toFixed(value !== 0 && Math.abs(value) < 0.01 ? 5 : 2)}`;
  return value.toFixed(3);
}
