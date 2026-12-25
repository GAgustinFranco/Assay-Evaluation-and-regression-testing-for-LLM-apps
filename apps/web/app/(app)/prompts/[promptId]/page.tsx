import Link from "next/link";
import { notFound } from "next/navigation";

import { getServerApiClient } from "@/lib/auth/server.ts";
import { parseUnifiedDiff } from "@/lib/diff.ts";
import { parseVersionParam } from "@/lib/forms.ts";
import { getProjectContext } from "@/lib/projects-server.ts";

import { PageHeader } from "../../../_components/page-header.tsx";
import { ActionForm } from "../../action-form.tsx";
import { addPromptVersion, updatePrompt } from "../actions.ts";

export default async function PromptPage({ params, searchParams }: PageProps<"/prompts/[promptId]">) {
  const [{ promptId }, query, { current }] = await Promise.all([params, searchParams, getProjectContext()]);
  if (!current) notFound();

  const client = await getServerApiClient();
  const path = { project_id: current.id, prompt_id: promptId };
  const [{ data: prompt }, { data: versions = [] }] = await Promise.all([
    client.GET("/projects/{project_id}/prompts/{prompt_id}", { params: { path } }),
    client.GET("/projects/{project_id}/prompts/{prompt_id}/versions", { params: { path } }),
  ]);
  if (!prompt) notFound();

  const latest = prompt.latest_version;
  const selectedNumber = parseVersionParam(query.version) ?? latest;
  const selected = versions.find((version) => version.version === selectedNumber);
  const latestTemplate = versions.find((version) => version.version === latest)?.template ?? "";

  // Default comparison: the previous version against the latest one.
  const from = parseVersionParam(query.from) ?? Math.max(1, latest - 1);
  const to = parseVersionParam(query.to) ?? latest;
  const { data: diff, error: diffError } =
    versions.length > 1
      ? await client.GET("/projects/{project_id}/prompts/{prompt_id}/diff", {
          params: { path, query: { from, to } },
        })
      : { data: undefined, error: undefined };
  const diffLines = diff ? parseUnifiedDiff(diff.diff) : [];

  return (
    <>
      <nav aria-label="Breadcrumb" className="breadcrumb">
        <Link href="/prompts">Prompts</Link>
        <span aria-hidden="true">/</span>
        <span className="mono">{prompt.id.slice(0, 8)}</span>
      </nav>
      <PageHeader title={prompt.name} description={prompt.description} />

      <div className="columns">
        <section className="card">
          <h2>Versions</h2>
          <table className="table">
            <thead>
              <tr>
                <th>Version</th>
                <th>Note</th>
                <th>Variables</th>
                <th>Created</th>
              </tr>
            </thead>
            <tbody>
              {[...versions].reverse().map((version) => (
                <tr key={version.id} className={version.version === selectedNumber ? "selected" : undefined}>
                  <td>
                    <Link href={`/prompts/${prompt.id}?version=${version.version}`}>v{version.version}</Link>
                  </td>
                  <td>{version.note || "—"}</td>
                  <td className="mono small">{version.variables.join(", ") || "—"}</td>
                  <td className="muted">{new Date(version.created_at).toLocaleString("en")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        <section className="card">
          <h2>Details</h2>
          <ActionForm action={updatePrompt.bind(null, current.id, prompt.id)} submitLabel="Save">
            <label>
              Name
              <input name="name" required maxLength={200} defaultValue={prompt.name} />
            </label>
            <label>
              Description
              <textarea name="description" rows={2} maxLength={2000} defaultValue={prompt.description} />
            </label>
          </ActionForm>
        </section>
      </div>

      {selected ? (
        <section>
          <h2>Template v{selected.version}</h2>
          <pre className="code-block">{selected.template}</pre>
        </section>
      ) : (
        <p className="form-error">Version {selectedNumber} not found.</p>
      )}

      {versions.length > 1 && (
        <section>
          <h2>Compare versions</h2>
          {/* A plain GET form: submitting it just changes the query string (?from=..&to=..). */}
          <form method="get" className="inline-form">
            <input type="hidden" name="version" value={selectedNumber} />
            <label>
              From{" "}
              <select name="from" defaultValue={from}>
                {versions.map((version) => (
                  <option key={version.id} value={version.version}>
                    v{version.version}
                  </option>
                ))}
              </select>
            </label>
            <label>
              To{" "}
              <select name="to" defaultValue={to}>
                {versions.map((version) => (
                  <option key={version.id} value={version.version}>
                    v{version.version}
                  </option>
                ))}
              </select>
            </label>
            <button type="submit" className="button">
              Show diff
            </button>
          </form>
          {diffError || !diff ? (
            <p className="form-error">Could not compare v{from} and v{to}.</p>
          ) : (
            <>
              {(diff.added_variables.length > 0 || diff.removed_variables.length > 0) && (
                <p className="small">
                  {diff.added_variables.length > 0 && (
                    <span className="diff-added">+ variables: {diff.added_variables.join(", ")} </span>
                  )}
                  {diff.removed_variables.length > 0 && (
                    <span className="diff-removed">− variables: {diff.removed_variables.join(", ")}</span>
                  )}
                </p>
              )}
              {diffLines.length === 0 ? (
                <p className="muted">
                  v{diff.from_version} and v{diff.to_version} have identical templates.
                </p>
              ) : (
                <pre className="code-block diff" aria-label={`Diff from v${diff.from_version} to v${diff.to_version}`}>
                  {diffLines.map((line, index) => (
                    // Each span is display:block, so it is its own line; " " keeps empty lines visible.
                    <span key={index} className={`diff-${line.kind}`}>
                      {line.text || " "}
                    </span>
                  ))}
                </pre>
              )}
            </>
          )}
        </section>
      )}

      <section className="card">
        <h2>New version</h2>
        <p className="muted small">Versions are immutable: saving creates v{latest + 1}.</p>
        {/* key remounts the form after a new version, so the textarea shows the new latest template. */}
        <ActionForm
          key={latest}
          action={addPromptVersion.bind(null, current.id, prompt.id)}
          submitLabel="Save as new version"
        >
          <label>
            Template
            <textarea name="template" rows={10} required className="mono" defaultValue={latestTemplate} />
          </label>
          <label>
            Note
            <input name="note" maxLength={500} placeholder="What changed and why" />
          </label>
        </ActionForm>
      </section>
    </>
  );
}
