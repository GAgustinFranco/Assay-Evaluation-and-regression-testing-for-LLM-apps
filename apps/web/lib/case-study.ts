// Types and pure helpers for the public /case-study page. The report is the JSON written by
// `uv run python -m app.case_study run` (apps/api/app/case_study/report.py, schema_version 1).

export const REPORT_SCHEMA_VERSION = 1;

export interface MetricSummary {
  n_cases: number;
  n_values: number;
  mean: number;
  std: number;
  within_case_std: number;
  ci_low: number;
  ci_high: number;
}

export interface MetricComparison {
  n_cases: number;
  baseline_mean: number;
  candidate_mean: number;
  difference: number;
  ci_low: number;
  ci_high: number;
  significant: boolean;
}

export interface Agreement {
  n: number;
  percent: number | null;
  kappa: number | null;
  matrix: number[][];
}

export interface RunEntry {
  key: string;
  label: string;
  model_label: string;
  provider: string;
  model: string;
  prompt: string;
  target: "llm" | "rag";
  rubric_version: number;
  repetitions: number;
  run_id: string | null;
  status: string;
  created_at: string | null;
  finished_at: string | null;
  counts: { results: number; failed: number; judge_errors: number; input_tokens: number; output_tokens: number } | null;
  metrics: Partial<Record<string, MetricSummary>>;
  judge_score_by_subset: Partial<Record<"kb" | "general", MetricSummary | null>>;
}

export interface ComparisonEntry {
  key: string;
  question: string;
  baseline: string;
  candidate: string;
  subset: "all" | "kb" | "general";
  metrics: Partial<Record<string, MetricComparison>>;
}

export interface CalibrationVersion {
  version: number;
  note: string;
  criteria: string[];
  judged_results: number;
  judge_vs_human: Agreement;
  retest: Agreement;
}

export interface CaseStudyReport {
  schema_version: number;
  generated_at: string;
  offline_demo: boolean;
  setup: {
    preset: string;
    models: Record<"A" | "B", string>;
    judge: string;
    embedding: string;
    reranker: string;
    temperature: number;
    max_tokens: number;
    repetitions: number;
    prompts: Record<string, string>;
    knowledge_base: string[];
  };
  dataset: {
    name: string;
    version: number;
    cases: number;
    kb_cases: number;
    general_cases: number;
    categories: Record<string, number>;
  };
  runs: RunEntry[];
  comparisons: ComparisonEntry[];
  calibration: { rubric: string; classes: string[]; versions: CalibrationVersion[] };
  limitations: string[];
  findings: string[];
}

/** The parsed report, or null when the file is missing, malformed or of another schema version. */
export function parseReport(text: string | null): CaseStudyReport | null {
  if (!text) return null;
  try {
    const data = JSON.parse(text) as Partial<CaseStudyReport>;
    const valid =
      data.schema_version === REPORT_SCHEMA_VERSION &&
      Array.isArray(data.runs) &&
      Array.isArray(data.comparisons) &&
      Array.isArray(data.findings);
    return valid ? (data as CaseStudyReport) : null;
  } catch {
    return null;
  }
}

export const METRIC_LABELS: Record<string, string> = {
  judge_score: "Judge score",
  checks_pass_rate: "Check pass rate",
  latency_ms: "Latency",
  cost_usd: "Cost",
  faithfulness: "Faithfulness",
  context_relevance: "Context relevance",
  citation_correctness: "Citation correctness",
};

/** One value in the metric's natural unit: scores with 2 decimals, rates as %, latency in s. */
export function formatValue(metric: string, value: number | null | undefined, signed = false): string {
  if (value === null || value === undefined) return "—";
  const sign = signed && value > 0 ? "+" : "";
  if (metric === "checks_pass_rate") return `${sign}${(value * 100).toFixed(0)}%`;
  if (metric === "latency_ms") return `${sign}${(value / 1000).toFixed(2)} s`;
  if (metric === "cost_usd") return `${sign}$${value.toFixed(4)}`;
  return `${sign}${value.toFixed(2)}`;
}

export function formatInterval(metric: string, low: number, high: number, signed = false): string {
  return `[${formatValue(metric, low, signed)}, ${formatValue(metric, high, signed)}]`;
}

export interface IntervalGeometry {
  left: number; // percent of the track where the interval starts
  width: number; // percent of the track it covers
  point: number; // percent where the mean sits
  zero: number | null; // percent of the 0 reference line, when 0 is inside the domain
}

const clampPercent = (value: number) => Math.min(100, Math.max(0, value));

/** Positions of an interval plot (forest-plot row) on a [min, max] track, clamped to the track. */
export function intervalGeometry(
  low: number,
  high: number,
  mean: number,
  min: number,
  max: number,
): IntervalGeometry {
  const span = max - min || 1;
  const at = (value: number) => clampPercent(((value - min) / span) * 100);
  const left = at(low);
  return {
    left,
    width: Math.max(at(high) - left, 0),
    point: at(mean),
    zero: min < 0 && max > 0 ? at(0) : null,
  };
}

/** A symmetric domain around 0 that holds every interval, rounded up to a tidy step. */
export function differenceDomain(comparisons: readonly MetricComparison[]): [number, number] {
  const extent = Math.max(0.1, ...comparisons.flatMap((c) => [Math.abs(c.ci_low), Math.abs(c.ci_high)]));
  const tidy = Math.ceil(extent * 10) / 10;
  return [-tidy, tidy];
}

/** Share of a run's generations that failed, 0..1; null without counts. */
export function failureRate(run: RunEntry): number | null {
  if (!run.counts || run.counts.results === 0) return null;
  return run.counts.failed / run.counts.results;
}
