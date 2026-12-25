import type { Metadata } from "next";
import Form from "next/form";
import Link from "next/link";
import { cache } from "react";

import { expectData, expectFound } from "@/lib/api/data.ts";
import { getServerApiClient } from "@/lib/auth/server.ts";
import { diffCounts, diffRows } from "@/lib/diff.ts";
import { formatCreated } from "@/lib/format.ts";
import { parseVersionParam } from "@/lib/forms.ts";
import { plural } from "@/lib/online-eval.ts";
import { getProjectContext } from "@/lib/projects-server.ts";
import { comparedVersions, templateParts } from "@/lib/prompts.ts";
import { visibleVersions } from "@/lib/versions.ts";
import { notFound } from "next/navigation";

import { EmptyState } from "../../../_components/empty-state.tsx";
import { PageHeader } from "../../../_components/page-header.tsx";
import { ActionForm } from "../../action-form.tsx";
import { Field } from "../../field.tsx";
import { LongText } from "../../long-text.tsx";
import { FormPending, LinkPending } from "../../runs/pending.tsx";
import { addPromptVersion, updatePrompt } from "../actions.ts";
import { TemplateField } from "../template-field.tsx";
import { TemplateDiff } from "./template-diff.tsx";

/** `cache` shares one request between the page and its title. */
const loadPrompt = cache(async (promptId: string) => {
  const { current } = await getProjectContext();
  if (!current) notFound();
  const client = await getServerApiClient();
  const path = { project_id: current.id, prompt_id: promptId };
  return { client, path, prompt: expectFound(await client.GET("/projects/{project_id}/prompts/{prompt_id}", { params: { path } })) };
});

export async function generateMetadata({ params }: PageProps<"/prompts/[promptId]">): Promise<Metadata> {
  const { prompt } = await loadPrompt((await params).promptId);
  return { title: `${prompt.name} · Assay` };
}

export default async function PromptPage({ params, searchParams }: PageProps<"/prompts/[promptId]">) {
  const [{ promptId }, query] = await Promise.all([params, searchParams]);
  const { client, path, prompt } = await loadPrompt(promptId);
  const versions = expectData(
    await client.GET("/projects/{project_id}/prompts/{prompt_id}/versions", { params: { path } }),
  ).toReversed(); // newest first

  const latest = prompt.latest_version;
  const selectedNumber = parseVersionParam(query.version) ?? latest;
  const selected = versions.find((version) => version.version === selectedNumber);
  const shown = visibleVersions(versions, selectedNumber, query.versions === "all");

  // Without an explicit choice, compare the selected version with the one before it.
  const suggested = comparedVersions(selectedNumber, latest);
  const from = parseVersionParam(query.from) ?? suggested.from;
  const to = parseVersionParam(query.to) ?? suggested.to;
  const canCompare = [from, to].every((number) => versions.some((version) => version.version === number));
  const diff =
    versions.length > 1 && canCompare
      ? expectData(
          await client.GET("/projects/{project_id}/prompts/{prompt_id}/diff", { params: { path, query: { from, to } } }),
        )
      : null;
  const rows = diff ? diffRows(diff.diff) : [];
  const counts = diffCounts(rows);

  return (
    <>
      <nav aria-label="Breadcrumb" className="breadcrumb">
        <Link href="/prompts">Prompts</Link>
        <span aria-hidden="true">/</span>
        <span className="mono">{prompt.id.slice(0, 8)}</span>
      </nav>
      <PageHeader
        title={<span dir="auto">{prompt.name}</span>}
        description={prompt.description && <LongText text={prompt.description} label="the description" />}
        actions={
          <a href="#new-version" className="button">
            New version
          </a>
        }
      >
        <span className="muted">
          {plural(versions.length, "version")}, latest is v{latest}
        </span>
      </PageHeader>

      <section className="section" aria-labelledby="versions-title">
        <div className="section-head">
          <h2 id="versions-title">Versions</h2>
        </div>
        <table className="table versions-table" role="table" aria-labelledby="versions-title">
          <thead role="rowgroup">
            <tr role="row">
              <th scope="col" role="columnheader" className="version-number">
                Version
              </th>
              <th scope="col" role="columnheader">
                Note
              </th>
              <th scope="col" role="columnheader" className="version-variables">
                Variables
              </th>
              <th scope="col" role="columnheader" className="num version-created">
                Created
              </th>
            </tr>
          </thead>
          <tbody role="rowgroup">
            {shown.map((version) => {
              const variables = version.variables.join(", ");
              return (
                <tr key={version.id} role="row" className={version.version === selectedNumber ? "selected" : undefined}>
                  <td role="cell" className="version-number">
                    <Link
                      href={`/prompts/${prompt.id}?version=${version.version}${query.versions === "all" ? "&versions=all" : ""}`}
                      scroll={false}
                      className="row-link"
                      aria-current={version.version === selectedNumber || undefined}
                    >
                      v{version.version}
                      <LinkPending />
                    </Link>
                  </td>
                  <td role="cell" className="version-note">
                    <span className="truncate" title={version.note || undefined} dir="auto">
                      {version.note || <span className="muted">No note</span>}
                    </span>
                  </td>
                  <td role="cell" className="version-variables">
                    <span className={`truncate ${variables ? "mono" : "muted"}`} title={variables || undefined}>
                      {variables || "None"}
                    </span>
                  </td>
                  <td role="cell" className="num nowrap muted version-created">
                    <time dateTime={version.created_at}>{formatCreated(version.created_at)}</time>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {shown.length < versions.length && (
          <Link href={`/prompts/${prompt.id}?version=${selectedNumber}&versions=all`} scroll={false} className="small">
            Show all {versions.length} versions
          </Link>
        )}
      </section>

      {selected ? (
        <section className="section" aria-labelledby="template-title">
          <div className="section-head">
            <h2 id="template-title">Template v{selected.version}</h2>
            {selected.note && (
              <p className="muted small note-text" dir="auto">
                {selected.note}
              </p>
            )}
          </div>
          {/* Focusable, so a template taller than the box can be scrolled with the keyboard. */}
          <pre className="code-block template" translate="no" tabIndex={0} role="region" aria-labelledby="template-title" dir="auto">
            {templateParts(selected.template).map((part, index) =>
              part.variable ? (
                <span key={index} className="template-variable">
                  {part.text}
                </span>
              ) : (
                part.text
              ),
            )}
          </pre>
        </section>
      ) : (
        <section className="section">
          <EmptyState
            title={`There is no version ${selectedNumber}`}
            action={
              <Link href={`/prompts/${prompt.id}`} scroll={false} className="button button-outline">
                See v{latest}
              </Link>
            }
          >
            Pick one from the list above, or go to the latest.
          </EmptyState>
        </section>
      )}

      {versions.length > 1 && (
        <section className="section" id="changes" aria-labelledby="changes-title">
          <div className="section-head">
            <h2 id="changes-title">
              Changes from v{from} to v{to}
            </h2>
            {diff && rows.length > 0 && (
              <p className="muted small">
                {plural(counts.added, "line")} added, {plural(counts.removed, "line")} removed.
                {diff.added_variables.length > 0 && (
                  <>
                    {" "}
                    New variables: <span className="mono">{diff.added_variables.join(", ")}</span>.
                  </>
                )}
                {diff.removed_variables.length > 0 && (
                  <>
                    {" "}
                    Variables no longer used: <span className="mono">{diff.removed_variables.join(", ")}</span>.
                  </>
                )}
              </p>
            )}
          </div>
          {/* A GET form: the comparison lives in the URL, so it can be shared or reloaded. */}
          <Form key={`${from}-${to}`} action={`/prompts/${prompt.id}`} scroll={false} className="inline-form">
            <input type="hidden" name="version" value={selectedNumber} />
            {query.versions === "all" && <input type="hidden" name="versions" value="all" />}
            <VersionSelect label="From" name="from" value={from} versions={versions} />
            <VersionSelect label="To" name="to" value={to} versions={versions} />
            <button type="submit" className="button button-outline">
              Compare
              <FormPending />
            </button>
          </Form>
          {!diff ? (
            <EmptyState title={`Can’t compare v${from} and v${to}`}>
              One of them does not exist. Choose two versions from the lists above.
            </EmptyState>
          ) : rows.length === 0 ? (
            <EmptyState title="No differences">
              {diff.diff === ""
                ? `v${from} and v${to} have the same template.`
                : `v${from} and v${to} differ only in how their lines end, which can’t be seen.`}
            </EmptyState>
          ) : (
            <TemplateDiff rows={rows} from={from} to={to} />
          )}
        </section>
      )}

      <section className="card section" id="new-version" aria-labelledby="new-version-title">
        <h2 id="new-version-title">New version</h2>
        <p className="muted small">
          Starts from v{latest}. Saved versions never change, so past runs stay comparable.
        </p>
        {/* key remounts the form after a new version, so the textarea shows the new latest template. */}
        <ActionForm
          key={latest}
          action={addPromptVersion.bind(null, path.project_id, prompt.id)}
          submitLabel={`Save as v${latest + 1}`}
        >
          <TemplateField rows={10} base={versions.find((version) => version.version === latest)} />
          <Field
            label="Note (optional)"
            name="note"
            noun="note"
            maxLength={500}
            placeholder="What changed and why…"
            autoComplete="off"
          />
        </ActionForm>
      </section>

      <section className="card" aria-labelledby="details-title">
        <h2 id="details-title">Name and description</h2>
        <ActionForm action={updatePrompt.bind(null, path.project_id, prompt.id)} submitLabel="Save details">
          <Field
            id="details-name"
            label="Name"
            name="name"
            noun="name"
            required
            maxLength={200}
            autoComplete="off"
            defaultValue={prompt.name}
          />
          <Field
            as="textarea"
            id="details-description"
            label="Description (optional)"
            name="description"
            noun="description"
            rows={2}
            maxLength={2000}
            defaultValue={prompt.description}
          />
        </ActionForm>
      </section>
    </>
  );
}

interface VersionSelectProps {
  label: string;
  name: string;
  value: number;
  versions: { id: string; version: number; note: string }[];
}

function VersionSelect({ label, name, value, versions }: VersionSelectProps) {
  return (
    <label>
      {label}
      <select name={name} defaultValue={value}>
        {versions.map((version) => (
          <option key={version.id} value={version.version}>
            v{version.version}
          </option>
        ))}
      </select>
    </label>
  );
}
