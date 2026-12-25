import Link from "next/link";

import { getServerApiClient } from "@/lib/auth/server.ts";
import { getProjectContext } from "@/lib/projects-server.ts";

import { PageHeader } from "../../_components/page-header.tsx";
import { ActionForm } from "../action-form.tsx";
import { NoProject } from "../no-project.tsx";
import { createDataset } from "./actions.ts";

export default async function DatasetsPage() {
  const { current } = await getProjectContext();
  if (!current) {
    return (
      <>
        <PageHeader title="Datasets" />
        <NoProject />
      </>
    );
  }

  const client = await getServerApiClient();
  const { data: datasets = [] } = await client.GET("/projects/{project_id}/datasets", {
    params: { path: { project_id: current.id } },
  });

  return (
    <>
      <PageHeader title="Datasets" description="The questions and expected answers every run is scored on." />
      {datasets.length === 0 ? (
        <p className="muted">No datasets in {current.name} yet.</p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Description</th>
              <th>Latest version</th>
              <th>Holdout</th>
            </tr>
          </thead>
          <tbody>
            {datasets.map((dataset) => (
              <tr key={dataset.id}>
                <td>
                  <Link href={`/datasets/${dataset.id}`}>{dataset.name}</Link>
                </td>
                <td className="muted">{dataset.description || "—"}</td>
                <td>v{dataset.latest_version}</td>
                <td>{Math.round(dataset.holdout_fraction * 100)}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <section className="card">
        <h2>New dataset</h2>
        {/* bind() pre-fills the first argument: the action receives the project id. */}
        <ActionForm action={createDataset.bind(null, current.id)} submitLabel="Create dataset">
          <label>
            Name
            <input name="name" required maxLength={200} />
          </label>
          <label>
            Description
            <textarea name="description" rows={2} maxLength={2000} />
          </label>
          <label>
            Holdout (% of cases kept out of prompt tuning)
            <input name="holdout_percent" type="number" min={0} max={50} step={1} defaultValue={20} />
          </label>
        </ActionForm>
      </section>
    </>
  );
}
