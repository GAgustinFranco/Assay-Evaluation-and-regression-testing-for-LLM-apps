import Link from "next/link";
import { notFound } from "next/navigation";

import { EmptyState } from "../../../_components/empty-state.tsx";
import { PageHeader } from "../../../_components/page-header.tsx";
import { getServerApiClient } from "@/lib/auth/server.ts";
import { CHART_GROUPS, formatMetricValue, metricBars } from "@/lib/charts.ts";
import { getProjectContext } from "@/lib/projects-server.ts";
import { RESULT_STATUSES, filterResults, isTerminal, parseResultFilter, resultCategories } from "@/lib/runs.ts";

import { ActionForm } from "../../action-form.tsx";
import { cancelRun } from "../actions.ts";
import { AutoRefresh } from "../auto-refresh.tsx";
import { RunProgress, StatusBadge } from "../run-status.tsx";
import { RunCharts } from "./run-charts.tsx";

const STATUS_LABELS: Record<string, string> = {
  completed: "Completed",
  failed: "Generation failed",
  checks_failed: "Checks failed",
};

export default async function RunPage({ params, searchParams }: PageProps<"/runs/[runId]">) {
  const [{ runId }, query, { current }] = await Promise.all([params, searchParams, getProjectContext()]);
  if (!current) notFound();

  const client = await getServerApiClient();
  const path = { project_id: current.id, run_id: runId };
  const [{ data: run }, { data: results = [] }, { data: metrics }] = await Promise.all([
    client.GET("/projects/{project_id}/runs/{run_id}", { params: { path } }),
    client.GET("/projects/{project_id}/runs/{run_id}/results", { params: { path } }),
    client.GET("/projects/{project_id}/runs/{run_id}/metrics", { params: { path } }),
  ]);
  if (!run) notFound();

  const active = !isTerminal(run.status);
  const filter = parseResultFilter(query);
  const shown = filterResults(results, filter);
  const filtered = filter.category !== null || filter.status !== null;
  const confidence = metrics?.confidence ?? 0.95;
  const confidencePct = Math.round(confidence * 100);
  const groups = CHART_GROUPS.map((group) => ({
    id: group.id,
    title: group.title,
    bars: metricBars(metrics?.metrics ?? [], group.metrics),
  }));
  const headline = groups.flatMap((group) => group.bars);

  return (
    <>
      <nav aria-label="Breadcrumb" className="breadcrumb">
        <Link href="/runs">Runs</Link>
        <span aria-hidden="true">/</span>
        <span className="mono">{run.id.slice(0, 8)}</span>
      </nav>
      <PageHeader
        title={
          <>
            Run <span className="mono">{run.id.slice(0, 8)}</span>
          </>
        }
        description={
          <>
            <span className="mono">
              {run.provider}/{run.model}
            </span>{" "}
            · temperature {run.temperature} · ×{run.repetitions} repetitions · {run.checks.length}{" "}
            {run.checks.length === 1 ? "check" : "checks"} · judge{" "}
            <span className="nowrap">{run.judge_model ?? "off"}</span>
          </>
        }
        actions={
          <>
            <Link href={`/compare?candidate=${run.id}`} className="button button-outline">
              Compare
            </Link>
            <Link href={`/review?run=${run.id}`} className="button button-outline">
              Blind review
            </Link>
            {active && (
              <div className="header-form">
                <ActionForm action={cancelRun.bind(null, current.id, run.id)} submitLabel="Cancel run">
                  {null}
                </ActionForm>
              </div>
            )}
          </>
        }
      >
        <StatusBadge status={run.status} />
        <RunProgress run={run} />
        <AutoRefresh active={active} />
      </PageHeader>

      {run.error && (
        <div className="callout callout-error" role="alert">
          <strong>Run failed.</strong> <span className="mono">{run.error}</span>
        </div>
      )}

      {headline.length > 0 && (
        <dl className="stat-grid" aria-label="Headline metrics">
          {headline.map((bar) => (
            <div key={bar.name} className="stat">
              <dt className="stat-label">{bar.label}</dt>
              <dd className="stat-value">{formatMetricValue(bar.name, bar.mean)}</dd>
              <dd className="stat-detail">
                {confidencePct}% CI {formatMetricValue(bar.name, bar.ciLow)} – {formatMetricValue(bar.name, bar.ciHigh)}
              </dd>
              <dd className="stat-detail">
                {bar.nCases} {bar.nCases === 1 ? "case" : "cases"}
              </dd>
            </div>
          ))}
        </dl>
      )}

      <section className="card" aria-labelledby="metrics-title">
        <div className="section-head">
          <h2 id="metrics-title">Metrics</h2>
          <p className="muted small">
            Mean per metric; error bars are {confidencePct}% bootstrap confidence intervals over cases (repetitions
            averaged first).
          </p>
        </div>
        <RunCharts groups={groups} confidence={confidence} />
      </section>

      <section className="card" aria-labelledby="results-title">
        <div className="section-head">
          <h2 id="results-title">Results</h2>
        </div>
        {/* A GET form: filters live in the URL, so a filtered view can be shared or reloaded. */}
        <form className="inline-form filter-bar" method="get">
          <label>
            Category
            <select name="category" defaultValue={filter.category ?? ""}>
              <option value="">All</option>
              {resultCategories(results).map((category) => (
                <option key={category} value={category}>
                  {category}
                </option>
              ))}
            </select>
          </label>
          <label>
            Status
            <select name="status" defaultValue={filter.status ?? ""}>
              <option value="">All</option>
              {RESULT_STATUSES.map((status) => (
                <option key={status} value={status}>
                  {STATUS_LABELS[status]}
                </option>
              ))}
            </select>
          </label>
          <button type="submit" className="button button-outline">
            Filter
          </button>
          {filtered && (
            <Link href={`/runs/${run.id}`} className="small">
              Clear filters
            </Link>
          )}
          <span className="muted small filter-count">
            {shown.length} of {results.length} results
          </span>
        </form>
        {results.length === 0 ? (
          <EmptyState title={active ? "Waiting for the first results" : "No results"}>
            {active
              ? "Results appear here as each case finishes; this page refreshes on its own."
              : "This run stored no results."}
          </EmptyState>
        ) : shown.length === 0 ? (
          <EmptyState title="No results match these filters" action={<Link href={`/runs/${run.id}`}>Clear filters</Link>} />
        ) : (
          <div className="table-scroll">
            <table className="table small results-table">
              <thead>
                <tr>
                  <th scope="col">Case</th>
                  <th scope="col">Category</th>
                  <th scope="col" className="num">
                    Rep.
                  </th>
                  <th scope="col">Status</th>
                  <th scope="col">Checks</th>
                  <th scope="col" className="num">
                    Judge
                  </th>
                  <th scope="col" className="num">
                    Latency
                  </th>
                  <th scope="col" className="num">
                    Cost
                  </th>
                  <th scope="col">Output</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((result) => (
                  <tr key={result.id}>
                    <td className="mono">{result.case_key}</td>
                    <td>{result.category ?? <span className="muted">—</span>}</td>
                    <td className="num">{result.repetition + 1}</td>
                    <td>
                      <StatusBadge status={result.status} />
                    </td>
                    <td>
                      {result.checks_passed === null ? (
                        <span className="muted">—</span>
                      ) : result.checks_passed ? (
                        <span className="badge badge-pass">Pass</span>
                      ) : (
                        <span className="badge badge-fail">Fail</span>
                      )}
                    </td>
                    <td className="num">{result.judge_score?.toFixed(2) ?? <span className="muted">—</span>}</td>
                    <td className="num nowrap">{Math.round(result.latency_ms)} ms</td>
                    <td className="num nowrap">${result.cost_usd.toFixed(4)}</td>
                    <td className="output-cell">
                      <details>
                        <summary>{(result.output ?? result.error ?? "").slice(0, 80) || "—"}</summary>
                        <p className="output-label">Input</p>
                        <pre className="code-block">{result.input}</pre>
                        {result.output && (
                          <>
                            <p className="output-label">Output</p>
                            <pre className="code-block">{result.output}</pre>
                          </>
                        )}
                        {result.error && <p className="form-error">{result.error}</p>}
                        {result.checks
                          .filter((check) => !check.passed)
                          .map((check) => (
                            <p key={check.name} className="text-error small">
                              ✗ {check.name}
                            </p>
                          ))}
                      </details>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
