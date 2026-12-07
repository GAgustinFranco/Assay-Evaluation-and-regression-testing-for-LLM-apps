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
