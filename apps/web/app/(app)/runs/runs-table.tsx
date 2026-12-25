// The runs table, shared by the runs list and the overview.
import Link from "next/link";

import { formatDuration } from "@/lib/format.ts";
import { runSpan } from "@/lib/results.ts";
import type { Run } from "@/lib/runs.ts";

import { RunProgress, StatusBadge } from "./run-status.tsx";

// Intl.DateTimeFormat is the built-in date formatter: shorter and steadier than toLocaleString().
const CREATED = new Intl.DateTimeFormat("en", {
  month: "short",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});
const CREATED_EARLIER_YEAR = new Intl.DateTimeFormat("en", { year: "numeric", month: "short", day: "numeric" });

/** The time matters for recent runs, the year for old ones; showing both would not fit the column. */
function formatCreated(value: string): string {
  const date = new Date(value);
  return (date.getFullYear() === new Date().getFullYear() ? CREATED : CREATED_EARLIER_YEAR).format(date);
}

const NONE = <span className="muted">—</span>;

export function RunsTable({ runs, label }: { runs: Run[]; label: string }) {
  return (
    // Explicit roles: on narrow screens CSS turns the rows into grids, which would drop the table semantics.
    <table className="table runs-table" role="table" aria-label={label}>
      <thead role="rowgroup">
        <tr role="row">
          <th scope="col" role="columnheader">
            Status
          </th>
          <th scope="col" role="columnheader">
            Run
          </th>
          <th scope="col" role="columnheader">
            Results
          </th>
          <th scope="col" role="columnheader" className="run-extra">
            Judge
          </th>
          <th scope="col" role="columnheader" className="num run-extra">
            Duration
          </th>
          <th scope="col" role="columnheader" className="num">
            Created
          </th>
        </tr>
      </thead>
      <tbody role="rowgroup">
        {runs.map((run) => (
          <tr key={run.id} role="row">
            <td role="cell" className="run-status-cell">
              <StatusBadge status={run.status} />
            </td>
            <td role="cell" className="run-name-cell" translate="no">
              {/* The link's ::after covers the whole row, so any part of it opens the run. */}
              <Link href={`/runs/${run.id}`} className="row-link run-link" title={run.model}>
                {run.model}
              </Link>
              <span className="run-meta">
                <span className="mono">{run.id.slice(0, 8)}</span>
                <span className="truncate" title={run.provider}>
                  {run.provider}
                </span>
                {run.target === "rag" && <span>RAG</span>}
                {run.git_ref && (
                  <span className="mono truncate" title={run.git_ref}>
                    {run.git_ref}
                  </span>
                )}
              </span>
            </td>
            <td role="cell" className="run-results-cell">
              <RunProgress run={run} />
            </td>
            <td role="cell" className="run-extra run-judge-cell">
              {run.judge_model ? (
                <span className="truncate" title={run.judge_model}>
                  {run.judge_model}
                </span>
              ) : (
                <span className="muted">Off</span>
              )}
            </td>
            <td role="cell" className="num nowrap run-extra">
              {formatDuration(...runSpan(run)) ?? NONE}
            </td>
            <td role="cell" className="num nowrap muted run-created-cell">
              <time dateTime={run.created_at}>{formatCreated(run.created_at)}</time>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Same row height and column count as the real table, so the page does not move when the runs arrive. */
export function RunsTableSkeleton({ rows }: { rows: number }) {
  return (
    <div className="skeleton-table" aria-hidden="true">
      <div className="skeleton-head" />
      {Array.from({ length: rows }, (_, index) => (
        <div key={index} className="skeleton-row skeleton-run">
          <span className="skeleton" style={{ width: "84px" }} />
          <span className="skeleton" style={{ width: "34%" }} />
          <span className="skeleton" style={{ width: "16%" }} />
          <span className="skeleton" style={{ width: "18%" }} />
        </div>
      ))}
    </div>
  );
}
