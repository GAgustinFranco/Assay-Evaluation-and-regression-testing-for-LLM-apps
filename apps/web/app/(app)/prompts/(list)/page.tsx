import type { Metadata } from "next";
import Link from "next/link";

import { expectData } from "@/lib/api/data.ts";
import { getServerApiClient } from "@/lib/auth/server.ts";
import { formatCreated } from "@/lib/format.ts";
import { plural } from "@/lib/online-eval.ts";
import { getProjectContext } from "@/lib/projects-server.ts";
import { paginate } from "@/lib/results.ts";

import { EmptyState } from "../../../_components/empty-state.tsx";
import { PageHeader } from "../../../_components/page-header.tsx";
import { ActionForm } from "../../action-form.tsx";
import { Field } from "../../field.tsx";
import { NoProject } from "../../no-project.tsx";
import { Pagination } from "../../runs/pagination.tsx";
import { createPrompt } from "../actions.ts";
import { PROMPTS_DESCRIPTION } from "./copy.ts";
import { TemplateField } from "../template-field.tsx";

const PROMPTS_PER_PAGE = 25;

export const metadata: Metadata = { title: "Prompts · Assay" };

export default async function PromptsPage({ searchParams }: PageProps<"/prompts">) {
  const [query, { current }] = await Promise.all([searchParams, getProjectContext()]);
  if (!current) {
    return (
      <>
        <PageHeader title="Prompts" description={PROMPTS_DESCRIPTION} />
        <NoProject />
      </>
    );
  }

  const client = await getServerApiClient();
  const prompts = expectData(
    await client.GET("/projects/{project_id}/prompts", { params: { path: { project_id: current.id } } }),
  );
  const page = paginate(prompts, query.page, PROMPTS_PER_PAGE);

  return (
    <>
      <PageHeader
        title="Prompts"
        description={PROMPTS_DESCRIPTION}
        actions={
          <a href="#new-prompt" className="button">
            New prompt
          </a>
        }
      >
        <span className="muted">
          {plural(prompts.length, "prompt")} in {current.name}
        </span>
      </PageHeader>

      {prompts.length === 0 ? (
        <EmptyState
          title="No prompts yet"
          action={
            <a href="#new-prompt" className="button button-outline">
              Write your first prompt
            </a>
          }
        >
          A prompt is the template a run sends to the model for each case. Every change is saved as a new version, so
          two wordings can be compared.
        </EmptyState>
      ) : (
        <>
          <table className="table list-table" role="table" aria-label="Prompts">
            <thead role="rowgroup">
              <tr role="row">
                <th scope="col" role="columnheader">
                  Prompt
                </th>
                <th scope="col" role="columnheader" className="list-version">
                  Version
                </th>
                <th scope="col" role="columnheader" className="num list-created">
                  Created
                </th>
              </tr>
            </thead>
            <tbody role="rowgroup">
              {page.items.map((prompt) => (
                <tr key={prompt.id} role="row">
                  <td role="cell" className="list-name">
                    <Link href={`/prompts/${prompt.id}`} className="row-link" title={prompt.name} dir="auto">
                      {prompt.name}
                    </Link>
                    <span className="list-description truncate" title={prompt.description || undefined} dir="auto">
                      {prompt.description || "No description"}
                    </span>
                  </td>
                  <td role="cell" className="list-version nowrap">
                    v{prompt.latest_version}
                  </td>
                  <td role="cell" className="num nowrap muted list-created">
                    <time dateTime={prompt.created_at}>{formatCreated(prompt.created_at)}</time>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <Pagination page={page} unit="prompts" href={(to) => (to > 1 ? `/prompts?page=${to}` : "/prompts")} />
        </>
      )}

      <section className="card" id="new-prompt" aria-labelledby="new-prompt-title">
        <h2 id="new-prompt-title">New prompt</h2>
        <ActionForm action={createPrompt.bind(null, current.id)} submitLabel="Create prompt" pendingLabel="Creating…">
          <Field label="Name" name="name" noun="name" required maxLength={200} autoComplete="off" />
          <Field as="textarea" label="Description (optional)" name="description" noun="description" rows={2} maxLength={2000} />
          <TemplateField rows={8} />
        </ActionForm>
      </section>
    </>
  );
}
