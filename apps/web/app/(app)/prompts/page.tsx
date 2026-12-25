import Link from "next/link";

import { getServerApiClient } from "@/lib/auth/server.ts";
import { getProjectContext } from "@/lib/projects-server.ts";

import { PageHeader } from "../../_components/page-header.tsx";
import { ActionForm } from "../action-form.tsx";
import { NoProject } from "../no-project.tsx";
import { createPrompt } from "./actions.ts";

export default async function PromptsPage() {
  const { current } = await getProjectContext();
  if (!current) {
    return (
      <>
        <PageHeader title="Prompts" />
        <NoProject />
      </>
    );
  }

  const client = await getServerApiClient();
  const { data: prompts = [] } = await client.GET("/projects/{project_id}/prompts", {
    params: { path: { project_id: current.id } },
  });

  return (
    <>
      <PageHeader title="Prompts" description="Versioned templates, so two runs can be compared fairly." />
      {prompts.length === 0 ? (
        <p className="muted">No prompts in {current.name} yet.</p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Description</th>
              <th>Latest version</th>
            </tr>
          </thead>
          <tbody>
            {prompts.map((prompt) => (
              <tr key={prompt.id}>
                <td>
                  <Link href={`/prompts/${prompt.id}`}>{prompt.name}</Link>
                </td>
                <td className="muted">{prompt.description || "—"}</td>
                <td>v{prompt.latest_version}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <section className="card">
        <h2>New prompt</h2>
        <ActionForm action={createPrompt.bind(null, current.id)} submitLabel="Create prompt">
          <label>
            Name
            <input name="name" required maxLength={200} />
          </label>
          <label>
            Description
            <textarea name="description" rows={2} maxLength={2000} />
          </label>
          <label>
            Template <span className="muted small">(use {"{{variable}}"} placeholders)</span>
            <textarea name="template" rows={8} required className="mono" />
          </label>
        </ActionForm>
      </section>
    </>
  );
}
