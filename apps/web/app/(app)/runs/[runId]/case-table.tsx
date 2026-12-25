// Results grouped by case: one row says how a case went over its repetitions, and opening it shows why.
import { formatMeasure, humanize } from "@/lib/format.ts";
import { METRIC_LABELS } from "@/lib/charts.ts";
import { weakestRepetition, type CaseSummary } from "@/lib/results.ts";
import type { RunResult } from "@/lib/runs.ts";

import { StatusBadge } from "../run-status.tsx";

/** Which columns this run can fill; a column that would be empty on every row is left out. */
export interface CaseColumns {
  judge: boolean;
  checks: boolean;
  cost: boolean;
}

const PREVIEW_LENGTH = 240;
const NONE = <span className="muted">—</span>;

export function CaseTable({ cases, columns }: { cases: CaseSummary[]; columns: CaseColumns }) {
  const width = 2 + Number(columns.judge) + Number(columns.checks) + Number(columns.cost);
  return (
    // Explicit roles: on narrow screens CSS turns the rows into grids, which would drop the table semantics.
    <table className="table case-table" role="table" aria-label="Results by case">
      <thead role="rowgroup">
        <tr role="row">
          <th scope="col" role="columnheader">
            Case
          </th>
          {columns.judge && (
            <th scope="col" role="columnheader" className="num case-score">
              Judge score
            </th>
          )}
          {columns.checks && (
            <th scope="col" role="columnheader" className="case-checks">
              Checks passed
            </th>
          )}
          <th scope="col" role="columnheader" className="num case-number">
            Mean latency
          </th>
          {columns.cost && (
            <th scope="col" role="columnheader" className="num case-number">
              Mean cost
            </th>
          )}
        </tr>
      </thead>
      {cases.map((item) => (
        <CaseRows key={item.id} item={item} columns={columns} width={width} />
      ))}
    </table>
  );
}

function CaseRows({ item, columns, width }: { item: CaseSummary; columns: CaseColumns; width: number }) {
  const weakest = weakestRepetition(item);
  const preview = (weakest.output ?? weakest.error ?? "").slice(0, PREVIEW_LENGTH);
  return (
    <tbody role="rowgroup">
      <tr role="row" className="case-row">
        <th scope="row" role="rowheader">
          <span className="case-name">
            <span className="mono truncate" title={item.key} translate="no">
              {item.key}
            </span>
            {item.category && (
              <span className="muted truncate case-category" title={item.category}>
                {item.category}
              </span>
            )}
            {item.failed > 0 && <StatusBadge status="failed" label={`${item.failed} failed`} />}
          </span>
        </th>
        {columns.judge && (
          <td role="cell" className="num case-score">
            <span className="case-score-value">
              <RepetitionBars repetitions={item.repetitions} />
              {item.score === null ? NONE : item.score.toFixed(2)}
            </span>
          </td>
        )}
        {columns.checks && (
          <td role="cell" className="case-checks">
            {item.checksTotal === 0 ? (
              NONE
            ) : (
              <StatusBadge
                status={item.checksPassed === item.checksTotal ? "pass" : "fail"}
                label={`${item.checksPassed} of ${item.checksTotal}`}
              />
            )}
          </td>
        )}
        <td role="cell" className="num case-number case-latency">
          {item.latencyMs === null ? NONE : formatMeasure("latency_ms", item.latencyMs)}
        </td>
        {columns.cost && (
          <td role="cell" className="num case-number">
            {item.costUsd === null ? NONE : formatMeasure("cost_usd", item.costUsd)}
          </td>
        )}
      </tr>
      <tr role="row" className="case-detail">
        <td role="cell" colSpan={width}>
          <details>
            <summary>
              <span className="visually-hidden">Details of {item.key}: </span>
              <span className="truncate">{preview || "Empty output"}</span>
            </summary>
            <CaseDetail item={item} />
          </details>
        </td>
      </tr>
    </tbody>
  );
}

/** One small column per repetition, so a case that is steadily wrong looks different from one that wavers. */
function RepetitionBars({ repetitions }: { repetitions: RunResult[] }) {
  if (repetitions.length < 2) return null; // a single one would repeat the number beside it
  return (
    <span className="repetitions" aria-hidden="true">
      {repetitions.map((result) => {
        const failed = result.status === "failed";
        const score = result.judge_score;
        const text = failed ? "failed" : (score?.toFixed(2) ?? "no score");
        const height = failed ? 1 : Math.min(1, Math.max(0, score ?? 0));
        return (
          <span
            key={result.id}
            className={!failed && score === null ? "repetition repetition-none" : "repetition"}
            title={`Repetition ${result.repetition + 1}: ${text}`}
          >
            {(failed || score !== null) && (
              <span
                className={failed ? "repetition-failed" : "repetition-score"}
                style={{ height: `${height * 100}%` }}
              />
            )}
          </span>
        );
      })}
    </span>
  );
}

function CaseDetail({ item }: { item: CaseSummary }) {
  return (
    <div className="case-body">
      <div className="case-question">
        <div>
          <p className="output-label">Input</p>
          <p className="case-text" dir="auto">
            {item.input || "Empty input"}
          </p>
        </div>
        {item.expected && (
          <div>
            <p className="output-label">Expected answer</p>
            <p className="case-text" dir="auto">
              {item.expected}
            </p>
          </div>
        )}
      </div>
      {item.repetitions.map((result) => (
        <RepetitionDetail key={result.id} result={result} alone={item.repetitions.length === 1} />
      ))}
    </div>
  );
}

/** A repetition's output, then every reason it lost points: judge criteria, RAG metrics, failed checks. */
function RepetitionDetail({ result, alone }: { result: RunResult; alone: boolean }) {
  const failedChecks = result.checks.filter((check) => !check.passed);
  const criteria = result.judge_criteria ?? [];
  const ragMetrics = result.rag_metrics ?? [];
  const hasReasons = failedChecks.length + criteria.length + ragMetrics.length > 0 || result.judge_error !== null;
  return (
    <section className="repetition-detail">
      <div className="repetition-head">
        <h3>{alone ? "Output" : `Repetition ${result.repetition + 1}`}</h3>
        {result.status === "failed" && <StatusBadge status="failed" label="Generation failed" />}
        {result.judge_score !== null && <span>Judge score {result.judge_score.toFixed(2)}</span>}
        {result.status === "completed" && (
          <span className="muted">{formatMeasure("latency_ms", result.latency_ms)}</span>
        )}
      </div>
      {result.error && <pre className="code-block text-error">{result.error}</pre>}
      {result.status === "completed" && (
        <pre className="code-block" dir="auto">
          {result.output || "Empty output"}
        </pre>
      )}
      {hasReasons && (
        <dl className="reasons">
          {criteria.map((criterion) => (
            <Reason key={criterion.criterion} name={humanize(criterion.criterion)} score={criterion.score}>
              <strong>{humanize(criterion.level)}.</strong> {criterion.justification}
            </Reason>
          ))}
          {result.judge_error && (
            <Reason name="Judge" score={null}>
              <span className="text-error">{result.judge_error}</span>
            </Reason>
          )}
          {ragMetrics.map((metric) => (
            <Reason
              key={metric.metric}
              name={METRIC_LABELS[metric.metric] ?? humanize(metric.metric)}
              score={metric.score ?? null}
            >
              {metric.error ? <span className="text-error">{metric.error}</span> : metric.reason}
            </Reason>
          ))}
          {failedChecks.map((check) => (
            <Reason key={check.name} name={check.name} score="Failed">
              {check.details}
            </Reason>
          ))}
        </dl>
      )}
    </section>
  );
}

function Reason({
  name,
  score,
  children,
}: {
  name: string;
  score: number | "Failed" | null;
  children: React.ReactNode;
}) {
  return (
    <div>
      <dt>{name}</dt>
      <dd className={score === "Failed" ? "reason-score text-error" : "reason-score"}>
        {typeof score === "number" ? score.toFixed(2) : (score ?? "—")}
      </dd>
      <dd className="reason-text">{children}</dd>
    </div>
  );
}
