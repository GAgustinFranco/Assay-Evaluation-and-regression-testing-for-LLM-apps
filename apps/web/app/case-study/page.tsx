// Public case-study page: renders content/case-study.json, the report written by
// `uv run python -m app.case_study run` in apps/api. Outside the "(app)" group, so no sign-in.
import { readFile } from "node:fs/promises";
import path from "node:path";

import type { Metadata } from "next";
import Link from "next/link";

import {
  METRIC_LABELS,
  differenceDomain,
  failureRate,
  formatInterval,
  formatValue,
  intervalGeometry,
  parseReport,
  type Agreement,
  type CaseStudyReport,
  type MetricComparison,
  type MetricSummary,
  type RunEntry,
} from "@/lib/case-study.ts";
import { formatKappa, formatPercent, kappaBand } from "@/lib/calibration.ts";

export const metadata: Metadata = {
  title: "Case study · Assay",
  description: "Two models, two prompts, with and without RAG: results with confidence intervals.",
};

const REPORT_PATH = path.join(process.cwd(), "content", "case-study.json");
const RUN_COMMAND = "uv run python -m app.case_study run --preset ollama --email you@example.com";

async function loadReport(): Promise<CaseStudyReport | null> {
  try {
    return parseReport(await readFile(REPORT_PATH, "utf8"));
  } catch {
    return null; // no report yet
  }
}

interface IntervalProps {
  low: number;
  high: number;
  mean: number;
  domain: [number, number];
  label: string;
}

/** One forest-plot row: the 95% CI as a bar, the mean as a dot, 0 as a reference line. */
function Interval({ low, high, mean, domain, label }: IntervalProps) {
  const geometry = intervalGeometry(low, high, mean, domain[0], domain[1]);
  return (
    <span className="interval" role="img" aria-label={label} title={label}>
      {geometry.zero !== null && <span className="interval-zero" style={{ left: `${geometry.zero}%` }} />}
      <span className="interval-range" style={{ left: `${geometry.left}%`, width: `${geometry.width}%` }} />
      <span className="interval-point" style={{ left: `${geometry.point}%` }} />
    </span>
  );
}

function SummaryCell({ metric, summary }: { metric: string; summary: MetricSummary | null | undefined }) {
  if (!summary) return <td className="muted">—</td>;
  return (
    <td>
      {formatValue(metric, summary.mean)}{" "}
      <span className="muted small">{formatInterval(metric, summary.ci_low, summary.ci_high)}</span>
    </td>
  );
}

function RunsTable({ runs }: { runs: RunEntry[] }) {
  return (
    <div className="table-scroll">
      <table className="table">
        <thead>
          <tr>
            <th scope="col">Run</th>
            <th scope="col">Model</th>
            <th scope="col">Results (failed)</th>
            <th scope="col">Judge score [95% CI]</th>
            <th scope="col">Judge score, 0–1</th>
            <th scope="col">KB questions</th>
            <th scope="col">General questions</th>
            <th scope="col">Check pass rate</th>
            <th scope="col">Latency</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => {
            const judge = run.metrics.judge_score;
            const failed = failureRate(run);
            return (
              <tr key={run.key}>
                <th scope="row">
                  {run.label}
                  <div className="muted small">rubric v{run.rubric_version} · {run.repetitions}× per case</div>
                </th>
                <td className="mono small">
                  {run.provider}:{run.model}
                </td>
                <td>
                  {run.counts ? (
                    <>
                      {run.counts.results} ({run.counts.failed}){" "}
                      {failed !== null && failed > 0 && <span className="muted small">{formatPercent(failed)}</span>}
                    </>
                  ) : (
                    <span className="badge">{run.status}</span>
                  )}
                </td>
                <SummaryCell metric="judge_score" summary={judge} />
                <td>
                  {judge && (
                    <Interval
                      low={judge.ci_low}
                      high={judge.ci_high}
                      mean={judge.mean}
                      domain={[0, 1]}
                      label={`${run.label}: judge score ${formatValue("judge_score", judge.mean)}, 95% CI ${formatInterval("judge_score", judge.ci_low, judge.ci_high)}`}
                    />
                  )}
                </td>
                <SummaryCell metric="judge_score" summary={run.judge_score_by_subset.kb} />
                <SummaryCell metric="judge_score" summary={run.judge_score_by_subset.general} />
                <SummaryCell metric="checks_pass_rate" summary={run.metrics.checks_pass_rate} />
                <SummaryCell metric="latency_ms" summary={run.metrics.latency_ms} />
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function RagMetricsTable({ runs }: { runs: RunEntry[] }) {
  const ragRuns = runs.filter((run) => run.target === "rag");
  const metrics = ["faithfulness", "context_relevance", "citation_correctness"];
  if (ragRuns.length === 0) return null;
  return (
    <table className="table">
      <caption className="muted small">RAG metrics (LLM judge, 0–1, mean [95% CI])</caption>
      <thead>
        <tr>
          <th scope="col">Run</th>
          {metrics.map((metric) => (
            <th key={metric} scope="col">
              {METRIC_LABELS[metric]}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {ragRuns.map((run) => (
          <tr key={run.key}>
            <th scope="row">{run.label}</th>
            {metrics.map((metric) => (
              <SummaryCell key={metric} metric={metric} summary={run.metrics[metric]} />
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ComparisonsTable({ report }: { report: CaseStudyReport }) {
  const judged = report.comparisons
    .map((comparison) => comparison.metrics.judge_score)
    .filter((value): value is MetricComparison => value !== undefined);
  const domain = differenceDomain(judged);
  const metrics = ["judge_score", "checks_pass_rate", "latency_ms"];
  return (
    <div className="table-scroll">
      <table className="table">
        <thead>
          <tr>
            <th scope="col">Comparison (candidate vs baseline)</th>
            <th scope="col">Metric</th>
            <th scope="col">Baseline</th>
            <th scope="col">Candidate</th>
            <th scope="col">Difference [95% CI]</th>
            <th scope="col">
              Judge-score difference, {formatValue("judge_score", domain[0], true)} to{" "}
              {formatValue("judge_score", domain[1], true)}
            </th>
          </tr>
        </thead>
        <tbody>
          {report.comparisons.flatMap((comparison) => {
            const rows = metrics.filter((metric) => comparison.metrics[metric]);
            if (rows.length === 0) {
              return (
                <tr key={comparison.key}>
                  <th scope="row">{comparison.question}</th>
                  <td colSpan={5} className="muted">
                    Not available yet (a run is missing).
                  </td>
                </tr>
              );
            }
            return rows.map((metric, index) => {
              const data = comparison.metrics[metric] as MetricComparison;
              return (
                <tr key={`${comparison.key}-${metric}`}>
                  {index === 0 && (
                    <th scope="row" rowSpan={rows.length}>
                      {comparison.question}
                      <div className="muted small">{data.n_cases} paired cases</div>
                    </th>
                  )}
                  <td>{METRIC_LABELS[metric]}</td>
                  <td>{formatValue(metric, data.baseline_mean)}</td>
                  <td>{formatValue(metric, data.candidate_mean)}</td>
                  <td>
                    {formatValue(metric, data.difference, true)}{" "}
                    <span className="muted small">{formatInterval(metric, data.ci_low, data.ci_high, true)}</span>{" "}
                    <span className={data.significant ? "badge badge-completed" : "badge"}>
                      {data.significant ? "significant" : "CI includes 0"}
                    </span>
                  </td>
                  <td>
                    {metric === "judge_score" && (
                      <Interval
                        low={data.ci_low}
                        high={data.ci_high}
                        mean={data.difference}
                        domain={domain}
                        label={`${comparison.question}: difference ${formatValue(metric, data.difference, true)}, 95% CI ${formatInterval(metric, data.ci_low, data.ci_high, true)}`}
                      />
                    )}
                  </td>
                </tr>
              );
            });
          })}
        </tbody>
      </table>
    </div>
  );
}

function AgreementCells({ agreement }: { agreement: Agreement }) {
  return (
    <>
      <td>{agreement.n}</td>
      <td>{formatPercent(agreement.percent)}</td>
      <td>
        {formatKappa(agreement.kappa)}{" "}
        {agreement.n > 0 && <span className="muted small">{kappaBand(agreement.kappa)}</span>}
      </td>
    </>
  );
}

function CalibrationTable({ report }: { report: CaseStudyReport }) {
  return (
    <table className="table">
      <thead>
        <tr>
          <th scope="col" rowSpan={2}>
            Rubric version
          </th>
          <th scope="col" rowSpan={2}>
            Judged results
          </th>
          <th scope="colgroup" colSpan={3}>
            Judge vs human
          </th>
          <th scope="colgroup" colSpan={3}>
            Human test-retest
          </th>
        </tr>
        <tr>
          <th scope="col">Labels</th>
          <th scope="col">Agreement</th>
          <th scope="col">Cohen&apos;s κ</th>
          <th scope="col">Pairs</th>
          <th scope="col">Agreement</th>
          <th scope="col">Cohen&apos;s κ</th>
        </tr>
      </thead>
      <tbody>
        {report.calibration.versions.map((version) => (
          <tr key={version.version}>
            <th scope="row">
              v{version.version}
              <div className="muted small">
                {version.criteria.join(", ")}
                {version.note && ` · ${version.note}`}
              </div>
            </th>
            <td>{version.judged_results}</td>
            <AgreementCells agreement={version.judge_vs_human} />
            <AgreementCells agreement={version.retest} />
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function EmptyState() {
  return (
    <section className="card">
      <h2>No results yet</h2>
      <p>
        The case study has not been run on this deployment. It runs real free-tier or local models (never paid APIs);
        start Postgres, apply the migrations, register a user, then from <code>apps/api</code>:
      </p>
      <pre className="code-block">{RUN_COMMAND}</pre>
      <p className="muted small">
        It writes <code>apps/web/content/case-study.json</code>, which this page renders. See{" "}
        <code>docs/CASE_STUDY.md</code> for presets, quotas and labelling for calibration.
      </p>
    </section>
  );
}

export default async function CaseStudyPage() {
  const report = await loadReport();
  return (
    <main className="case-study">
      <p className="small">
        <Link href="/">← Assay</Link>
      </p>
      <h1>Case study: prompts, models and RAG on a support assistant</h1>
      <p className="muted">
        Two models × two prompts, with and without retrieval (RAG), on 100 questions: 70 about the policies of{" "}
        <em>Larkspur Cycles</em>, a fictional e-bike company that only the knowledge base describes, and 30
        general-knowledge questions it does not cover. Each case is answered several times; scores are averaged per
        case, and intervals are 95% bootstrap confidence intervals over cases (paired for comparisons).
      </p>
      {!report ? (
        <EmptyState />
      ) : (
        <>
          {report.offline_demo && (
            <p className="card notice" role="note">
              <strong>Offline demo data.</strong> This report was produced with the deterministic fake provider to
              exercise the pipeline. The numbers below are not findings about real models.
            </p>
          )}
          <section className="card">
            <h2>Setup</h2>
            <ul className="small">
              <li>
                Model A: <code>{report.setup.models.A}</code> · Model B: <code>{report.setup.models.B}</code> · Judge:{" "}
                <code>{report.setup.judge}</code>
              </li>
              <li>
                Dataset <code>{report.dataset.name}</code> v{report.dataset.version}: {report.dataset.cases} cases (
                {report.dataset.kb_cases} knowledge base, {report.dataset.general_cases} general) ·{" "}
                {report.setup.repetitions} repetitions · temperature {report.setup.temperature}
              </li>
              <li>
                RAG: {report.setup.knowledge_base.length} documents · embeddings <code>{report.setup.embedding}</code>{" "}
                · reranker <code>{report.setup.reranker}</code>
              </li>
              <li className="muted">Generated {new Date(report.generated_at).toUTCString()}</li>
            </ul>
            <details>
              <summary>Prompts</summary>
              {Object.entries(report.setup.prompts).map(([name, template]) => (
                <div key={name}>
                  <h3 className="small">{name}</h3>
                  <pre className="code-block">{template}</pre>
                </div>
              ))}
            </details>
          </section>

          <section className="card">
            <h2>Findings</h2>
            <p className="muted small">Generated from the numbers below; nothing is written by hand.</p>
            <ul>
              {report.findings.map((finding) => (
                <li key={finding}>{finding}</li>
              ))}
            </ul>
          </section>

          <section className="card">
            <h2>Runs</h2>
            <RunsTable runs={report.runs} />
            <RagMetricsTable runs={report.runs} />
          </section>

          <section className="card">
            <h2>Comparisons</h2>
            <p className="muted small">
              Paired by case: the difference is computed per case, then bootstrapped. A difference is called
              significant only when its 95% interval excludes 0.
            </p>
            <ComparisonsTable report={report} />
          </section>

          <section className="card">
            <h2>Judge calibration ({report.calibration.rubric})</h2>
            <p className="muted small">
              Judge scores mapped to correct / partial / incorrect against blind human labels from the Review queue,
              per rubric version. Test-retest shows how consistent the human labeller is with themself.
            </p>
            <CalibrationTable report={report} />
          </section>

          <section className="card">
            <h2>Limitations</h2>
            <ul>
              {report.limitations.map((limitation) => (
                <li key={limitation}>{limitation}</li>
              ))}
            </ul>
          </section>
        </>
      )}
    </main>
  );
}
