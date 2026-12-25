// Where a run does well and where it does not: one mark per category on the shared 0–1 scale, against the run's
// mean. A mark and not a streak, because a streak means "confidence interval" and there is none per category.
import Link from "next/link";

import { formatCount, formatMeasure } from "@/lib/format.ts";
import { runHref, type CategoryScore } from "@/lib/results.ts";
import type { ResultFilter } from "@/lib/runs.ts";

import { LinkPending } from "../pending.tsx";

const MAX_ROWS = 12;

interface CategoryScoresProps {
  runId: string;
  /** Lowest mean first. */
  scores: CategoryScore[];
  /** "Judge score" or "Checks pass rate". */
  metric: string;
  runMean: number | null;
  filter: ResultFilter;
}

const percent = (value: number) => `${Math.min(1, Math.max(0, value)) * 100}%`;

export function CategoryScores({ runId, scores, metric, runMean, filter }: CategoryScoresProps) {
  const shown = scores.slice(0, MAX_ROWS);
  return (
    <section className="section" aria-labelledby="categories-title">
      <div className="section-head">
        <h2 id="categories-title">{metric} by category</h2>
        <p className="muted small">
          {scores.length > shown.length && `The lowest ${shown.length} of ${formatCount(scores.length)} categories. `}
          {runMean !== null && "The dashed line is the run’s mean. "}
          Categories with few cases vary a lot. Choose one to see its cases.
        </p>
      </div>
      {/* Explicit roles: on narrow screens CSS turns the rows into grids, which would drop the table semantics. */}
      <table className="table categories" role="table" aria-labelledby="categories-title">
        <thead role="rowgroup">
          <tr role="row">
            <th scope="col" role="columnheader">
              Category
            </th>
            <th scope="col" role="columnheader" className="num">
              Mean
            </th>
            <th scope="col" role="columnheader">
              <span className="visually-hidden">Scale from 0 to 1</span>
              <span className="scale-ends" aria-hidden="true">
                <span>0</span>
                <span>1</span>
              </span>
            </th>
            <th scope="col" role="columnheader" className="num">
              Cases
            </th>
          </tr>
        </thead>
        <tbody role="rowgroup">
          {shown.map((row) => {
            const selected = filter.category === row.category;
            return (
              <tr key={row.category} role="row" className={selected ? "selected" : undefined}>
                <th scope="row" role="rowheader">
                  {/* Choosing the selected category again clears it. The link's ::after covers the whole row. */}
                  <Link
                    href={`${runHref(runId, { status: filter.status, category: selected ? null : row.category })}#results`}
                    className="row-link"
                    title={row.category}
                    aria-current={selected || undefined}
                  >
                    {row.category}
                    <LinkPending />
                  </Link>
                </th>
                <td role="cell" className="num">
                  {formatMeasure("judge_score", row.mean)}
                </td>
                <td role="cell" className="category-scale">
                  <span className="category-track" aria-hidden="true">
                    {runMean !== null && <span className="category-reference" style={{ left: percent(runMean) }} />}
                    <span className="category-point" style={{ left: percent(row.mean) }} />
                  </span>
                </td>
                <td role="cell" className="num muted">
                  {formatCount(row.cases)}
                  <span className="measurement-unit"> {row.cases === 1 ? "case" : "cases"}</span>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}
