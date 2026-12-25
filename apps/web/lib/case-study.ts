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

/**
 * One value in the metric's natural unit: scores with 2 decimals, rates as %, latency in s. Signed values are
 * differences: they get a sign (none when they round to 0), and rates turn into percentage points.
 */
export function formatValue(metric: string, value: number | null | undefined, signed = false): string {
  if (value === null || value === undefined) return "—";
  const size = Math.abs(value);
  let text = size.toFixed(2);
  let unit = "";
  if (metric === "checks_pass_rate") [text, unit] = [(size * 100).toFixed(0), signed ? " points" : "%"];
  if (metric === "latency_ms") [text, unit] = [(size / 1000).toFixed(2), " s"];
  if (metric === "cost_usd") text = `$${size.toFixed(4)}`;
  const isZero = !/[1-9]/.test(text);
  const sign = isZero ? "" : value < 0 ? "−" : signed ? "+" : "";
  return `${sign}${text}${unit}`;
}

export function formatRange(metric: string, low: number, high: number, signed = false): string {
  return `${formatValue(metric, low, signed)} to ${formatValue(metric, high, signed)}`;
}

export interface IntervalGeometry {
  left: number; // percent of the track where the interval starts
  width: number; // percent of the track it covers
  point: number; // percent where the mean sits
  zero: number | null; // percent of the 0 reference line, when 0 is inside the domain
}

const clampPercent = (value: number) => Math.min(100, Math.max(0, value));

/** Positions of an interval plot (forest-plot row) on a [min, max] track, clamped to the track. */
export function intervalGeometry(low: number, high: number, mean: number, min: number, max: number): IntervalGeometry {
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

/** The three versions of the assistant that tell the story, all on model A with the baseline prompt. */
const SYSTEMS = [
  { key: "llm-a-baseline", label: "Model alone" },
  { key: "rag-a-baseline", label: "With retrieval" },
  { key: "rag-a-router", label: "With retrieval and router" },
];

export interface SystemRow {
  label: string;
  kb: MetricSummary;
  general: MetricSummary;
}

/** Rows of the main chart: each version on the two kinds of question; null while one of them is missing. */
export function systemRows(report: CaseStudyReport): SystemRow[] | null {
  const rows = SYSTEMS.flatMap(({ key, label }) => {
    const subsets = report.runs.find((run) => run.key === key)?.judge_score_by_subset;
    return subsets?.kb && subsets.general ? [{ label, kb: subsets.kb, general: subsets.general }] : [];
  });
  return rows.length === SYSTEMS.length ? rows : null;
}

export type Reading = "better" | "worse" | "unclear" | "same";

/** What the interval of a difference allows to say. */
export function readComparison(comparison: MetricComparison): Reading {
  // As printed: an interval of "0.00 to 0.00" must not be called a possible difference.
  const printed = [comparison.ci_low, comparison.ci_high].map((end) => formatValue("judge_score", end, true));
  if (printed.every((end) => end === "0.00")) return "same";
  if (!comparison.significant) return "unclear";
  return comparison.difference > 0 ? "better" : "worse";
}

/**
 * The page's title is a claim (retrieval helps some questions, hurts others, the router fixes it). It is only
 * made when this report shows it with both models; a new report that does not gets a neutral title.
 */
export function storyHolds(report: CaseStudyReport): boolean {
  if (report.offline_demo) return false;
  const reading = (key: string): Reading | null => {
    const judged = report.comparisons.find((comparison) => comparison.key === key)?.metrics.judge_score;
    return judged ? readComparison(judged) : null;
  };
  return ["a", "b"].every((model) => {
    const routedKb = reading(`router-${model}-rag-kb`);
    return (
      reading(`rag-${model}-kb`) === "better" &&
      reading(`rag-${model}-general`) === "worse" &&
      reading(`router-${model}-rag-general`) === "better" &&
      routedKb !== null &&
      routedKb !== "worse"
    );
  });
}

const QUESTIONS = [
  { id: "retrieval", title: "Does retrieval help?", keys: /^rag-/, before: "Model alone", after: "With retrieval" },
  { id: "router", title: "Does the router help?", keys: /^router-.+-rag-/, before: "Retrieval", after: "With router" },
  {
    id: "net",
    title: "Is retrieval with a router better than the model alone?",
    keys: /^router-.+-llm-/,
    before: "Model alone",
    after: "With router",
  },
  { id: "prompt", title: "Does a shorter prompt help?", keys: /^prompt-/, before: "Baseline", after: "Concise" },
  { id: "model", title: "Does the model matter?", keys: /^model-/, before: "Model A", after: "Model B" },
  { id: "other", title: "Other comparisons", keys: /./, before: "Baseline", after: "Candidate" },
];

const SUBSETS = { all: "", kb: "Company", general: "General" };
const SUBSET_NAMES = { all: "", kb: " on company questions", general: " on general questions" };

export interface FindingRow {
  key: string;
  label: string;
  subset: ComparisonEntry["subset"];
  /** Null when one of its runs is missing. */
  score: MetricComparison | null;
  checks: MetricComparison | null;
}

export interface FindingGroup {
  id: string;
  title: string;
  before: string;
  after: string;
  rows: FindingRow[];
}

/** "RAG vs no RAG, general questions (model A)" → "General, model A". */
function rowLabel({ question, subset }: ComparisonEntry): string {
  const variant = /\(([^()]+)\)\s*$/.exec(question)?.[1];
  const label = [SUBSETS[subset], variant].filter(Boolean).join(", ") || question;
  return label.charAt(0).toUpperCase() + label.slice(1);
}

/** The comparisons sorted under the question each one answers; every comparison is in exactly one group. */
export function findingGroups(comparisons: readonly ComparisonEntry[]): FindingGroup[] {
  const groups = QUESTIONS.map(({ id, title, before, after }) => ({
    id,
    title,
    before,
    after,
    rows: [] as FindingRow[],
  }));
  for (const comparison of comparisons) {
    const group = groups[QUESTIONS.findIndex(({ keys }) => keys.test(comparison.key))]!;
    group.rows.push({
      key: comparison.key,
      // Without a known question the two sides need their full name.
      label: group.id === "other" ? comparison.question : rowLabel(comparison),
      subset: comparison.subset,
      score: comparison.metrics.judge_score ?? null,
      checks: comparison.metrics.checks_pass_rate ?? null,
    });
  }
  return groups.filter((group) => group.rows.length > 0);
}

const list = (items: string[]) => new Intl.ListFormat("en").format([...new Set(items)]);

const ANSWERS: Record<Reading, string> = {
  better: "Better",
  worse: "Worse",
  unclear: "No clear difference",
  same: "No difference",
};

/** The group's answer in words, one sentence per kind of question: "Better on company questions (+0.63 and +0.71)." */
export function answerText(rows: readonly FindingRow[]): string {
  const sentences = (["all", "kb", "general"] as const).flatMap((subset) => {
    const scores = rows.flatMap((row) => (row.subset === subset && row.score ? [row.score] : []));
    if (scores.length === 0) return [];
    const readings = new Set(scores.map(readComparison));
    // "The same" next to "could be chance": together, neither shows a difference.
    if (readings.has("unclear")) readings.delete("same");
    const answer = readings.size === 1 ? ANSWERS[[...readings][0]!] : "Mixed results";
    const differences = list(scores.map((score) => formatValue("judge_score", score.difference, true)));
    return [`${answer}${SUBSET_NAMES[subset]} (${differences}).`];
  });
  return sentences.join(" ") || "Not measured yet: one of the runs is missing.";
}

/** Format checks are the other thing worth reading per question; null when no row has a clear change. */
export function checksText(rows: readonly FindingRow[]): string | null {
  const clear = rows.flatMap((row) => (row.checks?.significant ? [row.checks.difference] : []));
  if (clear.length === 0) return null;
  const change = clear.every((value) => value > 0) ? "rose" : clear.every((value) => value < 0) ? "fell" : "changed";
  const points = list(clear.map((value) => formatValue("checks_pass_rate", value, true).replace(" points", "")));
  return `The share of answers that pass the format checks ${change} (${points} points).`;
}

/** Generated findings that are not about a comparison: router counts, missing verdicts, judge agreement. */
export function runNotes(report: CaseStudyReport): string[] {
  return report.findings.filter(
    (finding) =>
      !finding.startsWith("Rubric ") && !report.comparisons.some(({ question }) => finding.startsWith(`${question}:`)),
  );
}

/** The newest rubric version that people have labelled: the one behind the scores on the page. */
export function judgeCheck(report: CaseStudyReport): CalibrationVersion | null {
  const labelled = report.calibration.versions.filter((version) => version.judge_vs_human.n > 0);
  return labelled.reduce<CalibrationVersion | null>(
    (newest, version) => (newest && newest.version > version.version ? newest : version),
    null,
  );
}
