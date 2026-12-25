import type { Metadata } from "next";
import Form from "next/form";
import Link from "next/link";
import { notFound } from "next/navigation";

import { EmptyState } from "../../../_components/empty-state.tsx";
import { PageHeader } from "../../../_components/page-header.tsx";
import { expectData, expectFound } from "@/lib/api/data.ts";
import { getServerApiClient } from "@/lib/auth/server.ts";
import { CHART_GROUPS, METRIC_LABELS, metricBars } from "@/lib/charts.ts";
import { formatCount, formatDuration } from "@/lib/format.ts";
import { getProjectContext } from "@/lib/projects-server.ts";
import {
  filterCases,
  groupByCase,
  paginate,
  passRate,
  runHref,
  runSpan,
  scoreByCategory,
  weakestFirst,
} from "@/lib/results.ts";
import { isTerminal, parseResultFilter, resultCategories, type ResultStatusFilter } from "@/lib/runs.ts";

import { ActionForm } from "../../action-form.tsx";
import { cancelRun } from "../actions.ts";
import { AutoRefresh } from "../auto-refresh.tsx";
import { metricsCaption } from "../copy.ts";
import { Measurements } from "../measurements.tsx";
import { Pagination } from "../pagination.tsx";
import { FormPending, LinkPending } from "../pending.tsx";
import { RunProgress, StatusBadge } from "../run-status.tsx";
import { CaseTable } from "./case-table.tsx";
import { CategoryScores } from "./category-scores.tsx";

const CASES_PER_PAGE = 25;

/** Outcome filters, each with what to say when no case matches. */
const OUTCOMES: { status: ResultStatusFilter | null; label: string; none: string }[] = [
  { status: null, label: "All", none: "No cases in this category" },
  { status: "checks_failed", label: "Checks failed", none: "No case failed its checks" },
  { status: "failed", label: "Generation failed", none: "No generation failed" },
];

export async function generateMetadata({ params }: PageProps<"/runs/[runId]">): Promise<Metadata> {
  const { runId } = await params;
  return { title: `Run ${runId.slice(0, 8)} · Assay` };
}

export default async function RunPage({ params, searchParams }: PageProps<"/runs/[runId]">) {
  const [{ runId }, query, { current }] = await Promise.all([params, searchParams, getProjectContext()]);
  if (!current) notFound();

  const client = await getServerApiClient();
  const path = { project_id: current.id, run_id: runId };
  const [runResult, resultsResult, metricsResult] = await Promise.all([
    client.GET("/projects/{project_id}/runs/{run_id}", { params: { path } }),
    client.GET("/projects/{project_id}/runs/{run_id}/results", { params: { path } }),
    client.GET("/projects/{project_id}/runs/{run_id}/metrics", { params: { path } }),
  ]);
  const run = expectFound(runResult);
  const results = expectData(resultsResult);
  const metrics = expectData(metricsResult);

  const active = !isTerminal(run.status);
  const filter = parseResultFilter(query);
  const cases = groupByCase(results);
  const inCategory = filterCases(cases, { category: filter.category, status: null });
  const matching = filterCases(inCategory, filter);
  // While results still arrive the order stays put, so rows are not re-sorted under the reader.
  const page = paginate(active ? matching : weakestFirst(matching), query.page, CASES_PER_PAGE);
  const filtered = filter.category !== null || filter.status !== null;
  const columns = {
    judge: run.judge_model !== null,
    checks: run.checks.length > 0,
    cost: results.some((result) => result.cost_usd > 0),
  };
  const confidence = metrics.confidence;
  const bars = CHART_GROUPS.flatMap((group) => metricBars(metrics.metrics, group.metrics));

  // Categories are compared by judge score, or by checks when the run has no judge. Only once the run is over:
  // until then each refresh could add a row and push the results below it.
  const categoryMetric = columns.judge ? "judge_score" : "checks_pass_rate";
  const categoryScores = active ? [] : scoreByCategory(cases, columns.judge ? (item) => item.score : passRate);
  const categories = resultCategories(results);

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
                <ActionForm
                  action={cancelRun.bind(null, current.id, run.id)}
                  submitLabel="Cancel run"
                  pendingLabel="Cancelling…"
                  confirmText="Cancel this run? Results stored so far are kept."
                >
                  {null}
                </ActionForm>
              </div>
            )}
          </>
        }
      >
        <span role="status">
          <StatusBadge status={run.status} />
        </span>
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
          <dd>{formatDuration(...runSpan(run)) ?? "—"}</dd>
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
          {(active || bars.length > 0) && <p className="muted small">{metricsCaption(confidence)}</p>}
        </div>
        {active || bars.length > 0 ? (
          <Measurements bars={bars} confidence={confidence} />
        ) : (
          <EmptyState title="No metrics">This run ended before it stored a result to measure.</EmptyState>
        )}
      </section>

      {categoryScores.length > 1 && (
        <CategoryScores
          runId={run.id}
          scores={categoryScores}
          metric={METRIC_LABELS[categoryMetric]!}
          runMean={bars.find((bar) => bar.name === categoryMetric)?.mean ?? null}
          filter={filter}
        />
      )}

      <section className="section" id="results" aria-labelledby="results-title">
        <div className="section-head">
          <h2 id="results-title">Results by case</h2>
          {results.length > 0 && (
            <p className="muted small">
              {active ? "Cases show in the order they arrive." : "Weakest cases first."}
              {columns.judge && run.repetitions > 1 && " Each small bar is one repetition’s judge score."}
            </p>
          )}
        </div>
        {results.length === 0 ? (
          <EmptyState title={active ? "Waiting for the first results" : "No results"}>
            {active
              ? "Results appear here as each case finishes; this page refreshes on its own."
              : "This run ended before any case finished. Start a new one from the runs page."}
          </EmptyState>
        ) : (
          <>
            <div className="filter-bar">
              <nav className="segments" aria-label="Filter cases by outcome">
                {OUTCOMES.map(({ status, label }) => (
                  <Link
                    key={label}
                    href={runHref(run.id, { category: filter.category, status })}
                    scroll={false}
                    aria-current={filter.status === status || undefined}
                  >
                    {label}
                    <LinkPending />
                    <span className="segment-count">
                      {formatCount(filterCases(inCategory, { category: null, status }).length)}
                    </span>
                  </Link>
                ))}
              </nav>
              {categories.length > 1 && (
                // A GET form: filters live in the URL, so a filtered view can be shared or reloaded.
                // The key resets the select when the category changes through a link instead.
                <Form key={filter.category} action={`/runs/${run.id}`} scroll={false} className="category-form">
                  {filter.status && <input type="hidden" name="status" value={filter.status} />}
                  <label htmlFor="category">Category</label>
                  <select id="category" name="category" defaultValue={filter.category ?? ""}>
                    <option value="">All</option>
                    {categories.map((category) => (
                      <option key={category} value={category}>
                        {category}
                      </option>
                    ))}
                  </select>
                  <button type="submit" className="button button-outline">
                    Apply
                    <FormPending />
                  </button>
                </Form>
              )}
              {filtered && (
                <Link href={runHref(run.id)} scroll={false} className="small">
                  Clear filters
                </Link>
              )}
            </div>
            {page.total === 0 ? (
              <EmptyState
                title={OUTCOMES.find(({ status }) => status === filter.status)?.none ?? "No cases match these filters"}
              />
            ) : (
              <CaseTable cases={page.items} columns={columns} />
            )}
            <Pagination page={page} unit="cases" href={(to) => `${runHref(run.id, { ...filter, page: to })}#results`} />
          </>
        )}
      </section>
    </>
  );
}
