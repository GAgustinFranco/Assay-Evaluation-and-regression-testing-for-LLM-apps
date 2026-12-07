import Link from "next/link";

import { getServerApiClient } from "@/lib/auth/server.ts";
import { getProjectContext } from "@/lib/projects-server.ts";
import { isTerminal } from "@/lib/runs.ts";

import { ActionForm } from "../action-form.tsx";
import { NoProject } from "../no-project.tsx";
import { createRun } from "./actions.ts";
import { AutoRefresh } from "./auto-refresh.tsx";
import { RunProgress, StatusBadge } from "./run-status.tsx";

export default async function RunsPage() {
  const { current } = await getProjectContext();
  if (!current) {
    return (
      <>
        <h1>Runs</h1>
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

  return (
    <>
      <h1>Runs</h1>
      <AutoRefresh active={runs.some((run) => !isTerminal(run.status))} />
      {runs.length === 0 ? (
        <p className="muted">No runs in {current.name} yet.</p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Run</th>
              <th>Status</th>
              <th>Progress</th>
              <th>Model</th>
              <th>Repetitions</th>
              <th>Judge</th>
              <th>Created</th>
            </tr>
          </thead>
          <tbody>
            {runs.map((run) => (
              <tr key={run.id}>
                <td>
                  <Link href={`/runs/${run.id}`} className="mono">
                    {run.id.slice(0, 8)}
                  </Link>
                </td>
                <td>
                  <StatusBadge status={run.status} />
                </td>
                <td>
                  <RunProgress run={run} />
                </td>
                <td>
                  {run.provider}/{run.model}
                </td>
                <td>×{run.repetitions}</td>
                <td>{run.judge_model ?? "—"}</td>
                <td>{new Date(run.created_at).toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <section className="card">
        <h2>New run</h2>
        {datasets.length === 0 || prompts.length === 0 ? (
          <p className="muted">
            A run needs a <Link href="/datasets">dataset</Link> and a <Link href="/prompts">prompt</Link>.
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
