// Dataset API calls that need more than a one-liner. The client is passed in so tests can fake it.
import type { ApiClient, Schemas } from "./api/client.ts";
import { apiErrorMessage, csvRowErrors, type RowError } from "./api/errors.ts";

export type ImportMode = "replace" | "merge";

export type ImportResult =
  | { ok: true; version: Schemas["app__api__datasets__VersionOut"] }
  | { ok: false; error: string; rowErrors: RowError[] };

export function parseImportMode(value: unknown): ImportMode {
  return value === "merge" ? "merge" : "replace";
}

/** POST the raw CSV text as a new dataset version; 422s come back with their row errors. */
export async function importCsv(
  client: ApiClient,
  args: { projectId: string; datasetId: string; csv: string; mode: ImportMode; note: string },
): Promise<ImportResult> {
  if (args.csv.trim() === "") return { ok: false, error: "Choose a CSV file or paste CSV text.", rowErrors: [] };
  const { data, error, response } = await client.POST(
    "/projects/{project_id}/datasets/{dataset_id}/import",
    {
      params: {
        path: { project_id: args.projectId, dataset_id: args.datasetId },
        query: { mode: args.mode, note: args.note || "CSV import" },
      },
      body: args.csv,
      // openapi-fetch JSON-encodes bodies by default; the endpoint wants the raw CSV text.
      bodySerializer: (body) => body,
      headers: { "Content-Type": "text/csv" },
    },
  );
  if (data) return { ok: true, version: data };
  return {
    ok: false,
    error: apiErrorMessage(response.status, error),
    rowErrors: csvRowErrors(error),
  };
}

export type DatasetCase = Schemas["CaseOut"];
export type Split = DatasetCase["split"];

/** Which cases of a version to list; lives in the query string, like the filters of a run. */
export interface CaseFilter {
  category: string | null;
  split: Split | null;
}

export function parseCaseFilter(query: Record<string, string | string[] | undefined>): CaseFilter {
  const one = (value: string | string[] | undefined) => (Array.isArray(value) ? value[0] : value) || null;
  const split = one(query.split);
  return { category: one(query.category), split: split === "dev" || split === "holdout" ? split : null };
}

export function filterDatasetCases(cases: DatasetCase[], filter: CaseFilter): DatasetCase[] {
  return cases.filter(
    (item) =>
      (filter.category === null || item.category === filter.category) &&
      (filter.split === null || item.split === filter.split),
  );
}

/** URL of a dataset page view; the defaults stay out of it. */
export function datasetHref(
  datasetId: string,
  view: Partial<CaseFilter> & { version?: number | null; page?: number; allVersions?: boolean } = {},
): string {
  const query = new URLSearchParams();
  if (view.version) query.set("version", String(view.version));
  if (view.allVersions) query.set("versions", "all");
  if (view.category) query.set("category", view.category);
  if (view.split) query.set("split", view.split);
  if (view.page && view.page > 1) query.set("page", String(view.page));
  const text = query.toString();
  return `/datasets/${datasetId}${text && `?${text}`}`;
}

/** Newest first, each with the change in cases since the version before it (null for the first one). */
export function versionHistory<T extends { version: number; case_count: number }>(
  versions: T[],
): (T & { change: number | null })[] {
  const ordered = versions.toSorted((a, b) => a.version - b.version);
  return ordered
    .map((version, index) => {
      const previous = ordered[index - 1];
      return { ...version, change: previous ? version.case_count - previous.case_count : null };
    })
    .reverse();
}
