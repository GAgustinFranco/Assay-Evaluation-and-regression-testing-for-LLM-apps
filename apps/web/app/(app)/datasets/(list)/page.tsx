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
import { createDataset } from "../actions.ts";
import { DATASETS_DESCRIPTION } from "./copy.ts";

const DATASETS_PER_PAGE = 25;

export const metadata: Metadata = { title: "Datasets · Assay" };

export default async function DatasetsPage({ searchParams }: PageProps<"/datasets">) {
  const [query, { current }] = await Promise.all([searchParams, getProjectContext()]);
  if (!current) {
    return (
      <>
        <PageHeader title="Datasets" description={DATASETS_DESCRIPTION} />
        <NoProject />
      </>
    );
  }

  const client = await getServerApiClient();
  const datasets = expectData(
    await client.GET("/projects/{project_id}/datasets", { params: { path: { project_id: current.id } } }),
  );
  const page = paginate(datasets, query.page, DATASETS_PER_PAGE);

  return (
    <>
      <PageHeader
        title="Datasets"
        description={DATASETS_DESCRIPTION}
        actions={
          <a href="#new-dataset" className="button">
            New dataset
          </a>
        }
      >
        <span className="muted">
          {plural(datasets.length, "dataset")} in {current.name}
        </span>
      </PageHeader>

      {datasets.length === 0 ? (
        <EmptyState
          title="No datasets yet"
          action={
            <a href="#new-dataset" className="button button-outline">
              Create your first dataset
            </a>
          }
        >
          A dataset is a list of questions with the answer you expect. Create one, then import its cases from a CSV.
        </EmptyState>
      ) : (
        <>
          {/* Explicit roles: on narrow screens CSS turns the rows into grids, which would drop the table semantics. */}
          <table className="table list-table" role="table" aria-label="Datasets">
            <thead role="rowgroup">
              <tr role="row">
                <th scope="col" role="columnheader">
                  Dataset
                </th>
                <th scope="col" role="columnheader" className="list-version">
                  Version
                </th>
                <th scope="col" role="columnheader" className="num list-number">
                  Holdout
                </th>
                <th scope="col" role="columnheader" className="num list-created">
                  Created
                </th>
              </tr>
            </thead>
            <tbody role="rowgroup">
              {page.items.map((dataset) => (
                <tr key={dataset.id} role="row">
                  <td role="cell" className="list-name">
                    <Link href={`/datasets/${dataset.id}`} className="row-link" title={dataset.name} dir="auto">
                      {dataset.name}
                    </Link>
                    <span className="list-description truncate" title={dataset.description || undefined} dir="auto">
                      {dataset.description || "No description"}
                    </span>
                  </td>
                  <td role="cell" className="list-version nowrap">
                    v{dataset.latest_version}
                  </td>
                  <td role="cell" className="num nowrap">
                    <span className="cell-label">Holdout </span>
                    {Math.round(dataset.holdout_fraction * 100)}%
                  </td>
                  <td role="cell" className="num nowrap muted list-created">
                    <time dateTime={dataset.created_at}>{formatCreated(dataset.created_at)}</time>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <Pagination page={page} unit="datasets" href={(to) => (to > 1 ? `/datasets?page=${to}` : "/datasets")} />
        </>
      )}

      <section className="card" id="new-dataset" aria-labelledby="new-dataset-title">
        <h2 id="new-dataset-title">New dataset</h2>
        {/* bind() pre-fills the first argument: the action receives the project id. */}
        <ActionForm
          action={createDataset.bind(null, current.id)}
          submitLabel="Create dataset"
          pendingLabel="Creating…"
        >
          <Field label="Name" name="name" noun="name" required maxLength={200} autoComplete="off" />
          <Field as="textarea" label="Description (optional)" name="description" noun="description" rows={2} maxLength={2000} />
          <Field
            label="Holdout %"
            hint="Share of cases kept out of prompt tuning, so the final score is honest. It can’t be changed later."
            name="holdout_percent"
            noun="holdout"
            type="number"
            inputMode="numeric"
            className="input-short"
            min={0}
            max={50}
            step={1}
            defaultValue={20}
            required
          />
        </ActionForm>
      </section>
    </>
  );
}
