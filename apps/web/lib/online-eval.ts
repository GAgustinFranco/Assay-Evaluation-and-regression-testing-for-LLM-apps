// Online eval: sample stored production RAG traces into a dataset (T29 API, T30 UI).
// Pure parsing/formatting plus one API call; the client is passed in so tests can fake it.
import type { ApiClient, Schemas } from "./api/client.ts";
import { apiErrorMessage } from "./api/errors.ts";
import { formatCount } from "./format.ts";

export type SampleRequest = Schemas["TraceSampleRequest"];
export type SampleOut = Schemas["TraceSampleOut"];

/** Category the API gives sampled cases: their expected answer is a production answer. */
export const PRODUCTION_CATEGORY = "production";
export const MAX_SAMPLE_SIZE = 500;
const DAY_MS = 24 * 60 * 60 * 1000;

/** A sampled production answer is only a candidate reference until a human reviews it. */
export function isCandidateReference(category: string): boolean {
  return category === PRODUCTION_CATEGORY;
}

type Parsed = { ok: true; body: SampleRequest } | { ok: false; field: string; error: string };

function field(formData: FormData, name: string): string {
  const value = formData.get(name);
  return typeof value === "string" ? value.trim() : "";
}

function integer(value: string, fallback: number): number | null {
  if (value === "") return fallback;
  return /^-?\d+$/.test(value) ? Number(value) : null;
}

/** "YYYY-MM-DD" as the UTC midnight that starts that day (ms), or null when not a real date. */
export function utcDay(value: string): number | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const ms = Date.parse(`${value}T00:00:00Z`);
  // Date.parse rolls "2026-02-31" over to March; reject anything that does not round-trip.
  return Number.isNaN(ms) || new Date(ms).toISOString().slice(0, 10) !== value ? null : ms;
}

/**
 * The form as an API request. Dates are whole UTC days and "to" is inclusive, so the API's
 * exclusive `until` is the midnight after it. `intent` = "preview" sends a dry run.
 */
export function parseSampleForm(formData: FormData): Parsed {
  const collectionId = field(formData, "collection_id");
  if (collectionId === "") return { ok: false, field: "collection_id", error: "Choose a RAG collection." };
  const size = integer(field(formData, "size"), 20);
  if (size === null || size < 1 || size > MAX_SAMPLE_SIZE) {
    return { ok: false, field: "size", error: `Size must be a whole number between 1 and ${MAX_SAMPLE_SIZE}.` };
  }
  const seed = integer(field(formData, "seed"), 0);
  if (seed === null) return { ok: false, field: "seed", error: "Seed must be a whole number." };

  const [sinceText, untilText] = [field(formData, "since"), field(formData, "until")];
  const since = sinceText === "" ? null : utcDay(sinceText);
  const untilDay = untilText === "" ? null : utcDay(untilText);
  const badDate = "Enter a valid date (YYYY-MM-DD).";
  if (sinceText !== "" && since === null) return { ok: false, field: "since", error: badDate };
  if (untilText !== "" && untilDay === null) return { ok: false, field: "until", error: badDate };
  const until = untilDay === null ? null : untilDay + DAY_MS;
  if (since !== null && until !== null && since >= until) {
    return { ok: false, field: "until", error: "The end date must not be before the start date." };
  }

  const grounded = field(formData, "grounded");
  const route = field(formData, "route");
  return {
    ok: true,
    body: {
      collection_id: collectionId,
      size,
      seed,
      since: since === null ? null : new Date(since).toISOString(),
      until: until === null ? null : new Date(until).toISOString(),
      grounded: grounded === "true" ? true : grounded === "false" ? false : null,
      route: route === "kb" || route === "direct" ? route : null,
      category: PRODUCTION_CATEGORY,
      dry_run: field(formData, "intent") !== "create",
    },
  };
}

export async function sampleTraces(
  client: ApiClient,
  args: { projectId: string; datasetId: string; body: SampleRequest },
): Promise<{ ok: true; result: SampleOut } | { ok: false; error: string }> {
  const { data, error, response } = await client.POST(
    "/projects/{project_id}/datasets/{dataset_id}/sample-traces",
    { params: { path: { project_id: args.projectId, dataset_id: args.datasetId } }, body: args.body },
  );
  return data ? { ok: true, result: data } : { ok: false, error: apiErrorMessage(response.status, error) };
}

export const plural = (count: number, word: string) => `${formatCount(count)} ${word}${count === 1 ? "" : "s"}`;

/** One sentence: what the sample found (dry run) or created (only a real run returns a version). */
export function sampleSummary(result: SampleOut): string {
  const found = `${plural(result.cases.length, "new case")} from ${plural(result.eligible, "eligible trace")}`;
  const reasons = [
    [result.skipped_existing, "already in the dataset"],
    [result.skipped_duplicates, "repeated"],
    [result.skipped_blank, "blank"],
  ] as const;
  const listed = reasons.filter(([count]) => count > 0).map(([count, reason]) => `${formatCount(count)} ${reason}`);
  const skipped = listed.length > 0 ? `Skipped ${listed.join(", ")}.` : "";
  const sentences = (...parts: string[]) => parts.filter(Boolean).join(" ");
  if (result.eligible === 0) return "No stored traces match these filters.";
  if (result.version) return sentences(`Created version ${result.version.version}: ${found}.`, skipped);
  if (result.cases.length === 0) return sentences("Nothing new to add.", skipped);
  return sentences(`Preview: ${found}.`, skipped, "Nothing is saved until you create the version.");
}
