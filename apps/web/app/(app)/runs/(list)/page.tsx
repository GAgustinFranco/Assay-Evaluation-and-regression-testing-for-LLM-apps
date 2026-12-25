import type { Metadata } from "next";
import Link from "next/link";

import { EmptyState } from "../../../_components/empty-state.tsx";
import { PageHeader } from "../../../_components/page-header.tsx";
import { getServerApiClient } from "@/lib/auth/server.ts";
import { formatCount } from "@/lib/format.ts";
import { getProjectContext } from "@/lib/projects-server.ts";
import { paginate } from "@/lib/results.ts";
import { isTerminal } from "@/lib/runs.ts";

import { ActionForm } from "../../action-form.tsx";
import { NoProject } from "../../no-project.tsx";
import { createRun } from "../actions.ts";
import { AutoRefresh } from "../auto-refresh.tsx";
import { RUNS_DESCRIPTION } from "../copy.ts";
import { Pagination } from "../pagination.tsx";
import { RunsTable } from "../runs-table.tsx";

const RUNS_PER_PAGE = 25;

export const metadata: Metadata = { title: "Runs · Assay" };

export default async function RunsPage({ searchParams }: PageProps<"/runs">) {
  const [{ page: pageQuery }, { current }] = await Promise.all([searchParams, getProjectContext()]);
  if (!current) {
    return (
      <>
        <PageHeader title="Runs" description={RUNS_DESCRIPTION} />
        <NoProject />
      </>
    );
  }

  const client = await getServerApiClient();
  const path = { project_id: current.id };
  const [{ data: runs = [] }, { data: datasets = [] }, { data: prompts = [] }, { data: rubrics = [] }] =
    await Promise.all([
      client.GET("/projects/{project_id}/runs", { params: { path } }),
      client.GET("/projects/{project_id}/datasets", { params: { path } }),
      client.GET("/projects/{project_id}/prompts", { params: { path } }),
      client.GET("/projects/{project_id}/rubrics", { params: { path } }),
    ]);
  const canStart = datasets.length > 0 && prompts.length > 0;
  const activeCount = runs.filter((run) => !isTerminal(run.status)).length;
  const page = paginate(runs, pageQuery, RUNS_PER_PAGE);

  return (
    <>
      <PageHeader
        title="Runs"
        description={RUNS_DESCRIPTION}
        actions={
          canStart && (
            <a href="#new-run" className="button">
              New run
            </a>
          )
        }
      >
        <span className="muted">
          {formatCount(runs.length)} {runs.length === 1 ? "run" : "runs"} in {current.name}
        </span>
        {activeCount > 0 && <span>{activeCount} in progress</span>}
        <AutoRefresh active={activeCount > 0} />
      </PageHeader>

      {runs.length === 0 ? (
        <EmptyState
          title="No runs yet"
          action={
            canStart && (
              <a href="#new-run" className="button button-outline">
                Start your first run
              </a>
            )
          }
        >
          A run evaluates one prompt version on one dataset version. Results, metrics and confidence intervals show
          up here as cases finish.
        </EmptyState>
      ) : (
        <>
          <RunsTable runs={page.items} label="Runs" />
          <Pagination page={page} unit="runs" href={(to) => (to > 1 ? `/runs?page=${to}` : "/runs")} />
        </>
      )}

      <section className="card" id="new-run" aria-labelledby="new-run-title">
        <h2 id="new-run-title">New run</h2>
        {!canStart ? (
          <p className="muted">
            A run needs a <Link href="/datasets">dataset</Link> and a <Link href="/prompts">prompt</Link>. Create both,
            then come back here.
          </p>
        ) : (
          <ActionForm action={createRun.bind(null, current.id)} submitLabel="Start run">
            <div className="columns">
              <label>
                Dataset
                <select name="dataset_id" required>
                  {datasets.map((dataset) => (
                    <option key={dataset.id} value={dataset.id}>
                      {dataset.name} (latest v{dataset.latest_version})
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Dataset version
                <input name="dataset_version" type="number" min={1} step={1} placeholder="Latest" />
              </label>
              <label>
                Prompt
                <select name="prompt_id" required>
                  {prompts.map((prompt) => (
                    <option key={prompt.id} value={prompt.id}>
                      {prompt.name} (latest v{prompt.latest_version})
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Prompt version
                <input name="prompt_version" type="number" min={1} step={1} placeholder="Latest" />
              </label>
              <label>
                Model
                <input
                  name="model"
                  maxLength={200}
                  placeholder="Configured default"
                  autoComplete="off"
                  spellCheck={false}
                />
              </label>
              <label>
                Rubric for the LLM judge
                <select name="rubric_id" defaultValue="">
                  <option value="">No judge</option>
                  {rubrics.map((rubric) => (
                    <option key={rubric.id} value={rubric.id}>
                      {rubric.name} (v{rubric.latest_version})
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Temperature
                <input name="temperature" type="number" min={0} max={2} step={0.1} defaultValue={0} />
              </label>
              <label>
                Repetitions per case (1–20)
                <input name="repetitions" type="number" min={1} max={20} step={1} defaultValue={3} />
              </label>
            </div>
          </ActionForm>
        )}
      </section>
    </>
  );
}
