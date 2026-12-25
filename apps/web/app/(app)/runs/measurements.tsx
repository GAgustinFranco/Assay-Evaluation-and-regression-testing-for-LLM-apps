// Every metric of a run, printed once: its mean, and its confidence interval drawn as a streak on a scale.
// The table is the chart. All values are text, so nothing depends on hovering or on seeing colours, and it
// renders on the server: no chart library, no resize step, nothing that moves after load.
import { intervalGeometry } from "@/lib/case-study.ts";
import type { MetricBar } from "@/lib/charts.ts";
import { formatCount, formatMeasure, niceMax } from "@/lib/format.ts";

import { EmptyState } from "../../_components/empty-state.tsx";

interface StreakProps {
  low: number;
  high: number;
  mean: number;
  /** Start of the scale: 0, except for differences, which can be negative and get a dashed line at 0. */
  min?: number;
  max: number;
}

/** The interval as a gold streak, the mean as a mark across it. Decorative twin of the printed values. */
export function Streak({ low, high, mean, min = 0, max }: StreakProps) {
  const geometry = intervalGeometry(low, high, mean, min, max);
  return (
    <span className="streak" aria-hidden="true">
      {geometry.zero !== null && <span className="streak-zero" style={{ left: `${geometry.zero}%` }} />}
      <span className="streak-range" style={{ left: `${geometry.left}%`, width: `${geometry.width}%` }} />
      <span className="streak-mark" style={{ left: `${geometry.point}%` }} />
    </span>
  );
}

const isScore = (name: string) => name !== "latency_ms" && name !== "cost_usd";

export function Measurements({ bars, confidence }: { bars: MetricBar[]; confidence: number }) {
  if (bars.length === 0) {
    return (
      <EmptyState title="No metrics yet">Means and confidence intervals appear as results are stored.</EmptyState>
    );
  }
  const ciLabel = `${Math.round(confidence * 100)}% interval`;
  return (
    // Explicit roles: on narrow screens CSS turns the rows into grids, which would drop the table semantics.
    <table className="table measurements" role="table">
      <caption className="visually-hidden">Metrics with their {ciLabel}</caption>
      <thead role="rowgroup">
        <tr role="row">
          <th scope="col" role="columnheader">
            Metric
          </th>
          <th scope="col" role="columnheader" className="num">
            Mean
          </th>
          <th scope="col" role="columnheader">
            Scale
          </th>
          <th scope="col" role="columnheader" className="num">
            {ciLabel}
          </th>
          <th scope="col" role="columnheader" className="num">
            Cases
          </th>
        </tr>
      </thead>
      <tbody role="rowgroup">
        {bars.map((bar) => {
          // Scores share the 0–1 scale; latency and cost each get their own, so no two units share an axis.
          const max = isScore(bar.name) ? 1 : niceMax(bar.ciHigh);
          return (
            <tr key={bar.name} role="row">
              <th scope="row" role="rowheader">
                {bar.label}
              </th>
              <td role="cell" className="num measurement-mean">
                {formatMeasure(bar.name, bar.mean)}
              </td>
              <td role="cell" className="measurement-scale">
                {bar.ciHigh === 0 ? (
                  // Nothing to scale: any axis end would be made up.
                  <span className="muted small">Zero in every case</span>
                ) : (
                  <>
                    <Streak low={bar.ciLow} high={bar.ciHigh} mean={bar.mean} max={max} />
                    <span className="streak-ends">
                      <span>0</span>
                      <span>{isScore(bar.name) ? "1" : formatMeasure(bar.name, max)}</span>
                    </span>
                  </>
                )}
              </td>
              <td role="cell" className="num measurement-interval">
                {/* If both ends do not fit on one line, it breaks after the dash and never inside a number. */}
                <span className="nowrap">{formatMeasure(bar.name, bar.ciLow)} –</span>{" "}
                <span className="nowrap">{formatMeasure(bar.name, bar.ciHigh)}</span>
              </td>
              <td role="cell" className="num measurement-cases">
                {formatCount(bar.nCases)}
                <span className="measurement-unit"> {bar.nCases === 1 ? "case" : "cases"}</span>
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/** Same row height as the real table. Four rows: the most a plain model run produces. */
export function MeasurementsSkeleton() {
  return (
    <div className="skeleton-table" aria-hidden="true">
      <div className="skeleton-head" />
      {Array.from({ length: 4 }, (_, index) => (
        <div key={index} className="skeleton-row skeleton-measurement">
          <span className="skeleton" style={{ width: "18%" }} />
          <span className="skeleton" style={{ width: "44%" }} />
          <span className="skeleton" style={{ width: "18%" }} />
        </div>
      ))}
    </div>
  );
}
