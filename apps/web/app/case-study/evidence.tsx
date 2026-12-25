// The second half of the case study: how far to trust the judge, every run, and every number.
import { agreed, formatKappa, formatPercent, kappaBand } from "@/lib/calibration.ts";
import {
  METRIC_LABELS,
  formatRange,
  formatValue,
  judgeCheck,
  type Agreement,
  type CaseStudyReport,
  type MetricComparison,
  type RunEntry,
} from "@/lib/case-study.ts";
import { formatCount } from "@/lib/format.ts";

import { Streak } from "../(app)/runs/measurements.tsx";

/** "Model A · baseline prompt · RAG" → "Model A, baseline prompt, RAG". */
export const runName = (label: string) => label.replaceAll(" · ", ", ");

export function JudgeSection({ report }: { report: CaseStudyReport }) {
  const check = judgeCheck(report);
  const versions = [...report.calibration.versions].sort((a, b) => b.version - a.version);
  const kappa = check?.judge_vs_human.kappa;
  return (
    <section className="section" aria-labelledby="judge-title">
      <h2 id="judge-title">How far can the judge be trusted?</h2>
      {check ? (
        <p className="case-text">
          The scores come from another model, so a person labelled a sample without seeing them. They agreed on{" "}
          <strong>
            {agreed(check.judge_vs_human.matrix)} of {check.judge_vs_human.n}
          </strong>{" "}
          answers.{" "}
          {typeof kappa === "number" &&
            (kappa > 0
              ? `Beyond luck that is ${kappaBand(kappa)} agreement (κ ${formatKappa(kappa)}).`
              : `That is no better than guessing (κ ${formatKappa(kappa)}).`)}{" "}
          {check.retest.n > 0 && (
            <>
              The same person, asked twice, agreed with themself on {agreed(check.retest.matrix)} of {check.retest.n}.
            </>
          )}
        </p>
      ) : (
        <p className="case-text">
          Nobody has labelled answers from this report yet, so there is no check of the judge. Treat its scores as
          unverified.
        </p>
      )}
      {versions.length > 0 && (
        <>
          <table className="table calibration-table" role="table" aria-labelledby="judge-title">
            <thead role="rowgroup">
              <tr role="row">
                <th scope="col" role="columnheader">
                  Rubric
                </th>
                <th scope="col" role="columnheader" className="num">
                  Judge and person
                </th>
                <th scope="col" role="columnheader" className="num">
                  κ
                </th>
                <th scope="col" role="columnheader" className="num">
                  Same person, twice
                </th>
                <th scope="col" role="columnheader" className="num">
                  κ
                </th>
              </tr>
            </thead>
            <tbody role="rowgroup">
              {versions.map((version) => (
                <tr key={version.version} role="row">
                  <th scope="row" role="rowheader" className="calibration-version">
                    Version {version.version}
                    {version.note && <span className="case-note">{version.note}</span>}
                  </th>
                  <AgreementCells label="Judge and person" agreement={version.judge_vs_human} />
                  <AgreementCells label="Same person, twice" agreement={version.retest} />
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted small case-text">
            κ (Cohen’s kappa) is agreement beyond luck: 0 is guessing, 1 is perfect.
          </p>
        </>
      )}
    </section>
  );
}

function AgreementCells({ label, agreement }: { label: string; agreement: Agreement }) {
  if (agreement.n === 0) {
    return (
      <>
        <td role="cell" className="num muted">
          <span className="cell-label">{label} </span>No labels
        </td>
        <td role="cell" className="num muted">
          —
        </td>
      </>
    );
  }
  return (
    <>
      <td role="cell" className="num">
        <span className="cell-label">{label} </span>
        <span className="muted small">
          {agreed(agreement.matrix)} of {agreement.n}
        </span>{" "}
        <span className="agreement-value">{formatPercent(agreement.percent)}</span>
      </td>
      <td role="cell" className="num">
        <span className="muted small">{agreement.kappa === null ? "all the same" : kappaBand(agreement.kappa)}</span>{" "}
        <span className="agreement-value">{formatKappa(agreement.kappa)}</span>
      </td>
    </>
  );
}

export function RunsTable({ runs }: { runs: RunEntry[] }) {
  return (
    <table className="table case-runs" role="table" aria-labelledby="runs-title">
      <thead role="rowgroup">
        <tr role="row">
          <th scope="col" role="columnheader">
            Run
          </th>
          <th scope="col" role="columnheader">
            Judge score, 0 to 1
          </th>
          <th scope="col" role="columnheader" className="num">
            Checks passed
          </th>
          <th scope="col" role="columnheader" className="num">
            Latency
          </th>
          <th scope="col" role="columnheader" className="num">
            Answers
          </th>
        </tr>
      </thead>
      <tbody role="rowgroup">
        {runs.map((run) => {
          const { judge_score: judge, checks_pass_rate: checks, latency_ms: latency } = run.metrics;
          return (
            <tr key={run.key} role="row">
              <th scope="row" role="rowheader">
                {runName(run.label)}
              </th>
              <td role="cell">
                {judge ? (
                  <>
                    <strong>{formatValue("judge_score", judge.mean)}</strong>{" "}
                    <span className="muted small">{formatRange("judge_score", judge.ci_low, judge.ci_high)}</span>
                    <Streak low={judge.ci_low} high={judge.ci_high} mean={judge.mean} max={1} />
                  </>
                ) : (
                  <span className="muted">Not scored</span>
                )}
              </td>
              <td role="cell" className="num">
                <span className="cell-label">Checks passed</span>
                {formatValue("checks_pass_rate", checks?.mean)}
              </td>
              <td role="cell" className="num">
                <span className="cell-label">Latency</span>
                {formatValue("latency_ms", latency?.mean)}
              </td>
              <td role="cell" className="num">
                <span className="cell-label">Answers</span>
                {run.counts ? formatCount(run.counts.results) : "—"}
                {run.counts !== null && run.counts.failed > 0 && (
                  <span className="case-note">{formatCount(run.counts.failed)} failed</span>
                )}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

const ALL_METRICS = ["judge_score", "checks_pass_rate", "latency_ms", "cost_usd"];

/** Wide on purpose: it is the raw material, folded away, and scrolls sideways inside its own box. */
export function AllNumbers({ report }: { report: CaseStudyReport }) {
  return (
    <details className="case-details">
      <summary>All comparisons, with every metric</summary>
      <div className="table-scroll" role="region" aria-label="All comparisons" tabIndex={0}>
        <table className="table case-numbers">
          <thead>
            <tr>
              <th scope="col">Comparison</th>
              <th scope="col">Metric</th>
              <th scope="col" className="num">
                Before
              </th>
              <th scope="col" className="num">
                After
              </th>
              <th scope="col" className="num">
                Difference
              </th>
              <th scope="col" className="num">
                95% interval
              </th>
              <th scope="col">Excludes 0</th>
            </tr>
          </thead>
          <tbody>
            {report.comparisons.flatMap((comparison) =>
              ALL_METRICS.filter((metric) => comparison.metrics[metric]).map((metric) => {
                const data = comparison.metrics[metric] as MetricComparison;
                return (
                  <tr key={`${comparison.key}-${metric}`}>
                    {/* Repeated in every row: a cell that spans several is lost when its first row scrolls away. */}
                    <th scope="row">{comparison.question}</th>
                    <td>{METRIC_LABELS[metric]}</td>
                    <td className="num">{formatValue(metric, data.baseline_mean)}</td>
                    <td className="num">{formatValue(metric, data.candidate_mean)}</td>
                    <td className="num">{formatValue(metric, data.difference, true)}</td>
                    <td className="num">{formatRange(metric, data.ci_low, data.ci_high, true)}</td>
                    <td>{data.significant ? "Yes" : "No"}</td>
                  </tr>
                );
              }),
            )}
          </tbody>
        </table>
      </div>
    </details>
  );
}
