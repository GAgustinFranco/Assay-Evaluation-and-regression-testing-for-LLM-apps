import Link from "next/link";
import { notFound } from "next/navigation";

import { getServerApiClient } from "@/lib/auth/server.ts";
import { CHART_GROUPS, metricBars } from "@/lib/charts.ts";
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
  const groups = CHART_GROUPS.map((group) => ({
    id: group.id,
    title: group.title,
    bars: metricBars(metrics?.metrics ?? [], group.metrics),
  }));

  return (
    <>
      <p>
        <Link href="/runs">← Runs</Link>
      </p>
      <h1>
        Run <span className="mono">{run.id.slice(0, 8)}</span> <StatusBadge status={run.status} />
      </h1>
      <AutoRefresh active={active} />
      <RunProgress run={run} />
      {run.error && <p className="form-error">{run.error}</p>}
      <p className="muted small">
        {run.provider}/{run.model} · temperature {run.temperature} · ×{run.repetitions} repetitions ·{" "}
        {run.checks.length} checks · judge {run.judge_model ?? "off"}
      </p>
      <p className="small">
        <Link href={`/compare?candidate=${run.id}`}>Compare with another run →</Link> ·{" "}
        <Link href={`/review?run=${run.id}`}>Blind human review →</Link>
      </p>
      {active && (
        <ActionForm action={cancelRun.bind(null, current.id, run.id)} submitLabel="Cancel run">
          {null}
        </ActionForm>
      )}

      <section className="card">
        <h2>Metrics</h2>
        <p className="muted small">
          Mean per metric; error bars are {Math.round((metrics?.confidence ?? 0.95) * 100)}% bootstrap confidence
          intervals over cases (repetitions averaged first).
        </p>
        <RunCharts groups={groups} confidence={metrics?.confidence ?? 0.95} />
      </section>

      <section className="card">
        <h2>Results</h2>
        {/* A GET form: filters live in the URL, so a filtered view can be shared or reloaded. */}
        <form className="inline-form" method="get">
          <label>
            Category{" "}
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
            Status{" "}
            <select name="status" defaultValue={filter.status ?? ""}>
              <option value="">All</option>
              {RESULT_STATUSES.map((status) => (
                <option key={status} value={status}>
                  {STATUS_LABELS[status]}
                </option>
              ))}
            </select>
          </label>
          <button type="submit" className="button">
            Filter
          </button>
          <span className="muted small">
            {shown.length} of {results.length} results
          </span>
        </form>
        <table className="table small">
          <thead>
            <tr>
              <th>Case</th>
              <th>Category</th>
              <th>Rep.</th>
              <th>Status</th>
              <th>Checks</th>
              <th>Judge</th>
              <th>Latency</th>
              <th>Cost</th>
              <th>Output</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((result) => (
              <tr key={result.id}>
                <td className="mono">{result.case_key}</td>
                <td>{result.category}</td>
                <td>{result.repetition + 1}</td>
                <td>
                  <StatusBadge status={result.status} />
                </td>
                <td>{result.checks_passed === null ? "—" : result.checks_passed ? "pass" : "fail"}</td>
                <td>{result.judge_score?.toFixed(2) ?? "—"}</td>
                <td>{Math.round(result.latency_ms)} ms</td>
                <td>${result.cost_usd.toFixed(4)}</td>
                <td className="output-cell">
                  <details>
                    <summary>{(result.output ?? result.error ?? "").slice(0, 80) || "—"}</summary>
                    <pre className="code-block">{result.input}</pre>
                    {result.output && <pre className="code-block">{result.output}</pre>}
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
      </section>
    </>
  );
}
