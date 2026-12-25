import Link from "next/link";

import { apiErrorMessage } from "@/lib/api/errors.ts";
import { getServerApiClient } from "@/lib/auth/server.ts";
import { buildRetestQueue } from "@/lib/calibration.ts";
import { getProjectContext } from "@/lib/projects-server.ts";
import {
  buildReviewQueue,
  currentItem,
  parseReviewQuery,
  toReviewItem,
  type HumanLabelValue,
  type ReviewQuery,
} from "@/lib/review.ts";
import type { Run } from "@/lib/runs.ts";

import { PageHeader } from "../../_components/page-header.tsx";
import { NoProject } from "../no-project.tsx";
import { recordLabel } from "./actions.ts";
import { LabelForm } from "./label-form.tsx";

function runLabel(run: Run): string {
  return `${run.id.slice(0, 8)} · ${run.model} · ${run.status}`;
}

function reviewHref(params: ReviewQuery, result?: string): string {
  const query = new URLSearchParams({
    run: params.run ?? "",
    size: String(params.size),
  });
  if (params.retest) query.set("retest", "1");
  if (result) query.set("result", result);
  return `/review?${query}`;
}

// A server component: judge scores are read here to order the queue but never sent to the browser.
// Only `toReviewItem` (no scores) and the result id reach the rendered page and the client form.
export default async function ReviewPage({ searchParams }: PageProps<"/review">) {
  const [query, { current }] = await Promise.all([searchParams, getProjectContext()]);
  if (!current) {
    return (
      <>
        <PageHeader title="Review" />
        <NoProject />
      </>
    );
  }
  const params = parseReviewQuery(query);
  const client = await getServerApiClient();
  const { data: runs = [] } = await client.GET("/projects/{project_id}/runs", {
    params: { path: { project_id: current.id } },
  });

  const header = (
    <>
      <PageHeader
        title={params.retest ? "Review: retest" : "Review"}
        description={
          <>
            Blind human review: grade each output against the expected answer without seeing the judge.{" "}
            {params.retest
              ? "The retest sample is a seeded shuffle of outputs you labelled before."
              : "The sample is stratified by category, borderline cases first."}{" "}
            Keys: <kbd>1</kbd> correct, <kbd>2</kbd> partial, <kbd>3</kbd> incorrect, <kbd>Enter</kbd> save and next.
          </>
        }
      />
      {params.retest && (
        <p className="card small">
          Test-retest: you are labelling again a sample of outputs you already labelled. Your first labels are hidden;
          answer as if you saw each output for the first time. Agreement shows on the Calibration page.
        </p>
      )}
      <form className="inline-form card" method="get">
        <label>
          Run{" "}
          <select name="run" defaultValue={params.run ?? ""} required>
            <option value="">Choose a run</option>
            {runs.map((run) => (
              <option key={run.id} value={run.id}>
                {runLabel(run)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Sample size <input type="number" name="size" min={1} max={200} defaultValue={params.size} />
        </label>
        {params.retest && <input type="hidden" name="retest" value="1" />}
        <button type="submit" className="button">
          Start
        </button>
      </form>
    </>
  );
  if (!params.run) return header;

  const path = { project_id: current.id, run_id: params.run };
  const [resultsRes, labelsRes] = await Promise.all([
    client.GET("/projects/{project_id}/runs/{run_id}/results", {
      params: { path },
    }),
    client.GET("/projects/{project_id}/runs/{run_id}/labels", {
      params: { path, query: { mine: true } },
    }),
  ]);
  if (!resultsRes.data || !labelsRes.data) {
    const failed = resultsRes.data ? labelsRes : resultsRes;
    return (
      <>
        {header}
        <p role="alert" className="form-error">
          {apiErrorMessage(failed.response.status, failed.error)}
        </p>
      </>
    );
  }

  // In retest mode the queue holds results already labelled once and `labelled` holds only the retest labels,
  // so the first label is never shown.
  const queue = params.retest
    ? buildRetestQueue(resultsRes.data, labelsRes.data, params.size, params.run)
    : buildReviewQueue(resultsRes.data, params.size, params.run);
  const labelled = new Map<string, HumanLabelValue>(
    labelsRes.data.filter((label) => label.is_retest === params.retest).map((label) => [label.result_id, label.label]),
  );
  const done = queue.filter((result) => labelled.has(result.id)).length;
  const next = currentItem(queue, labelled, params.result);
  const item = next ? toReviewItem(next) : null;

  return (
    <>
      {header}
      <p className="muted small">
        {done} of {queue.length} labelled
        {queue.length === 0 &&
          (params.retest
            ? " · label some outputs in the normal review first"
            : " · this run has no completed outputs to review yet")}
      </p>

      {item ? (
        <article className="card">
          <header className="pair-header">
            <h3>
              <span className="mono">{item.caseKey}</span> <span className="muted small">{item.category}</span>
              {item.repetition > 0 && <span className="muted small"> · repetition {item.repetition + 1}</span>}
            </h3>
            <span className="muted small">
              {queue.findIndex((result) => result.id === item.resultId) + 1} / {queue.length}
            </span>
          </header>
          <details>
            <summary className="small muted">Prompt sent</summary>
            <pre className="code-block">{item.input}</pre>
          </details>
          <div className="columns">
            <section className="pair-side">
              <h4>Output</h4>
              <pre className="code-block">{item.output}</pre>
            </section>
            <section className="pair-side">
              <h4>Expected answer</h4>
              <pre className="code-block">{item.expectedAnswer}</pre>
            </section>
          </div>
          {/* Keyed by result: the next item starts with a fresh selection. */}
          <LabelForm
            key={item.resultId}
            current={labelled.get(item.resultId) ?? null}
            action={recordLabel.bind(
              null,
              current.id,
              params.run,
              item.resultId,
              params.retest,
              params.result ? reviewHref(params) : null,
            )}
          />
        </article>
      ) : (
        queue.length > 0 && (
          <p className="card">
            All {queue.length} sampled outputs are labelled. Pick one below to change its label, or raise the sample
            size.
          </p>
        )
      )}

      {queue.length > 0 && (
        <details className="card" open={!item}>
          <summary>Queue</summary>
          <table className="table small">
            <thead>
              <tr>
                <th>#</th>
                <th>Case</th>
                <th>Category</th>
                <th>Your label</th>
              </tr>
            </thead>
            <tbody>
              {queue.map((result, index) => (
                <tr key={result.id} className={result.id === item?.resultId ? "selected" : undefined}>
                  <td>{index + 1}</td>
                  <td className="mono">
                    <Link href={reviewHref(params, result.id)}>{result.case_key}</Link>
                    {result.repetition > 0 && <span className="muted"> #{result.repetition + 1}</span>}
                  </td>
                  <td>{result.category}</td>
                  <td>{labelled.get(result.id) ?? <span className="muted">—</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
    </>
  );
}
