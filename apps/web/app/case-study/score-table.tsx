// Scores with their intervals: one row per system, one column per kind of score. The table is the chart: every
// value is printed, and the streak next to it only makes the values quick to compare.
import { formatRange, formatValue, type MetricSummary } from "@/lib/case-study.ts";

import { Streak } from "../(app)/runs/measurements.tsx";

export interface ScoreRow {
  key: string;
  label: string;
  /** One per column; null when it was not measured. */
  scores: (MetricSummary | null | undefined)[];
}

interface ScoreTableProps {
  /** Names the table for screen readers. */
  label: string;
  /** What the rows are, as the first column's header. */
  rowHeader: string;
  columns: { title: string; note?: string }[];
  rows: ScoreRow[];
  large?: boolean;
}

export function ScoreTable({ label, rowHeader, columns, rows, large }: ScoreTableProps) {
  return (
    // Explicit roles: on narrow screens CSS turns the rows into grids, which would drop the table semantics.
    <table className={large ? "score-table score-table-large" : "score-table"} role="table" aria-label={label}>
      <thead role="rowgroup">
        <tr role="row">
          <th scope="col" role="columnheader">
            <span className="visually-hidden">{rowHeader}</span>
          </th>
          {columns.map(({ title, note }) => (
            <th key={title} scope="col" role="columnheader">
              {title}
              {note && <span className="score-note">{note}</span>}
            </th>
          ))}
        </tr>
      </thead>
      <tbody role="rowgroup">
        {rows.map((row) => (
          <tr key={row.key} role="row">
            <th scope="row" role="rowheader">
              {row.label}
            </th>
            {columns.map(({ title }, index) => {
              const score = row.scores[index];
              return (
                <td key={title} role="cell">
                  <span className="cell-label" aria-hidden="true">
                    {title}
                  </span>
                  {score ? (
                    <>
                      <span className="score-value">{formatValue("judge_score", score.mean)}</span>{" "}
                      <span className="score-range">{formatRange("judge_score", score.ci_low, score.ci_high)}</span>
                      <Streak low={score.ci_low} high={score.ci_high} mean={score.mean} max={1} />
                    </>
                  ) : (
                    <span className="muted small">Not measured</span>
                  )}
                </td>
              );
            })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
