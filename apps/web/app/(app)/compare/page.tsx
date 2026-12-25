import Link from "next/link";

import { apiErrorMessage } from "@/lib/api/errors.ts";
import { getServerApiClient } from "@/lib/auth/server.ts";
import {
  abOrder,
  filterPairs,
  pairCases,
  pairCategories,
  parseCompareQuery,
  pickFromChoice,
  tallyPreferences,
  type Side,
} from "@/lib/compare.ts";
import { getProjectContext } from "@/lib/projects-server.ts";
import type { Run, RunResult } from "@/lib/runs.ts";

import { PageHeader } from "../../_components/page-header.tsx";
import { NoProject } from "../no-project.tsx";
import { recordPreference } from "./actions.ts";
import { CasePair, type OutputView, type SideView } from "./case-pair.tsx";

function runLabel(run: Run): string {
  return `${run.id.slice(0, 8)} · ${run.model} · ${run.status}`;
}

function outputs(results: RunResult[]): OutputView[] {
  return results.map((result) => ({
    repetition: result.repetition,
    output: result.output,
    error: result.error,
    failedChecks: result.checks.filter((check) => !check.passed).map((check) => check.name),
    judgeScore: result.judge_score,
  }));
}

export default async function ComparePage({ searchParams }: PageProps<"/compare">) {
  const [query, { current }] = await Promise.all([searchParams, getProjectContext()]);
  if (!current) {
    return (
      <>
        <PageHeader title="Compare" />
        <NoProject />
      </>
    );
  }
  const params = parseCompareQuery(query);
  const client = await getServerApiClient();
  const { data: runs = [] } = await client.GET("/projects/{project_id}/runs", {
    params: { path: { project_id: current.id } },
  });

  const picker = (
    <form className="inline-form card" method="get">
      <label>
        Baseline{" "}
        <select name="baseline" defaultValue={params.baseline ?? ""} required>
          <option value="">Choose a run</option>
          {runs.map((run) => (
            <option key={run.id} value={run.id}>
              {runLabel(run)}
            </option>
          ))}
        </select>
      </label>
      <label>
        Candidate{" "}
        <select name="candidate" defaultValue={params.candidate ?? ""} required>
          <option value="">Choose a run</option>
          {runs.map((run) => (
            <option key={run.id} value={run.id}>
              {runLabel(run)}
            </option>
          ))}
        </select>
      </label>
      <button type="submit" className="button">
        Compare
      </button>
    </form>
  );

  const header = (
    <>
      <PageHeader
        title="Compare"
        description="Two runs of the same dataset version, side by side. Outputs are shown blind as A and B in a random order per case; reveal the runs only after you pick."
      />
      {picker}
    </>
  );
  if (!params.baseline || !params.candidate) return header;

  const baselineId = params.baseline;
  const candidateId = params.candidate;
  const pairPath = { project_id: current.id, run_id: candidateId, baseline_id: baselineId };
  const [baselineRes, candidateRes, metricsRes, preferencesRes] = await Promise.all([
    client.GET("/projects/{project_id}/runs/{run_id}/results", {
      params: { path: { project_id: current.id, run_id: baselineId } },
    }),
    client.GET("/projects/{project_id}/runs/{run_id}/results", {
      params: { path: { project_id: current.id, run_id: candidateId } },
    }),
    client.GET("/projects/{project_id}/runs/{run_id}/compare/{baseline_id}", { params: { path: pairPath } }),
    client.GET("/projects/{project_id}/runs/{run_id}/compare/{baseline_id}/preferences", {
      params: { path: pairPath },
    }),
  ]);
  // The preferences endpoint checks the pair (same project, same dataset version, not the same run).
  if (!preferencesRes.data) {
    return (
      <>
        {header}
        <p role="alert" className="form-error">
          {apiErrorMessage(preferencesRes.response.status, preferencesRes.error)}
        </p>
      </>
    );
  }

  const preferences = preferencesRes.data;
  const choices = new Map(preferences.map((preference) => [preference.case_id, preference.choice]));
  const pairs = pairCases(baselineRes.data ?? [], candidateRes.data ?? []);
  const shown = filterPairs(pairs, params, new Set(choices.keys()));
  const tally = tallyPreferences(preferences);
  const runById = new Map(runs.map((run) => [run.id, run]));
  const identity = (side: Side) => {
    const run = runById.get(side === "baseline" ? baselineId : candidateId);
    return `${side} · run ${run ? runLabel(run) : "?"}`;
  };

  return (
    <>
      {header}
      <section className="card">
        <h2>Cases</h2>
        {/* GET filters keep the run pair in hidden fields, so a filtered view is a shareable URL. */}
        <form className="inline-form" method="get">
          <input type="hidden" name="baseline" value={baselineId} />
          <input type="hidden" name="candidate" value={candidateId} />
          <label>
            Category{" "}
            <select name="category" defaultValue={params.category ?? ""}>
              <option value="">All</option>
              {pairCategories(pairs).map((category) => (
                <option key={category} value={category}>
                  {category}
                </option>
              ))}
            </select>
          </label>
          <label>
            <input type="checkbox" name="failed" value="1" defaultChecked={params.failedOnly} /> Failed cases only
          </label>
          <label>
            <input type="checkbox" name="unrated" value="1" defaultChecked={params.unratedOnly} /> Unrated only
          </label>
          <button type="submit" className="button">
            Filter
          </button>
          <span className="muted small">
            {shown.length} of {pairs.length} cases · {preferences.length} rated
          </span>
        </form>
        {pairs.length === 0 && <p className="muted">These runs have no results for the same cases yet.</p>}
      </section>

      {shown.map((pair) => {
        const order = abOrder(baselineId, candidateId, pair.caseId);
        const sides = order.map((side, index) => ({
          label: index === 0 ? "A" : "B",
          identity: identity(side),
          outputs: outputs(side === "baseline" ? pair.baseline : pair.candidate),
        })) as [SideView, SideView];
        const choice = choices.get(pair.caseId);
        return (
          <CasePair
            key={pair.caseId}
            caseKey={pair.caseKey}
            category={pair.category}
            input={pair.input}
            sides={sides}
            currentPick={choice ? pickFromChoice(choice, order) : null}
            action={recordPreference.bind(null, current.id, baselineId, candidateId, pair.caseId)}
          />
        );
      })}

      <details className="card">
        <summary>Reveal totals (un-blinds the comparison)</summary>
        <p>
          Preferred baseline <strong>{tally.baseline}</strong> · candidate <strong>{tally.candidate}</strong> · tie{" "}
          <strong>{tally.tie}</strong>
        </p>
        {metricsRes.data && metricsRes.data.metrics.length > 0 && (
          <table className="table small">
            <thead>
              <tr>
                <th>Metric</th>
                <th>Baseline</th>
                <th>Candidate</th>
                <th>Difference</th>
                <th>{Math.round(metricsRes.data.confidence * 100)}% CI</th>
              </tr>
            </thead>
            <tbody>
              {metricsRes.data.metrics.map((metric) => (
                <tr key={metric.name}>
                  <td>{metric.name}</td>
                  <td>{metric.baseline_mean.toFixed(3)}</td>
                  <td>{metric.candidate_mean.toFixed(3)}</td>
                  <td className={metric.significant ? undefined : "muted"}>{metric.difference.toFixed(3)}</td>
                  <td>
                    [{metric.ci_low.toFixed(3)}, {metric.ci_high.toFixed(3)}]
                    {!metric.significant && <span className="muted"> · not significant</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="small">
          <Link href={`/runs/${baselineId}`}>Baseline run</Link> · <Link href={`/runs/${candidateId}`}>Candidate run</Link>
        </p>
      </details>
    </>
  );
}
