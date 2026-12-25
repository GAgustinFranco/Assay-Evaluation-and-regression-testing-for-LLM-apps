// The un-blinded part of a comparison: every metric of both runs, and how sure the difference is.
import { differenceDomain, intervalGeometry } from "@/lib/case-study.ts";
import { METRIC_LABELS } from "@/lib/charts.ts";
import type { Schemas } from "@/lib/api/client.ts";
import { readDifference, type PreferenceTally } from "@/lib/compare.ts";
import { formatDifference, formatMeasure, humanize, niceMax } from "@/lib/format.ts";

type Metric = Schemas["MetricComparisonOut"];

const isScore = (name: string) => name !== "latency_ms" && name !== "cost_usd";
const times = (count: number) => (count === 1 ? "once" : `${count} times`);

export function TallyText({ tally }: { tally: PreferenceTally }) {
  if (tally.baseline + tally.candidate + tally.tie === 0) return <p>You have not picked an answer yet.</p>;
  return (
    <p>
      You preferred the baseline <strong>{times(tally.baseline)}</strong>, the candidate{" "}
      <strong>{times(tally.candidate)}</strong>, and called it a tie <strong>{times(tally.tie)}</strong>.
    </p>
  );
}

export function Differences({ metrics, confidence }: { metrics: Metric[]; confidence: number }) {
  const scores = differenceDomain(metrics.filter((metric) => isScore(metric.name)));
  return (
    <>
      <p className="muted small">
        Each streak is the {Math.round(confidence * 100)}% interval of candidate minus baseline. When it touches the
        dashed line at 0, the difference could be chance.
      </p>
      {/* Explicit roles: on narrow screens CSS turns the rows into grids, which would drop the table semantics. */}
      <table className="table differences" role="table" aria-label="Metrics of both runs">
        <thead role="rowgroup">
          <tr role="row">
            <th scope="col" role="columnheader">
              Metric
            </th>
            <th scope="col" role="columnheader" className="num">
              Baseline
            </th>
            <th scope="col" role="columnheader" className="num">
              Candidate
            </th>
            <th scope="col" role="columnheader">
              <span className="visually-hidden">Scale</span>
            </th>
            <th scope="col" role="columnheader" className="num">
              Difference
            </th>
            <th scope="col" role="columnheader">
              Reading
            </th>
          </tr>
        </thead>
        <tbody role="rowgroup">
          {metrics.map((metric) => {
            const end = isScore(metric.name)
              ? scores[1]
              : niceMax(Math.max(Math.abs(metric.ci_low), Math.abs(metric.ci_high)));
            const at = intervalGeometry(metric.ci_low, metric.ci_high, metric.difference, -end, end);
            const same = metric.ci_low === 0 && metric.ci_high === 0; // no width to draw, and no scale to draw it on
            return (
              <tr key={metric.name} role="row">
                <th scope="row" role="rowheader">
                  {METRIC_LABELS[metric.name] ?? humanize(metric.name)}
                </th>
                <td role="cell" className="num">
                  <span className="cell-label">Baseline </span>
                  {formatMeasure(metric.name, metric.baseline_mean)}
                </td>
                <td role="cell" className="num">
                  <span className="cell-label">Candidate </span>
                  {formatMeasure(metric.name, metric.candidate_mean)}
                </td>
                <td role="cell" className="difference-scale">
                  {same ? (
                    <span className="muted small">The same in both runs</span>
                  ) : (
                    <>
                      {" "}
                      <span className="streak" aria-hidden="true">
                        <span className="streak-zero" />
                        <span className="streak-range" style={{ left: `${at.left}%`, width: `${at.width}%` }} />
                        <span className="streak-mark" style={{ left: `${at.point}%` }} />
                      </span>
                      <span className="streak-ends" aria-hidden="true">
                        {/* The unit once, so the three fit under a short scale. */}
                        <span>{formatDifference(metric.name, -end).replace(" ms", "")}</span>
                        <span>0</span>
                        <span>{formatDifference(metric.name, end)}</span>
                      </span>
                    </>
                  )}
                </td>
                <td role="cell" className="num difference-interval">
                  <strong>{formatDifference(metric.name, metric.difference)}</strong>{" "}
                  <span className="muted small">
                    <span className="nowrap">{formatDifference(metric.name, metric.ci_low)} to</span>{" "}
                    <span className="nowrap">{formatDifference(metric.name, metric.ci_high)}</span>
                  </span>
                </td>
                <td role="cell" className={metric.significant ? undefined : "muted"}>
                  {same ? "No difference" : readDifference(metric)}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </>
  );
}
