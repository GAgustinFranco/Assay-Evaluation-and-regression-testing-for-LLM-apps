import type { Metadata } from "next";
import Form from "next/form";
import Link from "next/link";

import { expectData } from "@/lib/api/data.ts";
import { apiErrorMessage } from "@/lib/api/errors.ts";
import { getServerApiClient } from "@/lib/auth/server.ts";
import { buildRetestQueue } from "@/lib/calibration.ts";
import { blindRunLabel, formatCount } from "@/lib/format.ts";
import { getProjectContext } from "@/lib/projects-server.ts";
import {
  buildReviewQueue,
  currentItem,
  lastSaved,
  LABEL_TEXT,
  MAX_SAMPLE_SIZE,
  nextUnlabelled,
  parseReviewQuery,
  reviewHref,
  toReviewItem,
  type HumanLabelValue,
} from "@/lib/review.ts";
import type { RunResult } from "@/lib/runs.ts";

import { EmptyState } from "../../_components/empty-state.tsx";
import { PageHeader } from "../../_components/page-header.tsx";
import { LongText } from "../long-text.tsx";
import { NoProject } from "../no-project.tsx";
import { RunSelect } from "../run-select.tsx";
import { FormPending } from "../runs/pending.tsx";
import { recordLabel } from "./actions.ts";
import { REVIEW_DESCRIPTION } from "./copy.ts";
import { FocusItem } from "./focus-item.tsx";
import { LabelForm } from "./label-form.tsx";

const ITEM_TITLE = "review-item-title";

export const metadata: Metadata = { title: "Review · Assay" };

// A server component: judge scores are read here to choose the sample but never sent to the browser.
// Only `toReviewItem` (no scores) and links reach the page. Runs are listed without their model.
export default async function ReviewPage({ searchParams }: PageProps<"/review">) {
  const [query, { current }] = await Promise.all([searchParams, getProjectContext()]);
  if (!current) {
    return (
      <>
        <PageHeader title="Review" description={REVIEW_DESCRIPTION} />
        <NoProject />
      </>
    );
  }
  const params = parseReviewQuery(query);
  const client = await getServerApiClient();
  const runs = expectData(
    await client.GET("/projects/{project_id}/runs", { params: { path: { project_id: current.id } } }),
  );

  const header = (
    <>
      <PageHeader
        title={params.retest ? "Review again" : "Review"}
        description={
          params.retest
            ? "Label outputs you have labelled before, as if you saw them for the first time. Your first labels stay hidden, and the two are compared in Calibration."
            : REVIEW_DESCRIPTION
        }
      />
      {runs.length > 0 && (
        <Form key={`${params.run}-${params.size}`} className="picker" action="/review">
          <RunSelect
            label="Run"
            name="run"
            value={params.run}
            options={runs.map((run) => ({ id: run.id, label: blindRunLabel(run) }))}
          />
          <label className="picker-field picker-number">
            Outputs
            <input
              type="number"
              inputMode="numeric"
              name="size"
              autoComplete="off"
              min={1}
              max={MAX_SAMPLE_SIZE}
              required
              defaultValue={params.size}
            />
          </label>
          {params.retest && <input type="hidden" name="retest" value="1" />}
          <button type="submit" className={params.run ? "button button-outline" : "button"}>
            {params.run ? "Change" : "Start"}
            <FormPending />
          </button>
        </Form>
      )}
    </>
  );
  if (runs.length === 0) {
    return (
      <>
        {header}
        <EmptyState
          title="Nothing to review yet"
          action={
            <Link href="/runs" className="button">
              Go to runs
            </Link>
          }
        >
          Outputs come from runs. Start one, then come back to label a sample of it.
        </EmptyState>
      </>
    );
  }
  if (!params.run) {
    return (
      <>
        {header}
        <EmptyState title="Choose a run to start">
          You get one output at a time, next to its expected answer. The sample covers every category of the dataset.
        </EmptyState>
      </>
    );
  }

  const path = { project_id: current.id, run_id: params.run };
  const [resultsRes, labelsRes] = await Promise.all([
    client.GET("/projects/{project_id}/runs/{run_id}/results", { params: { path } }),
    client.GET("/projects/{project_id}/runs/{run_id}/labels", { params: { path, query: { mine: true } } }),
  ]);
  if (!resultsRes.data && resultsRes.response.status < 500) {
    return (
      <>
        {header}
        <div className="callout callout-error" role="alert">
          <strong>This run can’t be reviewed:</strong> {apiErrorMessage(resultsRes.response.status, resultsRes.error)}
        </div>
      </>
    );
  }
  const results = expectData(resultsRes);
  const allLabels = expectData(labelsRes);

  // In retest mode the queue holds results already labelled once and `labels` holds only the retest labels,
  // so the first label is never shown.
  const queue = params.retest
    ? buildRetestQueue(results, allLabels, params.size, params.run)
    : buildReviewQueue(results, params.size, params.run);
  if (queue.length === 0) {
    return (
      <>
        {header}
        {params.retest ? (
          <EmptyState
            title="You have not labelled this run yet"
            action={
              <Link href={reviewHref({ ...params, retest: false })} className="button">
                Label it first
              </Link>
            }
          >
            Reviewing again compares your new labels with your first ones.
          </EmptyState>
        ) : (
          <EmptyState title="No outputs to review">
            This run has no completed outputs. If it is still running, come back when it has stored some.
          </EmptyState>
        )}
      </>
    );
  }

  const labels = allLabels.filter((label) => label.is_retest === params.retest);
  const labelled = new Map<string, HumanLabelValue>(labels.map((label) => [label.result_id, label.label]));
  const done = queue.filter((result) => labelled.has(result.id)).length;
  const next = currentItem(queue, labelled, params.result);
  const position = next ? queue.indexOf(next) : -1;
  const item = next ? toReviewItem(next) : null;
  const last = lastSaved(queue, labels);
  const lastResult = queue.find((result) => result.id === last?.result_id);
  const at = (index: number) => (queue[index] ? reviewHref(params, queue[index].id) : null);
  const hasMore = queue.length === params.size && params.size < MAX_SAMPLE_SIZE;
  const judged = runs.find((run) => run.id === params.run)?.rubric_version_id;

  return (
    <>
      {header}
      <div className="review-progress">
        <span className="progress">
          <span className="progress-track" aria-hidden="true">
            <span className="progress-fill" style={{ width: `${(done / queue.length) * 100}%` }} />
          </span>
          <span className="progress-label">
            {formatCount(done)} of {formatCount(queue.length)} labelled
          </span>
        </span>
        {last && lastResult && (
          <span className="last-label small">
            <span role="status" className="muted">
              Last label: {lastResult.case_key}, {LABEL_TEXT[last.label].toLowerCase()}
            </span>
            {last.result_id !== item?.resultId && <Link href={reviewHref(params, last.result_id)}>Change it</Link>}
          </span>
        )}
      </div>
      <FocusItem id={item?.resultId ?? "done"} target={ITEM_TITLE} />

      {item ? (
        <article className="review-item" aria-labelledby={ITEM_TITLE}>
          <header className="pair-header">
            <h2 id={ITEM_TITLE} tabIndex={-1}>
              Output {position + 1} of {queue.length}
            </h2>
            <span className="muted small review-case">
              <span className="mono truncate" title={item.caseKey} translate="no">
                {item.caseKey}
              </span>
              {item.category && (
                <span className="truncate" title={item.category}>
                  {item.category}
                </span>
              )}
            </span>
          </header>
          <div className="review-prompt">
            <p className="output-label small">Prompt</p>
            <LongText key={item.resultId} text={item.input} label="the prompt" lines={12} />
          </div>
          <div className="pair-sides">
            <section className="answer">
              <h3>Output</h3>
              {item.output.trim() ? (
                <p className="case-text" dir="auto">
                  {item.output}
                </p>
              ) : (
                <p className="muted">Empty output.</p>
              )}
            </section>
            <section className="answer answer-expected">
              <h3>Expected answer</h3>
              {item.expectedAnswer.trim() ? (
                <p className="case-text" dir="auto">
                  {item.expectedAnswer}
                </p>
              ) : (
                <p className="muted">This case has none. Judge the output by the prompt alone.</p>
              )}
            </section>
          </div>
          {/* Keyed by result: the next item starts with a fresh selection. */}
          <LabelForm
            key={item.resultId}
            current={labelled.get(item.resultId) ?? null}
            previousHref={at(position - 1)}
            skipHref={at(position + 1)}
            action={recordLabel.bind(
              null,
              current.id,
              params.run,
              item.resultId,
              params.retest,
              params.result ? reviewHref(params, nextUnlabelled(queue, labelled, item.resultId)?.id) : null,
            )}
          />
        </article>
      ) : (
        <div className="empty-state">
          <h2 id={ITEM_TITLE} tabIndex={-1} className="empty-state-title">
            {queue.length === 1
              ? "The only output is labelled"
              : `All ${formatCount(queue.length)} outputs are labelled`}
          </h2>
          <p className="empty-state-text">
            {judged
              ? "Calibration now compares these labels with the judge. Open an output below to change its label."
              : "This run has no judge to compare with. Open an output below to change its label."}
          </p>
          <div className="empty-state-action button-row">
            {judged && (
              <Link href="/calibration" className="button">
                See calibration
              </Link>
            )}
            {hasMore && (
              <Link
                href={reviewHref({ ...params, size: Math.min(MAX_SAMPLE_SIZE, params.size + 20) })}
                className="button button-outline"
              >
                Add 20 more outputs
              </Link>
            )}
          </div>
        </div>
      )}

      <details key={item ? "working" : "done"} className="review-queue" open={!item}>
        <summary>All outputs in this review</summary>
        <QueueTable
          queue={queue}
          labelled={labelled}
          currentId={item?.resultId}
          href={(id) => reviewHref(params, id)}
        />
      </details>
    </>
  );
}

function QueueTable({
  queue,
  labelled,
  currentId,
  href,
}: {
  queue: RunResult[];
  labelled: Map<string, HumanLabelValue>;
  currentId: string | undefined;
  href: (id: string) => string;
}) {
  return (
    <table className="table small queue-table">
      <thead>
        <tr>
          <th scope="col" className="num">
            #
          </th>
          <th scope="col">Case</th>
          <th scope="col">Category</th>
          <th scope="col">Your label</th>
        </tr>
      </thead>
      <tbody>
        {queue.map((result, index) => (
          <tr key={result.id} className={result.id === currentId ? "selected" : undefined}>
            <td className="num">{index + 1}</td>
            <td>
              <Link
                href={href(result.id)}
                className="mono row-link"
                title={result.case_key ?? undefined}
                translate="no"
              >
                {result.case_key}
              </Link>
            </td>
            <td>
              <span className="truncate" title={result.category ?? undefined}>
                {result.category}
              </span>
            </td>
            <td>{LABEL_TEXT[labelled.get(result.id) as HumanLabelValue] ?? <span className="muted">Not yet</span>}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
