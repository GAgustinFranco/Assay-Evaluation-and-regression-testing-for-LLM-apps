import type { Metadata } from "next";
import Form from "next/form";
import Link from "next/link";

import { expectData } from "@/lib/api/data.ts";
import { apiErrorMessage } from "@/lib/api/errors.ts";
import { getServerApiClient } from "@/lib/auth/server.ts";
import {
  abOrder,
  compareHref,
  filterPairs,
  groupAnswers,
  pairCases,
  pairCategories,
  parseCompareQuery,
  pickFromChoice,
  sharedRepetitions,
  tallyPreferences,
  type Answer,
} from "@/lib/compare.ts";
import { formatCount, runLabel } from "@/lib/format.ts";
import { getProjectContext } from "@/lib/projects-server.ts";
import { paginate } from "@/lib/results.ts";

import { EmptyState } from "../../_components/empty-state.tsx";
import { PageHeader } from "../../_components/page-header.tsx";
import { NoProject } from "../no-project.tsx";
import { RunSelect } from "../run-select.tsx";
import { Pagination } from "../runs/pagination.tsx";
import { FormPending, LinkPending } from "../runs/pending.tsx";
import { recordPreference, revealCase } from "./actions.ts";
import { CasePair } from "./case-pair.tsx";
import { COMPARE_DESCRIPTION } from "./copy.ts";
import { RefreshCases } from "./refresh-cases.tsx";
import { Differences, TallyText } from "./totals.tsx";

const CASES_PER_PAGE = 10;

export const metadata: Metadata = { title: "Compare · Assay" };

export default async function ComparePage({ searchParams }: PageProps<"/compare">) {
  const [query, { current }] = await Promise.all([searchParams, getProjectContext()]);
  if (!current) {
    return (
      <>
        <PageHeader title="Compare" description={COMPARE_DESCRIPTION} />
        <NoProject />
      </>
    );
  }
  const params = parseCompareQuery(query);
  const client = await getServerApiClient();
  const runs = expectData(
    await client.GET("/projects/{project_id}/runs", { params: { path: { project_id: current.id } } }),
  );
  const options = runs.map((run) => ({ id: run.id, label: runLabel(run) }));

  const header = (
    <>
      <PageHeader title="Compare" description={COMPARE_DESCRIPTION} />
      {runs.length > 1 && (
        <Form key={`${params.baseline}-${params.candidate}`} className="picker" action="/compare">
          <RunSelect label="Baseline" name="baseline" value={params.baseline} options={options} />
          <RunSelect label="Candidate" name="candidate" value={params.candidate} options={options} />
          <button type="submit" className={params.baseline && params.candidate ? "button button-outline" : "button"}>
            Compare
            <FormPending />
          </button>
        </Form>
      )}
    </>
  );
  if (runs.length < 2) {
    return (
      <>
        {header}
        <EmptyState
          title="A comparison needs two runs"
          action={
            <Link href="/runs" className="button">
              Go to runs
            </Link>
          }
        >
          {runs.length === 0 ? "This project has none yet." : "This project has one."} Run the same dataset version with
          another prompt or model, then compare them here.
        </EmptyState>
      </>
    );
  }
  if (!params.baseline || !params.candidate) {
    return (
      <>
        {header}
        <EmptyState title="Choose two runs">
          The baseline is the run you trust today. The candidate is the one that might replace it.
        </EmptyState>
      </>
    );
  }

  const baselineId = params.baseline;
  const candidateId = params.candidate;
  const pairPath = { project_id: current.id, run_id: candidateId, baseline_id: baselineId };
  const resultsOf = (runId: string) =>
    client.GET("/projects/{project_id}/runs/{run_id}/results", {
      params: { path: { project_id: current.id, run_id: runId } },
    });
  const [preferencesRes, baselineRes, candidateRes, metricsRes] = await Promise.all([
    client.GET("/projects/{project_id}/runs/{run_id}/compare/{baseline_id}/preferences", {
      params: { path: pairPath },
    }),
    resultsOf(baselineId),
    resultsOf(candidateId),
    params.totals
      ? client.GET("/projects/{project_id}/runs/{run_id}/compare/{baseline_id}", { params: { path: pairPath } })
      : null,
  ]);
  // The preferences endpoint checks the pair (same project, same dataset version, not the same run).
  if (!preferencesRes.data && preferencesRes.response.status < 500) {
    return (
      <>
        {header}
        <div className="callout callout-error" role="alert">
          <strong>These runs can’t be compared:</strong>{" "}
          {apiErrorMessage(preferencesRes.response.status, preferencesRes.error)}
        </div>
      </>
    );
  }

  const preferences = expectData(preferencesRes);
  const choices = new Map(preferences.map((preference) => [preference.case_id, preference.choice]));
  const pairs = pairCases(expectData(baselineRes), expectData(candidateRes));
  if (pairs.length === 0) {
    return (
      <>
        {header}
        <EmptyState title="No cases to compare yet">
          These runs have no results for the same cases. If one is still running, come back when it has stored some.
        </EmptyState>
      </>
    );
  }

  const shown = filterPairs(pairs, params, new Set(choices.keys()));
  // Rated cases leave the unrated list, so its first page is always the next one to work on.
  const page = paginate(shown, params.unratedOnly ? undefined : query.page, CASES_PER_PAGE);
  const rated = pairs.filter((pair) => choices.has(pair.caseId)).length;
  const filtered = params.category !== null || params.failedOnly || params.unratedOnly;
  const pair = { baseline: baselineId, candidate: candidateId, totals: params.totals };
  const categories = pairCategories(pairs);

  return (
    <>
      {header}
      <section className="section" aria-labelledby="totals-title">
        <div className="section-head-row totals-head">
          <h2 id="totals-title">Totals</h2>
          <Link
            href={compareHref({ ...params, totals: !params.totals, page: page.page })}
            scroll={false}
            className="button button-outline"
          >
            {params.totals ? "Hide totals" : "Show totals"}
            <LinkPending />
          </Link>
        </div>
        {metricsRes ? (
          <>
            <TallyText tally={tallyPreferences(preferences)} />
            {expectData(metricsRes).metrics.length === 0 ? (
              <EmptyState title="No metrics to compare">
                Metrics appear when both runs have scored the same cases.
              </EmptyState>
            ) : (
              <Differences metrics={expectData(metricsRes).metrics} confidence={expectData(metricsRes).confidence} />
            )}
          </>
        ) : (
          <p className="muted small">
            {rated < pairs.length
              ? "Hidden, because knowing which run is ahead can sway the picks you have left."
              : "You have rated every case."}
          </p>
        )}
      </section>

      <section className="section" id="cases" aria-labelledby="cases-title">
        <div className="section-head">
          <h2 id="cases-title" tabIndex={-1}>
            Cases
          </h2>
          <p className="muted small">
            {formatCount(rated)} of {formatCount(pairs.length)} rated. Which run is A changes from case to case, and
            equal answers are shown once.
          </p>
        </div>
        {/* A GET form: filters live in the URL, so a filtered view can be shared or reloaded. */}
        <Form
          key={`${params.category}-${params.failedOnly}-${params.unratedOnly}`}
          action="/compare"
          scroll={false}
          className="inline-form"
        >
          <input type="hidden" name="baseline" value={baselineId} />
          <input type="hidden" name="candidate" value={candidateId} />
          {params.totals && <input type="hidden" name="totals" value="1" />}
          {categories.length > 1 && (
            <label>
              Category
              <select name="category" defaultValue={params.category ?? ""}>
                <option value="">All</option>
                {categories.map((category) => (
                  <option key={category} value={category}>
                    {category}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label className="check-label">
            <input type="checkbox" name="failed" value="1" defaultChecked={params.failedOnly} />
            Failed in either run
          </label>
          <label className="check-label">
            <input type="checkbox" name="unrated" value="1" defaultChecked={params.unratedOnly} />
            Unrated
          </label>
          <button type="submit" className="button button-outline">
            Apply
            <FormPending />
          </button>
          {filtered && (
            <Link href={compareHref(pair)} scroll={false} className="small">
              Clear filters
            </Link>
          )}
        </Form>

        {shown.length === 0 && (
          <EmptyState
            title={params.unratedOnly && rated > 0 ? "Nothing left to rate here" : "No cases match these filters"}
          >
            {params.unratedOnly && rated === pairs.length
              ? "You have rated every case. Show the totals to see which run you preferred."
              : "Clear the filters to see the other cases."}
          </EmptyState>
        )}
        <div className="pair-list">
          {page.items.map((item) => {
            const order = abOrder(baselineId, candidateId, item.caseId);
            const count = sharedRepetitions(item);
            const choice = choices.get(item.caseId);
            const ids = [current.id, baselineId, candidateId, item.caseId] as const;
            return (
              <CasePair
                key={item.caseId}
                caseKey={item.caseKey}
                category={item.category}
                question={item.input}
                expected={item.candidate[0]?.expected_answer ?? ""}
                sides={order.map((side) => groupAnswers(item[side], count)) as [Answer[], Answer[]]}
                repetitions={count}
                currentPick={choice ? pickFromChoice(choice, order) : null}
                pick={recordPreference.bind(null, ...ids, !params.unratedOnly)}
                reveal={revealCase.bind(null, ...ids)}
              />
            );
          })}
        </div>
        {params.unratedOnly ? (
          page.total > 0 && (
            <div className="pagination">
              <span className="muted small">
                {formatCount(page.items.length)} of {formatCount(page.total)} unrated cases
              </span>
              <RefreshCases label={page.pages > 1 ? "Load the next ones" : "Update the list"} focusId="cases-title" />
            </div>
          )
        ) : (
          <Pagination page={page} unit="cases" href={(to) => `${compareHref({ ...params, page: to })}#cases`} />
        )}
      </section>
    </>
  );
}
