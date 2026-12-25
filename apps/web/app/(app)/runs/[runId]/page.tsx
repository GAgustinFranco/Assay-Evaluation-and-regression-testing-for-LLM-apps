import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { EmptyState } from "../../../_components/empty-state.tsx";
import { PageHeader } from "../../../_components/page-header.tsx";
import { getServerApiClient } from "@/lib/auth/server.ts";
import { CHART_GROUPS, metricBars } from "@/lib/charts.ts";
import { formatCount, formatDuration, formatMeasure } from "@/lib/format.ts";
import { getProjectContext } from "@/lib/projects-server.ts";
import { RESULT_STATUSES, filterResults, isTerminal, parseResultFilter, resultCategories } from "@/lib/runs.ts";

import { ActionForm } from "../../action-form.tsx";
import { cancelRun } from "../actions.ts";
import { AutoRefresh } from "../auto-refresh.tsx";
import { metricsCaption } from "../copy.ts";
import { Measurements } from "../measurements.tsx";
import { RunProgress, StatusBadge } from "../run-status.tsx";

const STATUS_LABELS: Record<string, string> = {
  completed: "Completed",
  failed: "Generation failed",
  checks_failed: "Checks failed",
};

export async function generateMetadata({ params }: PageProps<"/runs/[runId]">): Promise<Metadata> {
  const { runId } = await params;
  return { title: `Run ${runId.slice(0, 8)} · Assay` };
}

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
  const bars = CHART_GROUPS.flatMap((group) => metricBars(metrics?.metrics ?? [], group.metrics));

  return (
    <>
      <nav aria-label="Breadcrumb" className="breadcrumb">
        <Link href="/runs">Runs</Link>
        <span aria-hidden="true">/</span>
        <span className="mono">{run.id.slice(0, 8)}</span>
      </nav>
      <PageHeader
        title={<span translate="no">{run.model}</span>}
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
                <ActionForm action={cancelRun.bind(null, current.id, run.id)} submitLabel="Cancel run" confirmText="Cancel this run? Results stored so far are kept.">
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

      <dl className="spec">
        <div>
          <dt>Provider</dt>
          <dd>{run.provider}</dd>
        </div>
        <div>
          <dt>Judge</dt>
          <dd>{run.judge_model ?? "Off"}</dd>
        </div>
        <div>
          <dt>Temperature</dt>
          <dd>{Number(run.temperature.toFixed(2))}</dd>
        </div>
        <div>
          <dt>Repetitions</dt>
          <dd>{run.repetitions}</dd>
        </div>
        <div>
          <dt>Checks</dt>
          <dd>{run.checks.length}</dd>
        </div>
        <div>
          <dt>Duration</dt>
          <dd>{formatDuration(run.started_at, run.finished_at) ?? "—"}</dd>
        </div>
        {/* Always eight entries, so the skeleton reserves the right height whatever the run is. */}
        <div>
          <dt>Target</dt>
          <dd>{run.target === "rag" ? "RAG pipeline" : "Model"}</dd>
        </div>
        <div>
          <dt>Git ref</dt>
          <dd className={run.git_ref ? "mono" : undefined}>{run.git_ref ?? "None"}</dd>
        </div>
      </dl>

      {run.error && (
        <div className="callout callout-error" role="alert">
          <strong>Run failed.</strong> <span className="mono">{run.error}</span>
        </div>
      )}

      <section className="section" aria-labelledby="metrics-title">
        <div className="section-head">
          <h2 id="metrics-title">Metrics</h2>
          <p className="muted small">{metricsCaption(confidence)}</p>
        </div>
        <Measurements bars={bars} confidence={confidence} />
      </section>

      <section className="section" aria-labelledby="results-title">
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
            Apply
          </button>
          {filtered && (
            <Link href={`/runs/${run.id}`} className="small">
              Clear filters
            </Link>
          )}
          <span className="muted small filter-count">
            {formatCount(shown.length)} of {formatCount(results.length)} results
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
          // Two rows per result: its numbers, then the output at full width instead of in a narrow column.
          <div className="table-scroll results-scroll">
            <table className="table small results-table">
              <thead>
                <tr>
                  <th scope="col">Case</th>
                  <th scope="col">Category</th>
                  <th scope="col" className="num">
                    Repetition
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
                </tr>
              </thead>
              {shown.map((result) => (
                <tbody key={result.id}>
                  <tr>
                    <th scope="row">
                      <span className="mono truncate" title={result.case_key}>
                        {result.case_key}
                      </span>
                    </th>
                    <td>
                      {result.category ? (
                        <span className="truncate" title={result.category}>
                          {result.category}
                        </span>
                      ) : (
                        <span className="muted">—</span>
                      )}
                    </td>
                    <td className="num">{result.repetition + 1}</td>
                    <td>
                      <StatusBadge status={result.status} />
                    </td>
                    <td>
                      {result.checks_passed === null ? (
                        <span className="muted">—</span>
                      ) : (
                        <StatusBadge status={result.checks_passed ? "pass" : "fail"} />
                      )}
                    </td>
                    <td className="num">{result.judge_score?.toFixed(2) ?? <span className="muted">—</span>}</td>
                    <td className="num nowrap">{formatMeasure("latency_ms", result.latency_ms)}</td>
                    <td className="num nowrap">{formatMeasure("cost_usd", result.cost_usd)}</td>
                  </tr>
                  <tr className="result-detail">
                    <td colSpan={8}>
                      <details>
                        <summary>
                          <span className="truncate">
                            {(result.output ?? result.error ?? "").slice(0, 240) || "Empty output"}
                          </span>
                        </summary>
                        <p className="output-label">Input</p>
                        <pre className="code-block">{result.input}</pre>
                        {result.output && (
                          <>
                            <p className="output-label">Output</p>
                            <pre className="code-block">{result.output}</pre>
                          </>
                        )}
                        {result.error && (
                          <>
                            <p className="output-label">Error</p>
                            <pre className="code-block text-error">{result.error}</pre>
                          </>
                        )}
                        {result.checks.some((check) => !check.passed) && (
                          <>
                            <p className="output-label">Failed checks</p>
                            <ul className="failed-checks">
                              {result.checks
                                .filter((check) => !check.passed)
                                .map((check) => (
                                  <li key={check.name}>{check.name}</li>
                                ))}
                            </ul>
                          </>
                        )}
                      </details>
                    </td>
                  </tr>
                </tbody>
              ))}
            </table>
          </div>
        )}
      </section>
    </>
  );
}
