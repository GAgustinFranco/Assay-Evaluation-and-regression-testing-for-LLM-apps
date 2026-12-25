import Link from "next/link";

import { EmptyState } from "../../_components/empty-state.tsx";
import { PageHeader } from "../../_components/page-header.tsx";
import { getServerApiClient } from "@/lib/auth/server.ts";
import { getProjectContext } from "@/lib/projects-server.ts";
import { isTerminal } from "@/lib/runs.ts";

import { ActionForm } from "../action-form.tsx";
import { NoProject } from "../no-project.tsx";
import { createRun } from "./actions.ts";
import { AutoRefresh } from "./auto-refresh.tsx";
import { RunProgress, StatusBadge } from "./run-status.tsx";

const DESCRIPTION = "Each run sends every dataset case to a model N times, then scores the outputs.";

// Intl.DateTimeFormat is the built-in date formatter: shorter and steadier than toLocaleString().
const CREATED = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" });

export default async function RunsPage() {
  const { current } = await getProjectContext();
  if (!current) {
    return (
      <>
        <PageHeader title="Runs" description={DESCRIPTION} />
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

  return (
    <>
      <PageHeader
        title="Runs"
        description={DESCRIPTION}
        actions={
          canStart && (
            <a href="#new-run" className="button">
              New run
            </a>
          )
        }
      >
        <span className="muted">
          {runs.length} {runs.length === 1 ? "run" : "runs"} in {current.name}
        </span>
        {activeCount > 0 && <span className="muted">· {activeCount} in progress</span>}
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
        <div className="table-scroll">
          <table className="table runs-table">
            <thead>
              <tr>
                <th scope="col">Run</th>
                <th scope="col">Status</th>
                <th scope="col">Progress</th>
                <th scope="col">Model</th>
                <th scope="col" className="num">
                  Repetitions
                </th>
                <th scope="col">Judge</th>
                <th scope="col">Created</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr key={run.id}>
                  <td>
                    <Link href={`/runs/${run.id}`} className="mono run-link">
                      {run.id.slice(0, 8)}
                    </Link>
                  </td>
                  <td>
                    <StatusBadge status={run.status} />
                  </td>
                  <td>
                    <RunProgress run={run} compact />
                  </td>
                  <td>
                    <span className="muted">{run.provider}/</span>
                    {run.model}
                  </td>
                  <td className="num">×{run.repetitions}</td>
                  <td>{run.judge_model ?? <span className="muted">Off</span>}</td>
                  <td className="nowrap muted">
                    <time dateTime={run.created_at}>{CREATED.format(new Date(run.created_at))}</time>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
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
                Dataset version (empty = latest)
                <input name="dataset_version" type="number" min={1} step={1} />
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
                Prompt version (empty = latest)
                <input name="prompt_version" type="number" min={1} step={1} />
              </label>
              <label>
                Model (empty = configured default)
                <input name="model" maxLength={200} />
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
